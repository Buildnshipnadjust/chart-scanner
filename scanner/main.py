"""Entry point.

    python -m scanner stocks [--auto | --if-due | --intraday] [--limit N] [--no-alerts]
    python -m scanner crypto [--if-due] [--limit N] [--no-alerts]

GitHub's scheduler often starts runs hours late or drops them, so the workflow starts a run every
30 minutes and --auto / --if-due decide here whether a scan is actually due.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from . import alerts, crypto, stocks
from .common import (DATA_DIR, iso, load_config, load_state, log, now_utc, read_json, safe_name,
                     save_state, setup_logging, write_json)
from .signals import evaluate

NY = ZoneInfo("America/New_York")
# Signals that describe a steady state and flip often; they don't count as "new today".
NOISY = {"rsi_bullish", "rsi_bearish", "macd_above", "macd_below", "fast_above_slow", "fast_below_slow"}


def _set_output(name: str, value: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(f"{name}={value}\n")


def intraday_due() -> tuple[bool, str]:
    ny = datetime.now(NY)
    if ny.weekday() >= 5:
        return False, "weekend in New York"
    if not ((10, 0) <= (ny.hour, ny.minute) < (16, 0)):
        return False, f"outside US trading hours (New York time {ny:%H:%M})"
    return True, "due"


def stocks_due(prev: dict | None) -> tuple[bool, str]:
    ny = datetime.now(NY)
    if ny.weekday() >= 5:
        return False, "weekend in New York"
    if (ny.hour, ny.minute) < (16, 20):
        return False, f"market not closed yet (New York time {ny:%H:%M})"
    if prev and prev.get("scan_date") == ny.strftime("%Y-%m-%d") and prev.get("generated_at"):
        last = datetime.fromisoformat(prev["generated_at"].replace("Z", "+00:00")).astimezone(NY)
        # A manual run during market hours doesn't count: today's final candle came after it.
        if (last.hour, last.minute) >= (16, 20):
            return False, "already scanned after today's close"
    return True, "due"


INTRADAY_GAP_MIN = 50      # at most one intraday stocks scan per ~hour
CRYPTO_GAP_MIN = 225       # crypto: about every 4 hours (3h45m leaves room for scheduler jitter)


def _minutes_since(prev: dict | None) -> float | None:
    if not prev or not prev.get("generated_at"):
        return None
    last = datetime.fromisoformat(prev["generated_at"].replace("Z", "+00:00"))
    return (now_utc() - last).total_seconds() / 60


def stocks_auto(prev: dict | None) -> tuple[str | None, str]:
    """Pick the stocks scan to run now: 'final' after the close, 'intraday' while the market is open, or None."""
    due, why = stocks_due(prev)
    if due:
        return "final", "after-close scan is due"
    ok, why_open = intraday_due()
    if not ok:
        return None, why if "already" in why else why_open
    age = _minutes_since(prev)
    if age is not None and age < INTRADAY_GAP_MIN:
        return None, f"last scan was only {age:.0f} minutes ago"
    return "intraday", "market open"


def crypto_due(prev: dict | None) -> tuple[bool, str]:
    age = _minutes_since(prev)
    if age is not None and age < CRYPTO_GAP_MIN:
        return False, f"last crypto scan was {age:.0f} minutes ago"
    return True, "due"


def build(kind: str, assets_in: list[dict], cfg: dict, state: dict, prev: dict | None, scan_date: str,
          failures: list) -> tuple[list[dict], list[dict]]:
    """assets_in items: {key, sym, name, df, ck, src, stale, extra:{...}}"""
    prev_map = {a["key"]: a for a in (prev or {}).get("assets", [])}

    # Baseline = the state at the end of the previous day, used for "new today".
    base_all = state.setdefault("baseline", {})
    base = base_all.get(kind) or {}
    if prev and prev.get("scan_date") and prev["scan_date"] < scan_date:
        base = {"date": prev["scan_date"],
                "sig": {a["key"]: [s["id"] for s in a["sig"]] for a in prev["assets"]},
                "label": {a["key"]: a["label"] for a in prev["assets"]}}
        base_all[kind] = base
    elif not base and prev:
        base = {"date": prev.get("scan_date"),
                "sig": {a["key"]: [s["id"] for s in a["sig"]] for a in prev["assets"]},
                "label": {a["key"]: a["label"] for a in prev["assets"]}}
        base_all[kind] = base

    min_bars = cfg["data"]["min_bars"]
    out, newly_strong = [], []
    for a in assets_in:
        df = a["df"]
        if df is None or len(df) < min_bars:
            failures.append({"symbol": a["sym"], "reason": f"Not enough history ({0 if df is None else len(df)} days)"})
            continue
        try:
            res = evaluate(df, cfg)
        except Exception as exc:  # noqa: BLE001
            failures.append({"symbol": a["sym"], "reason": f"Scoring error: {exc}"})
            continue
        ids = [s["id"] for s in res["signals"]]
        p = prev_map.get(a["key"])
        base_ids = (base.get("sig") or {}).get(a["key"])
        base_label = (base.get("label") or {}).get(a["key"])
        new_today = [i for i in ids if base_ids is not None and i not in base_ids and i not in NOISY]
        gone_today = [i for i in (base_ids or []) if i not in ids and i not in NOISY]
        close = df["close"]
        chg = float((close.iloc[-1] / close.iloc[-2] - 1) * 100) if len(close) > 1 and close.iloc[-2] else None
        rec = {
            "key": a["key"], "sym": a["sym"], "name": a["name"],
            "price": float(close.iloc[-1]), "chg": None if chg is None else round(chg, 2),
            "score": res["score"], "label": res["label"],
            "prev_score": p["score"] if p else None, "prev_label": p["label"] if p else None,
            "base_label": base_label,
            "sig": res["signals"], "new": new_today, "gone": gone_today,
            "val": res["values"], "setup": res.get("setup"), "ck": a["ck"], "src": a["src"], "stale": a["stale"],
            "bar": df.index[-1].strftime("%Y-%m-%d"),
            "cf": f"data/candles/{kind}/{safe_name(a['key'])}.json",
        }
        rec.update(a.get("extra", {}))
        if rec.get("chg24") is not None:
            rec["chg"] = rec.pop("chg24")
        out.append(rec)
        was = p["label"] if p else None
        if p is not None and rec["label"].startswith("Strong") and rec["label"] != was:
            newly_strong.append({"symbol": a["sym"], "name": a["name"], "label": rec["label"], "score": rec["score"]})

    out.sort(key=lambda r: (-r["score"], r["sym"]))
    return out, newly_strong


def params(cfg: dict) -> dict:
    m, v = cfg["momentum"], cfg["volatility"]
    return {"sma_fast": cfg["trend"]["sma_fast"], "sma_slow": cfg["trend"]["sma_slow"],
            "rsi": m["rsi_period"], "rsi_ob": m["rsi_overbought"], "rsi_os": m["rsi_oversold"],
            "macd": [m["macd_fast"], m["macd_slow"], m["macd_signal"]], "bb": [v["bb_period"], v["bb_std"]]}


def _market_open_now() -> bool:
    ny = datetime.now(NY)
    return ny.weekday() < 5 and (9, 30) <= (ny.hour, ny.minute) < (16, 0)


def summarize(assets: list[dict]) -> dict:
    labels = ["Strong Bullish", "Bullish", "Neutral", "Bearish", "Strong Bearish"]
    return {l: sum(1 for a in assets if a["label"] == l) for l in labels}


def run_stocks(cfg: dict, args) -> int:
    prev = read_json(DATA_DIR / "stocks.json")
    if args.auto:
        mode, why = stocks_auto(prev)
        if mode is None:
            log.info("Stocks scan skipped: %s", why)
            _set_output("ran", "false")
            return 0
        log.info("Stocks scan: %s", why)
        args.intraday = mode == "intraday"
    elif args.intraday:
        due, why = intraday_due()
        if not due:
            log.info("Intraday stocks scan skipped: %s", why)
            _set_output("ran", "false")
            return 0
    elif args.if_due:
        due, why = stocks_due(prev)
        if not due:
            log.info("Stocks scan skipped: %s", why)
            _set_output("ran", "false")
            return 0
    t0 = time.time()
    state = load_state()
    failures, warnings, stats = [], [], {}
    universe = stocks.get_constituents(cfg, state, warnings)
    if args.limit:
        universe = universe[: args.limit]
    meta = {u["symbol"]: u for u in universe}
    prices = stocks.fetch_all(list(meta), cfg, failures, stats)
    assets_in = [{"key": s, "sym": s, "name": meta[s]["name"], "df": df, "ck": "candle", "src": src,
                  "stale": stale, "extra": {"sector": meta[s]["sector"]}}
                 for s, (df, src, stale) in prices.items()]
    scan_date = datetime.now(NY).strftime("%Y-%m-%d")
    assets, newly_strong = build("stocks", assets_in, cfg, state, prev, scan_date, failures)
    # Intraday = today's daily candle is still forming (market open). Alerts only come from final scans.
    intraday = bool(args.intraday) or _market_open_now()
    if intraday:
        newly_strong = []
    else:
        # Compare with the last final scan, so the close alert fires even if an intraday scan showed it first.
        final_labels = state.get("stocks_final_labels") or {}
        if final_labels:
            newly_strong = [{"symbol": a["sym"], "name": a["name"], "label": a["label"], "score": a["score"]}
                            for a in assets if a["label"].startswith("Strong") and final_labels.get(a["key"], a["label"]) != a["label"]]
        state["stocks_final_labels"] = {a["key"]: a["label"] for a in assets}
    if not args.no_alerts:
        warnings += alerts.send("stock", newly_strong, cfg)
    result = {
        "kind": "stocks", "generated_at": iso(), "scan_date": scan_date, "intraday": intraday,
        "duration_s": round(time.time() - t0), "universe": len(universe), "count": len(assets),
        "summary": summarize(assets), "params": params(cfg), "sources": stats, "failures": failures, "warnings": warnings,
        "assets": assets,
    }
    return _finish("stocks", result, state, len(universe))


def run_crypto(cfg: dict, args) -> int:
    prev = read_json(DATA_DIR / "crypto.json")
    if args.if_due:
        due, why = crypto_due(prev)
        if not due:
            log.info("Crypto scan skipped: %s", why)
            _set_output("ran", "false")
            return 0
    t0 = time.time()
    state = load_state()
    failures, warnings, stats = [], [], {}
    cg = crypto.CoinGecko(state, cfg["data"]["crypto"]["coingecko_monthly_budget"])
    if not cg.key:
        warnings.append("No COINGECKO_API_KEY secret set: using CoinGecko's slower keyless access")
    try:
        coins = crypto.get_universe(cg, cfg, state, warnings)
    except Exception as exc:  # noqa: BLE001
        log.error("Could not load the crypto list: %s", exc)
        save_state(state)
        _set_output("ran", "false")
        return 1
    if args.limit:
        coins = coins[: args.limit]
    data = crypto.fetch_all(coins, cg, cfg, state, failures, stats)
    assets_in = []
    for c in coins:
        if c["id"] not in data:
            continue
        df, ck, src, stale = data[c["id"]]
        assets_in.append({"key": c["id"], "sym": c["symbol"].upper(), "name": c["name"], "df": df, "ck": ck,
                          "src": src, "stale": stale,
                          "extra": {"rank": c.get("market_cap_rank"), "mcap": c.get("market_cap"),
                                    "img": c.get("image"), "chg24": _round(c.get("price_change_percentage_24h"))}})
    scan_date = now_utc().strftime("%Y-%m-%d")
    assets, newly_strong = build("crypto", assets_in, cfg, state, prev, scan_date, failures)
    # Show CoinGecko's live price rather than the (possibly partial) daily candle close.
    live = {c["id"]: c.get("current_price") for c in coins}
    for a in assets:
        if live.get(a["key"]):
            a["price"] = live[a["key"]]
    if not args.no_alerts:
        warnings += alerts.send("crypto", newly_strong, cfg)
    stats["coingecko_calls_this_run"] = cg.run_calls
    stats["coingecko_calls_this_month"] = cg.usage["calls"]
    result = {
        "kind": "crypto", "generated_at": iso(), "scan_date": scan_date,
        "duration_s": round(time.time() - t0), "universe": len(coins), "count": len(assets),
        "summary": summarize(assets), "params": params(cfg), "sources": stats, "failures": failures, "warnings": warnings,
        "assets": assets,
    }
    return _finish("crypto", result, state, len(coins))


def _round(x, nd=2):
    return None if x is None else round(float(x), nd)


def _finish(kind: str, result: dict, state: dict, universe: int) -> int:
    save_state(state)
    # Never overwrite good results with an almost-empty scan (e.g. a data provider outage).
    if universe and result["count"] < universe * 0.5:
        log.error("Only %d of %d %s scored; keeping previous results", result["count"], universe, kind)
        write_json(DATA_DIR / f"{kind}-failed-run.json", {k: v for k, v in result.items() if k != "assets"}, compact=False)
        _set_output("ran", "true")
        return 1
    write_json(DATA_DIR / f"{kind}.json", result)
    log.info("%s: %d scored, %d failures, summary %s", kind, result["count"], len(result["failures"]),
             result["summary"])
    _set_output("ran", "true")
    return 0


def main(argv=None) -> int:
    setup_logging()
    ap = argparse.ArgumentParser(prog="scanner")
    ap.add_argument("kind", choices=["stocks", "crypto"])
    ap.add_argument("--if-due", action="store_true",
                    help="stocks: only run if the US market closed and not yet scanned; crypto: only if ~4h since last scan")
    ap.add_argument("--auto", action="store_true", help="stocks: after-close scan if due, else hourly intraday scan if open")
    ap.add_argument("--intraday", action="store_true", help="stocks: hourly scan during US trading hours")
    ap.add_argument("--limit", type=int, default=0, help="scan only the first N assets (testing)")
    ap.add_argument("--no-alerts", action="store_true")
    args = ap.parse_args(argv)
    cfg = load_config()
    return run_stocks(cfg, args) if args.kind == "stocks" else run_crypto(cfg, args)


if __name__ == "__main__":
    sys.exit(main())

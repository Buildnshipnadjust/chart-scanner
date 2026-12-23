"""The Global tab: ETFs, indices and Korean stocks from Yahoo Finance (list in config.yaml, section `global`).

    python -m scanner.markets [--if-due] [--no-alerts]

These assets trade in several time zones, so "is a scan due" and "is today's candle finished" are decided
per market instead of with the US-only rules in main.py.
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import alerts, stocks
from .common import DATA_DIR, iso, load_config, load_state, log, now_utc, read_json, setup_logging
from .main import _finish, _set_output, build, params, summarize

KIND = "global"
OPEN_DELAY = timedelta(minutes=30)    # let a market trade a little before its first scan of the day
CLOSE_DELAY = timedelta(minutes=20)   # free prices are delayed; wait until the closing price is in


def load_assets(cfg: dict) -> list[dict]:
    """Flatten config groups to [{key, sym, name, group, market, currency, inverse}]."""
    g = cfg["global"]
    out = []
    for grp in g["groups"]:
        for a in grp["assets"]:
            market = a.get("market") or grp["market"]
            out.append({"key": a["yahoo"], "sym": a.get("sym") or a["yahoo"], "name": a["name"], "group": grp["name"],
                        "market": market, "currency": "" if grp.get("points") else g["markets"][market]["currency"],
                        "inverse": bool(a.get("inverse"))})
    return out


def session(market: dict, now: datetime) -> tuple[datetime, datetime]:
    """Opening and closing time of the market's current local day."""
    local = now.astimezone(ZoneInfo(market["tz"]))

    def at(hhmm: str) -> datetime:
        h, m = hhmm.split(":")
        return local.replace(hour=int(h), minute=int(m), second=0, microsecond=0)
    return at(market["open"]), at(market["close"])


def candle_forming(market: dict, bar_date: str, now: datetime) -> bool:
    """True while the newest candle is today's and the market has not finished (also covers holidays)."""
    start, end = session(market, now)
    return bar_date == start.strftime("%Y-%m-%d") and now < end + CLOSE_DELAY


def scan_due(cfg: dict, prev: dict | None, now: datetime) -> tuple[bool, str]:
    if not prev or not prev.get("generated_at"):
        return True, "first scan"
    last = datetime.fromisoformat(prev["generated_at"].replace("Z", "+00:00"))
    g = cfg["global"]
    for name in g["scan_when_open"]:
        m = g["markets"][name]
        start, end = session(m, now)
        if start.weekday() < 5 and start + OPEN_DELAY <= now < end and now - last >= timedelta(minutes=g["scan_gap_minutes"]):
            return True, f"{name} market is open"
        # Latest finished session, going back over the weekend or a missed day.
        done = end + CLOSE_DELAY
        while done > now or done.weekday() >= 5:
            done -= timedelta(days=1)
        if last < done:
            return True, f"{name} market closed since the last scan"
    return False, "nothing new since the last scan"


def run(cfg: dict, if_due: bool = False, send_alerts: bool = True) -> int:
    prev = read_json(DATA_DIR / f"{KIND}.json")
    now = now_utc()
    if if_due:
        due, why = scan_due(cfg, prev, now)
        log.info("Global scan %s: %s", "due" if due else "skipped", why)
        if not due:
            _set_output("ran", "false")
            return 0
    t0 = time.time()
    state = load_state()
    failures, warnings, stats = [], [], {}
    meta = {a["key"]: a for a in load_assets(cfg)}
    prices = stocks.fetch_all(list(meta), cfg, failures, stats, kind=KIND, to_yahoo=lambda s: s,
                              on_stooq=lambda s: s.isalpha())  # plain tickers are US-listed
    assets_in = []
    for key, (df, src, stale) in prices.items():
        a = meta[key]
        forming = len(df) > 0 and candle_forming(cfg["global"]["markets"][a["market"]], df.index[-1].strftime("%Y-%m-%d"), now)
        assets_in.append({"key": key, "sym": a["sym"], "name": a["name"], "df": df, "ck": "candle", "src": src, "stale": stale,
                          "extra": {"sector": a["group"], "cur": a["currency"], "inverse": a["inverse"], "forming": forming}})
    # UTC days: the Korean and the US session of one trading day both fall inside the same UTC date.
    assets, _ = build(KIND, assets_in, cfg, state, prev, now.strftime("%Y-%m-%d"), failures)

    # Alert only on finished candles, compared with the asset's last finished candle.
    final = state.setdefault("global_final_labels", {})
    newly_strong = []
    for a in assets:
        if a["forming"] or a["stale"]:
            continue
        if a["label"].startswith("Strong") and final.get(a["key"], a["label"]) != a["label"]:
            newly_strong.append({"symbol": a["sym"], "name": a["name"], "label": a["label"], "score": a["score"]})
        final[a["key"]] = a["label"]
    if send_alerts:
        warnings += alerts.send("global market", newly_strong, cfg)

    result = {
        "kind": KIND, "generated_at": iso(), "scan_date": now.strftime("%Y-%m-%d"),
        "intraday": any(a["forming"] for a in assets),
        "duration_s": round(time.time() - t0), "universe": len(meta), "count": len(assets),
        "summary": summarize(assets), "params": params(cfg), "sources": stats, "failures": failures, "warnings": warnings,
        "assets": assets,
    }
    return _finish(KIND, result, state, len(meta))


def main(argv=None) -> int:
    setup_logging()
    ap = argparse.ArgumentParser(prog="scanner.markets")
    ap.add_argument("--if-due", action="store_true", help="only scan if a market is open or has closed since the last scan")
    ap.add_argument("--no-alerts", action="store_true")
    args = ap.parse_args(argv)
    return run(load_config(), args.if_due, not args.no_alerts)


if __name__ == "__main__":
    sys.exit(main())

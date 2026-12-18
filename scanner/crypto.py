"""Top-100 crypto universe (CoinGecko) and daily candles (Kraken -> Coinbase -> CoinGecko)."""
from __future__ import annotations

import os
import re
import time
from datetime import datetime, timedelta

import pandas as pd

from .common import (candle_path, candles_to_df, clean_ohlcv, df_to_candles, http_get, iso, log,
                     now_utc, read_json, write_json)

CG_BASE = "https://api.coingecko.com/api/v3"
KRAKEN = "https://api.kraken.com/0/public"
COINBASE = "https://api.exchange.coinbase.com"

EXCLUDE_CATEGORIES = ["stablecoins", "wrapped-tokens", "bridged-tokens", "liquid-staking-tokens",
                      "liquid-restaking-tokens"]
KNOWN_STABLES = {
    "usdt", "usdc", "dai", "fdusd", "usde", "usds", "pyusd", "tusd", "usdd", "rlusd", "usd1", "frax", "gho",
    "eurc", "eurs", "usdp", "busd", "lusd", "crvusd", "susd", "usdx", "usdy", "usdtb", "usd0", "bfusd", "usdf",
    "usdg", "susde", "syrupusdc", "buidl", "ustb", "usyc", "usdb", "dola", "mim",
}
NAME_PATTERNS = re.compile(r"\b(wrapped|bridged|staked|restaked|liquid staking|tokenized stock)\b", re.I)
KRAKEN_ALIASES = {"XBT": "BTC", "XDG": "DOGE"}


GOOD_HISTORY = 210  # days of candles needed for the 200-day average


class BudgetExceeded(RuntimeError):
    pass


class _UseShort(Exception):
    pass


class CoinGecko:
    def __init__(self, state: dict, monthly_budget: int):
        self.key = os.environ.get("COINGECKO_API_KEY", "").strip()
        self.state = state
        self.budget = monthly_budget
        month = now_utc().strftime("%Y-%m")
        usage = state.setdefault("coingecko_usage", {})
        if usage.get("month") != month:
            usage.clear()
            usage.update({"month": month, "calls": 0})
        self.usage = usage
        self.run_calls = 0

    def get(self, path: str, params: dict | None = None):
        if self.usage["calls"] >= self.budget:
            raise BudgetExceeded(f"CoinGecko monthly budget of {self.budget} calls reached")
        headers = {"x-cg-demo-api-key": self.key} if self.key else None
        self.usage["calls"] += 1
        self.run_calls += 1
        resp = http_get(f"{CG_BASE}{path}", params=params, headers=headers, retries=3, backoff=15)
        time.sleep(2.5 if self.key else 6)  # stay far below 30 calls/min (5/min without a key)
        return resp.json()


# ---------------------------------------------------------------- universe
def _is_excluded(c: dict, excluded_ids: set, extra: set) -> bool:
    sym = (c.get("symbol") or "").lower()
    name = c.get("name") or ""
    if c.get("id") in excluded_ids or sym in KNOWN_STABLES or sym in extra:
        return True
    if NAME_PATTERNS.search(name):
        return True
    price = c.get("current_price") or 0
    if "usd" in sym and 0.97 <= price <= 1.03:
        return True
    if sym.startswith("eur") or re.search(r"\beuro\b", name, re.I):  # euro stablecoins
        return True
    # Pegged assets (euro stablecoins, tokenized loans/treasuries) barely move: skip them.
    ch = [c.get(k) for k in ("price_change_percentage_24h_in_currency", "price_change_percentage_7d_in_currency",
                             "price_change_percentage_30d_in_currency")]
    if all(x is not None for x in ch) and abs(ch[0]) < 0.3 and abs(ch[1]) < 0.6 and abs(ch[2]) < 1.2:
        return True
    if sym.startswith("w") and sym[1:] in {"btc", "eth", "bnb", "sol", "avax", "matic", "trx", "steth", "eeth"}:
        return True
    return False


def get_universe(cg: CoinGecko, cfg: dict, state: dict, warnings: list) -> list[dict]:
    cc = cfg["data"]["crypto"]
    ex = state.get("crypto_excluded") or {}
    fresh = ex.get("fetched") and (now_utc() - datetime.fromisoformat(ex["fetched"].replace("Z", "+00:00"))) < timedelta(days=7)
    if not fresh:
        ids: set[str] = set(ex.get("ids", []))
        ok = 0
        for cat in EXCLUDE_CATEGORIES:
            try:
                rows = cg.get("/coins/markets", {"vs_currency": "usd", "category": cat, "per_page": 250, "page": 1})
                ids.update(r["id"] for r in rows)
                ok += 1
            except BudgetExceeded:
                raise
            except Exception as exc:  # noqa: BLE001
                log.warning("CoinGecko category %s failed: %s", cat, exc)
        if ok:
            state["crypto_excluded"] = {"fetched": iso(), "ids": sorted(ids)}
        ex = state.get("crypto_excluded") or {"ids": sorted(ids)}
    excluded_ids = set(ex.get("ids", []))
    extra = {s.lower() for s in cc.get("exclude_symbols", [])}

    rows = cg.get("/coins/markets", {"vs_currency": "usd", "order": "market_cap_desc", "per_page": 250, "page": 1,
                                     "price_change_percentage": "24h,7d,30d"})
    picked = [r for r in rows if r.get("current_price") and not _is_excluded(r, excluded_ids, extra)]
    return picked[: cc["top_n"]]


# ---------------------------------------------------------------- exchanges
def _kraken_pairs(state: dict) -> dict:
    cached = state.get("kraken_pairs") or {}
    if cached.get("fetched") and (now_utc() - datetime.fromisoformat(cached["fetched"].replace("Z", "+00:00"))) < timedelta(days=7):
        return cached["map"]
    data = http_get(f"{KRAKEN}/AssetPairs").json()
    if data.get("error"):
        raise RuntimeError(f"Kraken: {data['error']}")
    mp: dict[str, str] = {}
    for key, p in data["result"].items():
        ws = p.get("wsname") or ""
        if "/" not in ws or p.get("status", "online") != "online":
            continue
        base, quote = ws.split("/")
        base = KRAKEN_ALIASES.get(base, base)
        if quote == "USD":
            mp[base] = key
        elif quote == "USDT" and base not in mp:
            mp[base] = key
    state["kraken_pairs"] = {"fetched": iso(), "map": mp}
    return mp


def _coinbase_products(state: dict) -> dict:
    cached = state.get("coinbase_products") or {}
    if cached.get("fetched") and (now_utc() - datetime.fromisoformat(cached["fetched"].replace("Z", "+00:00"))) < timedelta(days=7):
        return cached["map"]
    rows = http_get(f"{COINBASE}/products").json()
    mp = {}
    for p in rows:
        if p.get("quote_currency") == "USD" and p.get("status") == "online" and not p.get("trading_disabled"):
            mp[p["base_currency"]] = p["id"]
    state["coinbase_products"] = {"fetched": iso(), "map": mp}
    return mp


def _kraken_ohlc(pair: str) -> pd.DataFrame:
    data = http_get(f"{KRAKEN}/OHLC", params={"pair": pair, "interval": 1440}, retries=2).json()
    if data.get("error"):
        raise RuntimeError(f"Kraken: {data['error']}")
    rows = next(v for k, v in data["result"].items() if k != "last")
    df = pd.DataFrame(rows, columns=["t", "open", "high", "low", "close", "vwap", "volume", "count"])
    df.index = pd.to_datetime(df["t"].astype(int), unit="s").dt.normalize()
    return df[["open", "high", "low", "close", "volume"]].astype(float)


def _coinbase_ohlc(product: str, days: int) -> pd.DataFrame:
    frames = []
    end = now_utc()
    remaining = days
    while remaining > 0:
        span = min(299, remaining)
        start = end - timedelta(days=span)
        rows = http_get(f"{COINBASE}/products/{product}/candles", params={
            "granularity": 86400, "start": start.isoformat(), "end": end.isoformat()}, retries=2).json()
        if rows:
            frames.append(pd.DataFrame(rows, columns=["t", "low", "high", "open", "close", "volume"]))
        end = start
        remaining -= span
        time.sleep(0.4)
    if not frames:
        raise RuntimeError("Coinbase returned no candles")
    df = pd.concat(frames)
    df.index = pd.to_datetime(df["t"].astype(int), unit="s").dt.normalize()
    return df[["open", "high", "low", "close", "volume"]].astype(float)


def _coingecko_line(cg: CoinGecko, coin_id: str, days: int) -> pd.DataFrame:
    # The free Demo plan only serves the last 365 days.
    data = cg.get(f"/coins/{coin_id}/market_chart", {"vs_currency": "usd", "days": min(days, 365), "interval": "daily"})
    p = pd.DataFrame(data["prices"], columns=["t", "close"])
    v = pd.DataFrame(data["total_volumes"], columns=["t", "volume"])
    df = p.merge(v, on="t", how="left")
    df.index = pd.to_datetime(df["t"], unit="ms").dt.normalize()
    df = df[~df.index.duplicated(keep="last")]
    df["open"] = df["high"] = df["low"] = df["close"]
    return df[["open", "high", "low", "close", "volume"]].astype(float)


def _price_ok(df: pd.DataFrame, ref_price: float, max_pct: float) -> bool:
    if df is None or df.empty or not ref_price:
        return False
    last = float(df["close"].iloc[-1])
    return abs(last - ref_price) / ref_price * 100 <= max_pct


def fetch_all(coins: list[dict], cg: CoinGecko, cfg: dict, state: dict, failures: list,
              stats: dict) -> dict[str, tuple[pd.DataFrame, str, str, bool]]:
    """Return {coin_id: (df, kind, source, stale)}."""
    cc = cfg["data"]["crypto"]
    hist = cfg["data"]["history_days"]
    max_pct = cc["max_price_mismatch_pct"]
    out: dict[str, tuple[pd.DataFrame, str, str, bool]] = {}
    stats.update({"kraken": 0, "coinbase": 0, "coingecko": 0, "cache": 0})

    try:
        kraken = _kraken_pairs(state)
    except Exception as exc:  # noqa: BLE001
        log.warning("Kraken pair list failed: %s", exc)
        kraken = {}
    try:
        coinbase = _coinbase_products(state)
    except Exception as exc:  # noqa: BLE001
        log.warning("Coinbase product list failed: %s", exc)
        coinbase = {}

    today = pd.Timestamp(now_utc().date())
    for c in coins:
        cid, sym, ref = c["id"], c["symbol"].upper(), c.get("current_price")
        errors = []
        df = None
        short = None  # exchange candles with a short history, used if nothing better exists
        if sym in kraken:
            try:
                d = _kraken_ohlc(kraken[sym])
                if _price_ok(d, ref, max_pct):
                    df, src = d, "kraken"
                    if len(d) < GOOD_HISTORY:
                        short, df = (d, "kraken"), None
                        errors.append(f"Kraken has only {len(d)} days")
                else:
                    errors.append("Kraken price mismatch")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"Kraken: {exc}")
            time.sleep(1.1)  # Kraken public limit ~1 req/s
        if df is None and sym in coinbase:
            try:
                d = _coinbase_ohlc(coinbase[sym], hist)
                if _price_ok(d, ref, max_pct):
                    df, src = d, "coinbase"
                    if len(d) < GOOD_HISTORY:
                        if short is None or len(d) > len(short[0]):
                            short = (d, "coinbase")
                        df = None
                        errors.append(f"Coinbase has only {len(d)} days")
                else:
                    errors.append("Coinbase price mismatch")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"Coinbase: {exc}")
        if df is not None:
            df = clean_ohlcv(df, hist)
            out[cid] = (df, "candle", src, False)
            stats[src] += 1
            write_json(candle_path("crypto", cid), df_to_candles(df, "candle", src))
            log.info("%s: %s candles (%d days)", sym, src, len(df))
            continue

        # CoinGecko fallback (close-only line data). Full refresh at most once per day per coin.
        cached_obj = read_json(candle_path("crypto", cid))
        cached = candles_to_df(cached_obj)
        fresh_today = (cached_obj and cached_obj.get("source") == "coingecko"
                       and (cached_obj.get("updated") or "")[:10] == now_utc().strftime("%Y-%m-%d"))
        try:
            if fresh_today and cached is not None:
                d = cached.copy()
                d.loc[today, ["open", "high", "low", "close"]] = ref
                d.loc[today, "volume"] = c.get("total_volume") or 0
                d = d.sort_index()
            else:
                d = _coingecko_line(cg, cid, hist)
            d = clean_ohlcv(d, hist)
            if short is not None and len(short[0]) >= len(d) - 5:
                # CoinGecko has no more history than the exchange: prefer real candles.
                raise _UseShort()
            out[cid] = (d, "line", "coingecko", False)
            stats["coingecko"] += 1
            obj = df_to_candles(d, "line", "coingecko")
            if fresh_today:
                obj["updated"] = cached_obj["updated"]
            write_json(candle_path("crypto", cid), obj)
            log.info("%s: CoinGecko line (%d days)%s", sym, len(d), f" [{'; '.join(errors)}]" if errors else "")
            continue
        except _UseShort:
            pass
        except Exception as exc:  # noqa: BLE001
            errors.append(f"CoinGecko: {exc}")

        if short is not None:
            d, src = short
            d = clean_ohlcv(d, hist)
            out[cid] = (d, "candle", src, False)
            stats[src] += 1
            write_json(candle_path("crypto", cid), df_to_candles(d, "candle", src))
            log.info("%s: %s candles (%d days)", sym, src, len(d))
            continue

        if cached is not None:
            out[cid] = (cached, (cached_obj or {}).get("kind", "candle"), "cache", True)
            stats["cache"] += 1
            failures.append({"symbol": sym, "reason": "; ".join(errors) + " (showing last saved data)"})
        else:
            failures.append({"symbol": sym, "reason": "; ".join(errors) or "No exchange lists this coin"})
    return out

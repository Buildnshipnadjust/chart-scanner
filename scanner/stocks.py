"""S&P 500 universe and daily candles (Yahoo via yfinance, Stooq fallback, cached in the store)."""
from __future__ import annotations

import io
import os
import time
from datetime import datetime, timedelta

import pandas as pd

from .common import (candle_path, candles_to_df, clean_ohlcv, df_to_candles, http_get, iso, log,
                     now_utc, read_json, write_json)

WIKI_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
GITHUB_CSV = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"


# ---------------------------------------------------------------- constituents
def _from_wikipedia() -> list[dict]:
    html = http_get(WIKI_URL, retries=2).text
    tables = pd.read_html(io.StringIO(html), attrs={"id": "constituents"})
    t = tables[0]
    return [{"symbol": str(r["Symbol"]).strip(), "name": str(r["Security"]).strip(),
             "sector": str(r["GICS Sector"]).strip()} for _, r in t.iterrows()]


def _from_github_csv() -> list[dict]:
    t = pd.read_csv(io.StringIO(http_get(GITHUB_CSV, retries=2).text))
    name_col = "Security" if "Security" in t.columns else "Name"
    sector_col = "GICS Sector" if "GICS Sector" in t.columns else "Sector"
    return [{"symbol": str(r["Symbol"]).strip(), "name": str(r[name_col]).strip(),
             "sector": str(r[sector_col]).strip()} for _, r in t.iterrows()]


def get_constituents(cfg: dict, state: dict, warnings: list) -> list[dict]:
    cached = state.get("sp500") or {}
    refresh_days = cfg["data"]["stocks"]["constituents_refresh_days"]
    fetched = cached.get("fetched")
    if cached.get("items") and fetched:
        age = now_utc() - datetime.fromisoformat(fetched.replace("Z", "+00:00"))
        if age < timedelta(days=refresh_days):
            return cached["items"]
    for source, fn in (("wikipedia", _from_wikipedia), ("github-datasets", _from_github_csv)):
        try:
            items = fn()
            if len(items) >= 450:  # sanity check
                state["sp500"] = {"fetched": iso(), "source": source, "items": items}
                log.info("S&P 500 list refreshed from %s (%d symbols)", source, len(items))
                return items
            warnings.append(f"S&P 500 list from {source} looked wrong ({len(items)} rows)")
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"Could not load S&P 500 list from {source}: {exc}")
            log.warning("constituents from %s failed: %s", source, exc)
    if cached.get("items"):
        warnings.append("Using the last saved S&P 500 list")
        return cached["items"]
    raise RuntimeError("No S&P 500 list available")


# ---------------------------------------------------------------- prices
def yahoo_symbol(sym: str) -> str:
    return sym.replace(".", "-")


def _yf_download(tickers: list[str], period: str, timeout: int = 30) -> dict[str, pd.DataFrame]:
    import yfinance as yf

    raw = yf.download(tickers, period=period, interval="1d", group_by="ticker", auto_adjust=True,
                      threads=True, progress=False, timeout=timeout, multi_level_index=True)
    out: dict[str, pd.DataFrame] = {}
    if raw is None or raw.empty:
        return out
    for t in tickers:
        try:
            sub = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
        except KeyError:
            continue
        sub = sub.rename(columns=str.lower)
        if "close" not in sub or sub["close"].dropna().empty:
            continue
        sub.index = pd.to_datetime(sub.index).tz_localize(None).normalize()
        out[t] = sub
    return out


def _stooq(sym: str, api_key: str, days: int) -> pd.DataFrame | None:
    s = sym.lower().replace(".", "-") + ".us"
    end = now_utc().date()
    start = end - timedelta(days=days + 10)
    resp = http_get("https://stooq.com/q/d/l/", params={
        "s": s, "i": "d", "d1": start.strftime("%Y%m%d"), "d2": end.strftime("%Y%m%d"), "apikey": api_key,
    }, retries=1)
    text = resp.text.strip()
    if not text.lower().startswith("date"):
        raise RuntimeError("Stooq did not return CSV (check STOOQ_API_KEY)")
    df = pd.read_csv(io.StringIO(text), parse_dates=["Date"], index_col="Date").rename(columns=str.lower)
    if "volume" not in df:
        df["volume"] = 0
    return df


def fetch_all(symbols: list[str], cfg: dict, failures: list, stats: dict, kind: str = "stocks",
              to_yahoo=yahoo_symbol, on_stooq=lambda s: True) -> dict[str, tuple[pd.DataFrame, str, bool]]:
    """Return {symbol: (df, source, stale)} for every symbol that has usable data.

    kind: candle folder. to_yahoo: our symbol -> Yahoo ticker. on_stooq: which symbols the US-only Stooq backup covers.
    """
    sc = cfg["data"]["stocks"]
    hist_days = cfg["data"]["history_days"]
    results: dict[str, tuple[pd.DataFrame, str, bool]] = {}

    cached: dict[str, pd.DataFrame] = {}
    full, incremental = [], []
    today = pd.Timestamp(now_utc().date())
    for s in symbols:
        df = candles_to_df(read_json(candle_path(kind, s)))
        long_enough = df is not None and (df.index[0] <= today - pd.Timedelta(days=hist_days - 30))
        if df is not None and long_enough and (today - df.index[-1]).days <= 20:
            cached[s] = df
            incremental.append(s)
        else:
            if df is not None:
                cached[s] = df
            full.append(s)

    def run_batches(syms: list[str], period: str) -> dict[str, pd.DataFrame]:
        got: dict[str, pd.DataFrame] = {}
        ymap = {to_yahoo(s): s for s in syms}
        ylist = list(ymap)
        bs = sc["batch_size"]
        for i in range(0, len(ylist), bs):
            batch = ylist[i:i + bs]
            todo = list(batch)
            for attempt in range(sc["retries"] + 1):
                try:
                    data = _yf_download(todo, period)
                except Exception as exc:  # noqa: BLE001
                    log.warning("Yahoo batch error (%s): %s", period, exc)
                    data = {}
                for y, df in data.items():
                    got[ymap[y]] = df
                todo = [y for y in todo if y not in data]
                if not todo:
                    break
                if attempt < sc["retries"]:
                    wait = sc["backoff_seconds"] * (2 ** attempt)
                    log.info("Yahoo: %d tickers missing, retrying in %ss", len(todo), wait)
                    time.sleep(wait)
            time.sleep(sc["pause_between_batches"])
        return got

    log.info("Yahoo: %d incremental, %d full downloads", len(incremental), len(full))
    inc_data = run_batches(incremental, "1mo") if incremental else {}
    refetch = []
    for s in incremental:
        new = inc_data.get(s)
        old = cached[s]
        if new is None:
            refetch.append(s)
            continue
        new = new.rename(columns=str.lower)
        # Ignore the newest saved candle: it may be an unfinished intraday candle.
        overlap = old.index.intersection(new.index)
        overlap = overlap[overlap < old.index[-1]]
        if len(overlap):
            a, b = old.loc[overlap, "close"], new.loc[overlap, "close"]
            # Prices are split/dividend-adjusted. If history changed, download the full year again.
            if ((a - b).abs() / b.abs()).max() > 0.005:
                refetch.append(s)
                continue
        merged = pd.concat([old[~old.index.isin(new.index)], new[["open", "high", "low", "close", "volume"]]])
        results[s] = (clean_ohlcv(merged, hist_days), "yahoo", False)

    full_list = full + refetch
    full_period = "2y" if hist_days > 365 else "1y"
    full_data = run_batches(full_list, full_period) if full_list else {}
    for s in full_list:
        if s in full_data:
            results[s] = (clean_ohlcv(full_data[s], hist_days), "yahoo", False)

    # Stooq fallback for anything still missing
    missing = [s for s in symbols if s not in results]
    stats["yahoo_ok"] = len(results)
    stooq_key = os.environ.get("STOOQ_API_KEY", "").strip()
    stats["stooq_ok"] = 0
    if missing and stooq_key:
        log.info("Stooq fallback for %d tickers", len(missing))
        for s in filter(on_stooq, missing):
            try:
                df = _stooq(s, stooq_key, hist_days)
                if df is not None and len(df):
                    results[s] = (clean_ohlcv(df, hist_days), "stooq", False)
                    stats["stooq_ok"] += 1
            except Exception as exc:  # noqa: BLE001
                log.warning("Stooq %s: %s", s, exc)
            time.sleep(0.5)

    # Last resort: keep the cached candles so the asset still shows (marked stale).
    for s in symbols:
        if s in results:
            continue
        if s in cached:
            results[s] = (cached[s], "cache", True)
            failures.append({"symbol": s, "reason": "Download failed; showing last saved data"})
        else:
            failures.append({"symbol": s, "reason": "No price data from Yahoo" + (" or Stooq" if stooq_key else "")})

    for s, (df, source, stale) in results.items():
        if not stale:
            write_json(candle_path(kind, s), df_to_candles(df, "candle", source))
    return results

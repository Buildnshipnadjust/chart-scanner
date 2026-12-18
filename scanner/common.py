"""Shared helpers: config, paths, HTTP with retries, JSON storage, candle files."""
from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("DATA_DIR", ROOT / "data"))          # public results (committed to main)
STORE_DIR = Path(os.environ.get("STORE_DIR", ROOT / ".store"))      # candles + state (the `data` branch)

USER_AGENT = "chart-scanner/1.0 (open-source market scanner; +https://github.com/Buildnshipnadjust/chart-scanner)"

log = logging.getLogger("scanner")


def setup_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")


def load_config() -> dict:
    with open(ROOT / "config.yaml", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None = None) -> str:
    return (dt or now_utc()).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# ---------------------------------------------------------------- HTTP
_session: requests.Session | None = None


def session() -> requests.Session:
    global _session
    if _session is None:
        _session = requests.Session()
        _session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json, text/html;q=0.9, */*;q=0.5"})
    return _session


def http_get(url: str, *, params=None, headers=None, retries: int = 3, backoff: float = 3.0,
             timeout: float = 20.0) -> requests.Response:
    """GET with retries and exponential backoff on network errors, 429 and 5xx."""
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            resp = session().get(url, params=params, headers=headers, timeout=timeout)
            if resp.status_code == 429 or resp.status_code >= 500:
                wait = backoff * (2 ** attempt)
                ra = resp.headers.get("Retry-After")
                if ra and ra.isdigit():
                    wait = max(wait, min(int(ra), 90))
                last_exc = requests.HTTPError(f"HTTP {resp.status_code} for {url}")
                if attempt < retries:
                    time.sleep(wait)
                    continue
            resp.raise_for_status()
            return resp
        except (requests.ConnectionError, requests.Timeout) as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(backoff * (2 ** attempt))
    raise last_exc or RuntimeError(f"GET failed: {url}")


# ---------------------------------------------------------------- JSON
def read_json(path: Path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write_json(path: Path, obj, compact: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        if compact:
            json.dump(obj, fh, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        else:
            json.dump(obj, fh, indent=1, ensure_ascii=False, allow_nan=False)
    os.replace(tmp, path)


def load_state() -> dict:
    return read_json(STORE_DIR / "state.json", {}) or {}


def save_state(state: dict) -> None:
    write_json(STORE_DIR / "state.json", state, compact=False)


# ---------------------------------------------------------------- candles
def safe_name(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", s)


def candle_path(kind: str, key: str) -> Path:
    return STORE_DIR / "candles" / kind / f"{safe_name(key)}.json"


def df_to_candles(df: pd.DataFrame, kind: str, source: str) -> dict:
    def col(c, nd):
        return [None if pd.isna(x) else round(float(x), nd) for x in df[c]]

    # Keep enough significant digits for tiny crypto prices.
    last = float(df["close"].iloc[-1]) if len(df) else 1.0
    nd = 2 if last >= 100 else 4 if last >= 1 else 8
    return {
        "kind": kind,  # "candle" (real OHLC) or "line" (close only)
        "source": source,
        "updated": iso(),
        "d": [i.strftime("%Y-%m-%d") for i in df.index],
        "o": col("open", nd), "h": col("high", nd), "l": col("low", nd), "c": col("close", nd),
        "v": [None if pd.isna(x) else round(float(x)) for x in df["volume"]],
    }


def candles_to_df(obj: dict | None) -> pd.DataFrame | None:
    if not obj or not obj.get("d"):
        return None
    df = pd.DataFrame({"open": obj["o"], "high": obj["h"], "low": obj["l"], "close": obj["c"],
                       "volume": obj["v"]}, index=pd.to_datetime(obj["d"]))
    return df.astype(float)


def clean_ohlcv(df: pd.DataFrame, history_days: int) -> pd.DataFrame:
    df = df.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].astype(float)
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df = df.dropna(subset=["close"])
    df["volume"] = df["volume"].fillna(0)
    for c in ("open", "high", "low"):
        df[c] = df[c].fillna(df["close"])
    if len(df):
        cutoff = df.index[-1] - pd.Timedelta(days=history_days + 5)
        df = df[df.index >= cutoff]
    return df

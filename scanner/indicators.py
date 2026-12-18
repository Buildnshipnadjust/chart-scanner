"""Technical indicators on a daily OHLCV DataFrame (columns: open, high, low, close, volume)."""
from __future__ import annotations

import numpy as np
import pandas as pd


def sma(series: pd.Series, period: int) -> pd.Series:
    return series.rolling(period, min_periods=period).mean()


def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False, min_periods=period).mean()


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Wilder's RSI."""
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    # No losses at all -> RSI 100
    out = out.where(~((avg_loss == 0) & (avg_gain > 0)), 100.0)
    return out


def macd(close: pd.Series, fast: int, slow: int, signal: int):
    line = ema(close, fast) - ema(close, slow)
    sig = line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    return line, sig, line - sig


def bollinger(close: pd.Series, period: int, num_std: float):
    mid = sma(close, period)
    std = close.rolling(period, min_periods=period).std(ddof=0)
    upper = mid + num_std * std
    lower = mid - num_std * std
    width = (upper - lower) / mid
    return mid, upper, lower, width


def crossed_above(a: pd.Series, b: pd.Series, lookback: int) -> int | None:
    """Return how many bars ago `a` crossed above `b` within `lookback` bars (0 = today), else None."""
    diff = (a - b).dropna()
    if len(diff) < 2:
        return None
    for i in range(min(lookback, len(diff) - 1)):
        cur = diff.iloc[-1 - i]
        prev = diff.iloc[-2 - i]
        if cur > 0 and prev <= 0:
            return i
    return None


def crossed_below(a: pd.Series, b: pd.Series, lookback: int) -> int | None:
    return crossed_above(b, a, lookback)

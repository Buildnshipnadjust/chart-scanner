"""Turn indicators into scored, plain-language signals."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import indicators as ind


def _sig(sid: str, cat: str, pts: float, text: str) -> dict:
    return {"id": sid, "cat": cat, "pts": round(float(pts), 1), "text": text}


def _r(x, nd=2):
    if x is None:
        return None
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    if math.isnan(x) or math.isinf(x):
        return None
    return round(x, nd)


def label_for(score: float, cfg: dict) -> str:
    t = cfg["scoring"]["labels"]
    if score >= t["strong_bullish"]:
        return "Strong Bullish"
    if score >= t["bullish"]:
        return "Bullish"
    if score <= t["strong_bearish"]:
        return "Strong Bearish"
    if score <= t["bearish"]:
        return "Bearish"
    return "Neutral"


def evaluate(df: pd.DataFrame, cfg: dict) -> dict:
    """Score one asset. `df` has a DatetimeIndex and open/high/low/close/volume columns."""
    close, high, low, vol = df["close"], df["high"], df["low"], df["volume"]
    last = float(close.iloc[-1])
    prev_close = float(close.iloc[-2]) if len(close) > 1 else last
    signals: list[dict] = []
    values: dict = {}

    # ---------------- Trend ----------------
    t = cfg["trend"]
    fast_n, slow_n = t["sma_fast"], t["sma_slow"]
    s_fast, s_slow = ind.sma(close, fast_n), ind.sma(close, slow_n)
    f, s = s_fast.iloc[-1], s_slow.iloc[-1]
    values["sma_fast"], values["sma_slow"] = _r(f, 4), _r(s, 4)
    if not np.isnan(f):
        if last > f:
            signals.append(_sig("above_sma_fast", "Trend", t["price_vs_fast_points"],
                                f"Price is above its {fast_n}-day average (short-term uptrend)."))
        else:
            signals.append(_sig("below_sma_fast", "Trend", -t["price_vs_fast_points"],
                                f"Price is below its {fast_n}-day average (short-term downtrend)."))
    if not np.isnan(s):
        if last > s:
            signals.append(_sig("above_sma_slow", "Trend", t["price_vs_slow_points"],
                                f"Price is above its {slow_n}-day average (long-term uptrend)."))
        else:
            signals.append(_sig("below_sma_slow", "Trend", -t["price_vs_slow_points"],
                                f"Price is below its {slow_n}-day average (long-term downtrend)."))
    if not np.isnan(f) and not np.isnan(s):
        golden = ind.crossed_above(s_fast, s_slow, t["cross_lookback_days"])
        death = ind.crossed_below(s_fast, s_slow, t["cross_lookback_days"])
        if golden is not None:
            signals.append(_sig("golden_cross", "Trend", t["cross_points"],
                                f"Golden cross: the {fast_n}-day average just crossed above the "
                                f"{slow_n}-day average ({_ago(golden)}). Often the start of a longer uptrend."))
        elif death is not None:
            signals.append(_sig("death_cross", "Trend", -t["cross_points"],
                                f"Death cross: the {fast_n}-day average just crossed below the "
                                f"{slow_n}-day average ({_ago(death)}). Often the start of a longer downtrend."))
        elif f > s:
            signals.append(_sig("fast_above_slow", "Trend", t["fast_vs_slow_points"],
                                f"The {fast_n}-day average is above the {slow_n}-day average (healthy uptrend)."))
        else:
            signals.append(_sig("fast_below_slow", "Trend", -t["fast_vs_slow_points"],
                                f"The {fast_n}-day average is below the {slow_n}-day average (weak trend)."))

    # ---------------- Momentum ----------------
    m = cfg["momentum"]
    r = ind.rsi(close, m["rsi_period"]).iloc[-1]
    values["rsi"] = _r(r, 1)
    if not np.isnan(r):
        if r >= m["rsi_overbought"]:
            signals.append(_sig("rsi_overbought", "Momentum", -m["rsi_extreme_points"],
                                f"RSI is {r:.0f}: overbought. The price rose fast and may pull back."))
        elif r <= m["rsi_oversold"]:
            signals.append(_sig("rsi_oversold", "Momentum", m["rsi_extreme_points"],
                                f"RSI is {r:.0f}: oversold. The price fell fast and may bounce."))
        elif r >= 50:
            signals.append(_sig("rsi_bullish", "Momentum", m["rsi_bias_points"],
                                f"RSI is {r:.0f}: buyers have the upper hand."))
        else:
            signals.append(_sig("rsi_bearish", "Momentum", -m["rsi_bias_points"],
                                f"RSI is {r:.0f}: sellers have the upper hand."))

    line, sig_line, hist = ind.macd(close, m["macd_fast"], m["macd_slow"], m["macd_signal"])
    values["macd"], values["macd_signal"] = _r(line.iloc[-1], 4), _r(sig_line.iloc[-1], 4)
    if not np.isnan(hist.iloc[-1]):
        up = ind.crossed_above(line, sig_line, m["macd_cross_lookback_days"])
        dn = ind.crossed_below(line, sig_line, m["macd_cross_lookback_days"])
        if up is not None and (dn is None or up < dn):
            signals.append(_sig("macd_bull_cross", "Momentum", m["macd_cross_points"],
                                f"MACD bullish crossover ({_ago(up)}): momentum is turning up."))
        elif dn is not None:
            signals.append(_sig("macd_bear_cross", "Momentum", -m["macd_cross_points"],
                                f"MACD bearish crossover ({_ago(dn)}): momentum is turning down."))
        elif hist.iloc[-1] > 0:
            signals.append(_sig("macd_above", "Momentum", m["macd_position_points"],
                                "MACD is above its signal line (positive momentum)."))
        else:
            signals.append(_sig("macd_below", "Momentum", -m["macd_position_points"],
                                "MACD is below its signal line (negative momentum)."))

    # ---------------- Breakouts ----------------
    b = cfg["breakouts"]
    hit_long = False
    for key, n, pts in (("long", b["long_window"], b["long_points"]),
                        ("short", b["short_window"], b["short_points"])):
        if len(close) <= n:
            continue
        prior_high = high.iloc[-n - 1:-1].max()
        prior_low = low.iloc[-n - 1:-1].min()
        if key == "short" and hit_long:
            break
        if last > prior_high:
            signals.append(_sig(f"high_{n}", "Breakout", pts,
                                f"New {n}-day high: price broke above its highest level of the last {n} days."))
            hit_long = key == "long"
        elif last < prior_low:
            signals.append(_sig(f"low_{n}", "Breakout", -pts,
                                f"New {n}-day low: price fell below its lowest level of the last {n} days."))
            hit_long = key == "long"

    # ---------------- Volume ----------------
    v = cfg["volume"]
    n = v["average_window"]
    if len(vol) > n and vol.iloc[-n - 1:-1].sum() > 0:
        avg = vol.iloc[-n - 1:-1].mean()
        ratio = float(vol.iloc[-1] / avg) if avg > 0 else 0.0
        values["volume_ratio"] = _r(ratio, 2)
        if ratio >= v["spike_ratio"]:
            if last >= prev_close:
                signals.append(_sig("volume_spike_up", "Volume", v["spike_points"],
                                    f"Volume is {ratio:.1f}x its {n}-day average on an up day: strong buying."))
            else:
                signals.append(_sig("volume_spike_down", "Volume", -v["spike_points"],
                                    f"Volume is {ratio:.1f}x its {n}-day average on a down day: heavy selling."))

    # ---------------- Volatility ----------------
    bb = cfg["volatility"]
    mid, upper, lower, width = ind.bollinger(close, bb["bb_period"], bb["bb_std"])
    values["bb_upper"], values["bb_lower"] = _r(upper.iloc[-1], 4), _r(lower.iloc[-1], 4)
    w = width.dropna()
    if len(w) >= max(30, bb["bb_period"]):
        hist_w = w.iloc[-bb["squeeze_lookback"]:]
        thresh = float(np.percentile(hist_w, bb["squeeze_percentile"]))
        recent = w.iloc[-bb["breakout_recent_days"] - 1:]
        squeeze_recent = bool((recent <= thresh).any())
        squeeze_now = bool(w.iloc[-1] <= thresh)
        values["squeeze"] = squeeze_now
        if squeeze_recent and last > upper.iloc[-1]:
            signals.append(_sig("bb_breakout_up", "Volatility", bb["breakout_points"],
                                "Bollinger squeeze breakout UP: after a quiet period, price burst above the upper band."))
        elif squeeze_recent and last < lower.iloc[-1]:
            signals.append(_sig("bb_breakout_down", "Volatility", -bb["breakout_points"],
                                "Bollinger squeeze breakout DOWN: after a quiet period, price broke below the lower band."))
        elif squeeze_now:
            signals.append(_sig("bb_squeeze", "Volatility", 0,
                                "Bollinger squeeze: volatility is unusually low. A big move often follows (direction unknown)."))

    raw = sum(s["pts"] for s in signals)
    score = max(-100.0, min(100.0, raw * cfg["scoring"]["multiplier"]))
    score = round(score)
    return {
        "score": score,
        "label": label_for(score, cfg),
        "signals": signals,
        "values": values,
    }


def _ago(i: int) -> str:
    return "today" if i == 0 else ("1 day ago" if i == 1 else f"{i} days ago")

"""Turn indicators into scored, plain-language signals."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import indicators as ind


def _sig(sid: str, cat: str, pts: float, text: str, draw: dict | None = None) -> dict:
    out = {"id": sid, "cat": cat, "pts": round(float(pts), 1), "text": text}
    if draw:
        out["draw"] = draw
    return out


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
    idx = df.index

    def day(i: int) -> str:  # i = bars ago
        return idx[-1 - i].strftime("%Y-%m-%d")

    # ---------------- Trend ----------------
    t = cfg["trend"]
    fast_n, slow_n = t["sma_fast"], t["sma_slow"]
    s_fast, s_slow = ind.sma(close, fast_n), ind.sma(close, slow_n)
    f, s = s_fast.iloc[-1], s_slow.iloc[-1]
    values["sma_fast"], values["sma_slow"] = _r(f, 4), _r(s, 4)
    if not np.isnan(f):
        if last > f:
            signals.append(_sig("above_sma_fast", "Trend", t["price_vs_fast_points"],
                                f"Price is above its {fast_n}-day average (short-term uptrend).", {"t": "sma", "n": fast_n}))
        else:
            signals.append(_sig("below_sma_fast", "Trend", -t["price_vs_fast_points"],
                                f"Price is below its {fast_n}-day average (short-term downtrend).", {"t": "sma", "n": fast_n}))
    if not np.isnan(s):
        if last > s:
            signals.append(_sig("above_sma_slow", "Trend", t["price_vs_slow_points"],
                                f"Price is above its {slow_n}-day average (long-term uptrend).", {"t": "sma", "n": slow_n}))
        else:
            signals.append(_sig("below_sma_slow", "Trend", -t["price_vs_slow_points"],
                                f"Price is below its {slow_n}-day average (long-term downtrend).", {"t": "sma", "n": slow_n}))
    if not np.isnan(f) and not np.isnan(s):
        golden = ind.crossed_above(s_fast, s_slow, t["cross_lookback_days"])
        death = ind.crossed_below(s_fast, s_slow, t["cross_lookback_days"])
        if golden is not None:
            signals.append(_sig("golden_cross", "Trend", t["cross_points"],
                                f"Golden cross: the {fast_n}-day average just crossed above the "
                                f"{slow_n}-day average ({_ago(golden)}). Often the start of a longer uptrend.",
                                {"t": "mark", "d": day(golden), "pane": "price", "label": "Golden cross"}))
        elif death is not None:
            signals.append(_sig("death_cross", "Trend", -t["cross_points"],
                                f"Death cross: the {fast_n}-day average just crossed below the "
                                f"{slow_n}-day average ({_ago(death)}). Often the start of a longer downtrend.",
                                {"t": "mark", "d": day(death), "pane": "price", "label": "Death cross"}))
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
                                f"RSI is {r:.0f}: overbought. The price rose fast and may pull back.",
                                {"t": "rsi", "level": m["rsi_overbought"]}))
        elif r <= m["rsi_oversold"]:
            signals.append(_sig("rsi_oversold", "Momentum", m["rsi_extreme_points"],
                                f"RSI is {r:.0f}: oversold. The price fell fast and may bounce.",
                                {"t": "rsi", "level": m["rsi_oversold"]}))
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
                                f"MACD bullish crossover ({_ago(up)}): momentum is turning up.",
                                {"t": "mark", "d": day(up), "pane": "macd", "label": "MACD cross"}))
        elif dn is not None:
            signals.append(_sig("macd_bear_cross", "Momentum", -m["macd_cross_points"],
                                f"MACD bearish crossover ({_ago(dn)}): momentum is turning down.",
                                {"t": "mark", "d": day(dn), "pane": "macd", "label": "MACD cross"}))
        elif hist.iloc[-1] > 0:
            signals.append(_sig("macd_above", "Momentum", m["macd_position_points"],
                                "MACD is above its signal line (positive momentum)."))
        else:
            signals.append(_sig("macd_below", "Momentum", -m["macd_position_points"],
                                "MACD is below its signal line (negative momentum)."))

    # ---------------- Divergences ----------------
    if "divergence" in cfg:
        rsi_series = ind.rsi(close, m["rsi_period"])
        trend_up = None if np.isnan(s) else bool(last > s)
        signals.extend(_divergences(df, rsi_series, cfg["divergence"], trend_up))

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
                                f"New {n}-day high: price broke above its highest level of the last {n} days.",
                                {"t": "level", "v": _r(prior_high, 8), "from": day(n), "to": day(0), "label": f"{n}-day high"}))
            hit_long = key == "long"
        elif last < prior_low:
            signals.append(_sig(f"low_{n}", "Breakout", -pts,
                                f"New {n}-day low: price fell below its lowest level of the last {n} days.",
                                {"t": "level", "v": _r(prior_low, 8), "from": day(n), "to": day(0), "label": f"{n}-day low"}))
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
                                    f"Volume is {ratio:.1f}x its {n}-day average on an up day: strong buying.",
                                    {"t": "mark", "d": day(0), "pane": "vol", "label": f"{ratio:.1f}x volume"}))
            else:
                signals.append(_sig("volume_spike_down", "Volume", -v["spike_points"],
                                    f"Volume is {ratio:.1f}x its {n}-day average on a down day: heavy selling.",
                                    {"t": "mark", "d": day(0), "pane": "vol", "label": f"{ratio:.1f}x volume"}))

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
                                "Bollinger squeeze breakout UP: after a quiet period, price burst above the upper band.",
                                {"t": "bb", "d": day(0), "label": "Squeeze breakout"}))
        elif squeeze_recent and last < lower.iloc[-1]:
            signals.append(_sig("bb_breakout_down", "Volatility", -bb["breakout_points"],
                                "Bollinger squeeze breakout DOWN: after a quiet period, price broke below the lower band.",
                                {"t": "bb", "d": day(0), "label": "Squeeze breakdown"}))
        elif squeeze_now:
            signals.append(_sig("bb_squeeze", "Volatility", 0,
                                "Bollinger squeeze: volatility is unusually low. A big move often follows (direction unknown).",
                                {"t": "bb", "d": day(0), "label": "Squeeze"}))

    # ---------------- Chart patterns ----------------
    if "patterns" in cfg:
        signals.extend(_head_shoulders(df, cfg["patterns"]))

    raw = sum(s["pts"] for s in signals)
    score = max(-100.0, min(100.0, raw * cfg["scoring"]["multiplier"]))
    score = round(score)
    return {
        "score": score,
        "label": label_for(score, cfg),
        "signals": signals,
        "values": values,
        "setup": _setup(signals, last, values, cfg),
    }


def _ago(i: int) -> str:
    return "today" if i == 0 else ("1 day ago" if i == 1 else f"{i} days ago")


def _pivots(series: pd.Series, k: int, kind: str, min_right: int | None = None, bounce_pct: float = 0.0,
            close: np.ndarray | None = None) -> list[int]:
    """Positions of swing lows ("low") or highs ("high"): the extreme of k bars on the left and k bars on the
    right. The newest swings may have fewer bars on the right (at least `min_right`), so a bounce that
    started yesterday is not missed."""
    v = series.to_numpy(dtype=float)
    n = len(v)
    min_right = k if min_right is None else min_right
    out = []
    for i in range(k, n - min_right):
        if np.isnan(v[i]):
            continue
        win = v[i - k:min(n, i + k + 1)]
        ok = (kind == "low" and v[i] == np.nanmin(win) and v[i] < v[i - 1]) or \
             (kind == "high" and v[i] == np.nanmax(win) and v[i] > v[i - 1])
        if ok and n - 1 - i < k and bounce_pct and close is not None:
            # Not fully confirmed yet: price must already have moved away from the swing.
            after = close[i + 1:]
            move = (after.max() / v[i] - 1) if kind == "low" else (1 - after.min() / v[i])
            ok = move * 100 >= bounce_pct
        if ok:
            out.append(i)
    return out


def _turning_point(v: np.ndarray, i: int, reach: int, sign: int) -> int | None:
    """Position of the real low (sign=1) or high (sign=-1) of `v` within `reach` bars of bar `i`.
    None if `v` keeps going beyond that point, or if it is the newest bar (it may still go further)."""
    lo, hi = max(1, i - reach), min(len(v) - 1, i + reach + 1)
    seg = sign * v[lo:hi]
    if not len(seg) or np.isnan(seg).any():
        return None
    j = lo + int(np.argmin(seg))
    return j if sign * v[j - 1] >= sign * v[j] <= sign * v[j + 1] else None


def _line_is_clean(v: np.ndarray, a: int, b: int, sign: int, tol: float) -> bool:
    """True if nothing between bars a and b sticks out through the straight line a-b by more than `tol`
    (below a line under lows, above a line over highs)."""
    line = np.linspace(v[a], v[b], b - a + 1)
    return bool(np.all(sign * (v[a:b + 1] - line) >= -tol))


def _divergences(df: pd.DataFrame, rsi_s: pd.Series, dc: dict, trend_up: bool | None = None) -> list[dict]:
    """Compare two swings in price with the matching swings in RSI. Both lines must rest on real turning points
    and may not cut through the candles or the RSI curve in between. Wicks are tried first, then candle bodies."""
    n = len(df)
    k = dc["pivot_window"]
    start = max(0, n - dc["lookback_days"] - 1)
    reach = dc.get("rsi_match_days", 2)
    tol_rsi = dc.get("line_tolerance_rsi", 1)
    rsi_v = rsi_s.to_numpy(dtype=float)
    op, close = df["open"].to_numpy(dtype=float), df["close"].to_numpy(dtype=float)
    high, low = df["high"].to_numpy(dtype=float), df["low"].to_numpy(dtype=float)
    prev = np.concatenate([close[:1], close[:-1]])
    true_range = np.maximum(high, prev) - np.minimum(low, prev)
    needs = dc.get("hidden_needs_trend", True)
    hid_bull_ok, hid_bear_ok = (not needs or trend_up is True), (not needs or trend_up is False)

    def classify(kind: str, dp: float, dr: float, first_rsi: float):
        if kind == "low" and dp < 0 < dr and first_rsi <= dc.get("regular_bull_max_rsi", 100):
            return ("bull_div", dc["regular_points"], "Bullish RSI divergence: price made a lower low but RSI made a "
                    "higher low. Selling pressure is fading and a reversal up is possible.")
        if kind == "low" and dp > 0 > dr and hid_bull_ok:
            return ("hidden_bull_div", dc["hidden_points"], "Hidden bullish divergence: price made a higher low "
                    "while RSI made a lower low. The uptrend is likely to continue.")
        if kind == "high" and dp > 0 > dr and first_rsi >= dc.get("regular_bear_min_rsi", 0):
            return ("bear_div", -dc["regular_points"], "Bearish RSI divergence: price made a higher high but RSI "
                    "made a lower high. Buying pressure is fading and a reversal down is possible.")
        if kind == "high" and dp < 0 < dr and hid_bear_ok:
            return ("hidden_bear_div", -dc["hidden_points"], "Hidden bearish divergence: price made a lower high "
                    "while RSI made a higher high. The downtrend is likely to continue.")
        return None

    def find(kind: str) -> dict | None:
        sign = 1 if kind == "low" else -1
        wick = low if kind == "low" else high
        body = np.minimum(op, close) if kind == "low" else np.maximum(op, close)
        piv = [i for i in _pivots(df[kind], k, kind, dc.get("confirm_bars", 1), dc.get("early_bounce_pct", 3),
                                  close) if i >= start]
        for p2 in reversed(piv):
            if n - 1 - p2 > dc["max_age_days"]:
                break
            if np.any(sign * (wick[p2 + 1:] - wick[p2]) < 0):
                continue  # price already went beyond this swing, so the signal failed
            r2 = _turning_point(rsi_v, p2, reach, sign)
            if r2 is None:
                continue
            for p1 in reversed([i for i in piv if p2 - i >= dc["min_separation_days"]]):
                r1 = _turning_point(rsi_v, p1, reach, sign)
                if r1 is None or r1 >= r2:
                    continue
                dr = rsi_v[r2] - rsi_v[r1]
                if abs(dr) < dc["min_rsi_difference"] or not _line_is_clean(rsi_v, r1, r2, sign, tol_rsi):
                    continue
                tol = dc.get("line_tolerance_range", 0.15) * float(np.mean(true_range[p1:p2 + 1]))
                for v, a, b in ((wick, p1, p2),
                                (body, _turning_point(body, p1, 1, sign), _turning_point(body, p2, 1, sign))):
                    if a is None or b is None or not _line_is_clean(v, a, b, sign, tol):
                        continue
                    hit = classify(kind, v[b] - v[a], dr, rsi_v[r1])
                    if hit:
                        def pt(x, val, nd):
                            return [df.index[x].strftime("%Y-%m-%d"), _r(val, nd)]
                        return _sig(hit[0], "Divergence", hit[1], hit[2],
                                    {"t": "div", "side": kind, "p": [pt(a, v[a], 8), pt(b, v[b], 8)],
                                     "r": [pt(r1, rsi_v[r1], 2), pt(r2, rsi_v[r2], 2)]})
        return None

    return [x for x in (find("low"), find("high")) if x]


# Signals that mark a possible trade entry (reversal or breakout), shown as "setups" even when the
# overall trend score points the other way.
BULL_SETUPS = {"bull_div", "hidden_bull_div", "inv_hs_breakout", "inv_hs_forming", "rsi_oversold",
               "bb_breakout_up", "golden_cross", "macd_bull_cross", "high_55"}
BEAR_SETUPS = {"bear_div", "hidden_bear_div", "hs_breakdown", "hs_forming", "rsi_overbought",
               "bb_breakout_down", "death_cross", "macd_bear_cross", "low_55"}
STRONG = {"bull_div", "hidden_bull_div", "inv_hs_breakout", "inv_hs_forming",
          "bear_div", "hidden_bear_div", "hs_breakdown", "hs_forming", "bb_breakout_up", "bb_breakout_down"}


def _setup(signals: list[dict], last: float, values: dict, cfg: dict) -> dict | None:
    ids = {x["id"] for x in signals}
    bull = [i for i in ids if i in BULL_SETUPS]
    bear = [i for i in ids if i in BEAR_SETUPS]
    # A setup needs at least one pattern-type signal (divergence, H&S, squeeze breakout),
    # or two of the lighter ones together.
    def qualifies(lst):
        return any(i in STRONG for i in lst) or len(lst) >= 2
    bull = bull if qualifies(bull) else []
    bear = bear if qualifies(bear) else []
    if not bull and not bear:
        return None
    direction = "bull" if len(bull) >= len(bear) else "bear"
    chosen = bull if direction == "bull" else bear
    t = cfg["trend"]
    targets = []
    for key, n in (("sma_fast", t["sma_fast"]), ("sma_slow", t["sma_slow"])):
        v = values.get(key)
        if v is None:
            continue
        if (direction == "bull" and v > last) or (direction == "bear" and v < last):
            targets.append({"label": f"{n}-day average", "v": v, "pct": _r((v / last - 1) * 100, 1)})
    for x in signals:
        g = x.get("draw") or {}
        if x["id"] in chosen and g.get("target") is not None:
            targets.append({"label": "Pattern target", "v": g["target"], "pct": _r((g["target"] / last - 1) * 100, 1)})
    targets.sort(key=lambda z: abs(z["pct"] or 0))
    against = (direction == "bull" and values.get("sma_slow") is not None and last < values["sma_slow"]) or \
              (direction == "bear" and values.get("sma_slow") is not None and last > values["sma_slow"])
    return {"dir": direction, "ids": sorted(chosen), "targets": targets, "against_trend": bool(against)}


def _head_shoulders(df: pd.DataFrame, pc: dict) -> list[dict]:
    """Head & shoulders (bearish) and inverse head & shoulders (bullish) on daily candles."""
    out = []
    n = len(df)
    k = pc["pivot_window"]
    start = max(0, n - pc["lookback_days"])
    close = df["close"].to_numpy(dtype=float)
    high = df["high"].to_numpy(dtype=float)
    low = df["low"].to_numpy(dtype=float)
    days = [d.strftime("%Y-%m-%d") for d in df.index]

    for inverse in (False, True):
        ext = low if inverse else high           # the shoulders/head
        opp = high if inverse else low           # the neckline troughs/peaks
        sign = -1 if inverse else 1               # flip comparisons for the inverse pattern
        piv = [i for i in _pivots(df["low" if inverse else "high"], k, "low" if inverse else "high", 1,
                                  pc.get("early_bounce_pct", 3), close) if i >= start]
        found = None
        for m in range(len(piv) - 1, 1, -1):
            i, j, l = piv[m - 2], piv[m - 1], piv[m]
            if n - 1 - l > pc["max_age_days"]:
                break
            if j - i < pc["min_spacing_days"] or l - j < pc["min_spacing_days"] or l - i > pc["max_width_days"]:
                continue
            L, H, R = ext[i], ext[j], ext[l]
            # head must stick out beyond both shoulders
            if sign * (H - L) < pc["min_head_pct"] / 100 * L or sign * (H - R) < pc["min_head_pct"] / 100 * R:
                continue
            if abs(L - R) / max(abs(L), abs(R)) * 100 > pc["shoulder_tolerance_pct"]:
                continue
            seg1, seg2 = opp[i + 1:j], opp[j + 1:l]
            if not len(seg1) or not len(seg2):
                continue
            t1 = i + 1 + int(np.argmin(seg1) if not inverse else np.argmax(seg1))
            t2 = j + 1 + int(np.argmin(seg2) if not inverse else np.argmax(seg2))
            slope = (opp[t2] - opp[t1]) / (t2 - t1)
            neck = lambda x: opp[t1] + (x - t1) * slope  # noqa: E731
            # shoulders clearly beyond the neckline
            if sign * (L - neck(i)) <= 0.01 * L or sign * (R - neck(l)) <= 0.01 * R:
                continue
            # a reversal pattern needs a trend into it
            pre = i - pc["prior_trend_days"]
            if pre >= 0 and sign * (L - close[pre]) <= 0:
                continue
            # invalid if price went beyond the head after the right shoulder
            after = close[l + 1:]
            if len(after) and np.any(sign * (after - H) > 0):
                continue
            brk = None
            for x in range(l + 1, n):
                if sign * (close[x] - neck(x)) < 0:
                    brk = x
                    break
            if brk is not None and n - 1 - brk > pc["breakout_max_age_days"]:
                continue
            height = abs(H - neck(j))
            target = neck(n - 1) - sign * height
            found = (i, t1, j, t2, l, brk, target)
            break
        if not found:
            continue
        i, t1, j, t2, l, brk, target = found
        neck_end = opp[t1] + (n - 1 - t1) * (opp[t2] - opp[t1]) / (t2 - t1)
        draw = {"t": "hs", "inverse": inverse,
                "pts": [[days[x], _r(v, 8)] for x, v in ((i, ext[i]), (t1, opp[t1]), (j, ext[j]), (t2, opp[t2]), (l, ext[l]))],
                "neck": [[days[t1], _r(opp[t1], 8)], [days[n - 1], _r(neck_end, 8)]],
                "target": _r(target, 8)}
        if inverse:
            if brk is not None:
                out.append(_sig("inv_hs_breakout", "Pattern", pc["breakout_points"],
                                f"Inverse head & shoulders breakout: price closed above the neckline ({_ago(n - 1 - brk)}). "
                                f"Classic bottom pattern; measured target about {target:.2f}.", draw))
            else:
                out.append(_sig("inv_hs_forming", "Pattern", pc["forming_points"],
                                "Inverse head & shoulders forming: a possible bottom. It confirms when price closes "
                                f"above the neckline (now about {neck_end:.2f}).", draw))
        else:
            if brk is not None:
                out.append(_sig("hs_breakdown", "Pattern", -pc["breakout_points"],
                                f"Head & shoulders breakdown: price closed below the neckline ({_ago(n - 1 - brk)}). "
                                f"Classic top pattern; measured target about {target:.2f}.", draw))
            else:
                out.append(_sig("hs_forming", "Pattern", -pc["forming_points"],
                                "Head & shoulders forming: a possible top. It confirms when price closes "
                                f"below the neckline (now about {neck_end:.2f}).", draw))
    return out

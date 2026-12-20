from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from app.services.indicators import _adx, _atr, _ema, _rsi, get_cambodia_session
from app.services.sessions import get_session_windows, sessions_at_hour

KH_TZ = timezone(timedelta(hours=7))


def _pip_size(symbol: str, price: float) -> float:
    s = symbol.upper()
    if s.startswith("XAU"):
        return 0.10  # 1 pip = $0.10 on Gold (matches EA pip math: 15 pips = $1.50, 22 pips = $2.20)
    if price < 10:
        return 0.0001
    if price > 10000:
        return 1.0
    return 0.1


def _is_news_blackout(upcoming_news: list[dict[str, Any]] | None, window_min: int) -> tuple[bool, str]:
    for ev in upcoming_news or []:
        if ev.get("impact") == "High" and ev.get("currency") in ("USD", "EUR"):
            mins = ev.get("minutes_until")
            if mins is not None and -window_min <= mins <= window_min:
                return True, f"{ev.get('currency')} {ev.get('title')} ({mins:+d}m)"
    return False, ""


def _in_cambodia_sessions(kh_hour: int) -> dict[str, bool]:
    # Hours follow the v8 EA inputs and shift 1h with US DST (see sessions.py).
    return sessions_at_hour(kh_hour)


def _kz_text() -> str:
    w = get_session_windows()["windows"]

    def fmt(k: str) -> str:
        return f"{w[k]['start']:02d}–{w[k]['end']:02d}"

    return f"Ldn {fmt('london_kz')} / NY {fmt('ny_kz')}"


def _avg_atr(candles: list[dict[str, float]], period: int = 14, avg_len: int = 50) -> tuple[float, float]:
    if len(candles) < period + 5:
        a = _atr(candles, period)
        return a, a
    cur_atr = _atr(candles, period)
    # Rolling mean of true ranges over last avg_len bars
    trs: list[float] = []
    start = max(1, len(candles) - avg_len)
    for i in range(start, len(candles)):
        high_, low_, prev_close = candles[i]["high"], candles[i]["low"], candles[i - 1]["close"]
        trs.append(max(high_ - low_, abs(high_ - prev_close), abs(low_ - prev_close)))
    mean_tr = sum(trs) / len(trs) if trs else cur_atr
    return cur_atr, max(mean_tr, 1e-9)


def _compute_liquidity_levels(m5_closed: list[dict[str, float]], h1_closed: list[dict[str, float]]) -> dict[str, float]:
    """Compute Asian H/L (EA Asian range, DST-aware) and Previous Day H/L (PDH/PDL) from live candles."""
    asian_highs: list[float] = []
    asian_lows: list[float] = []
    now_kh = datetime.now(KH_TZ)
    today_date = now_kh.date()
    asian = get_session_windows()["windows"]["asian_range"]
    prev_day_highs: list[float] = []
    prev_day_lows: list[float] = []

    for c in m5_closed:
        t = c["time"]
        ts = t / 1000.0 if isinstance(t, (int, float)) and t > 10_000_000_000 else float(t)
        dt = datetime.fromtimestamp(ts, tz=KH_TZ)
        if dt.date() == today_date and asian["start"] <= dt.hour < asian["end"]:
            asian_highs.append(c["high"])
            asian_lows.append(c["low"])

    for c in h1_closed:
        t = c["time"]
        ts = t / 1000.0 if isinstance(t, (int, float)) and t > 10_000_000_000 else float(t)
        dt = datetime.fromtimestamp(ts, tz=KH_TZ)
        if dt.date() < today_date and (today_date - dt.date()).days <= 3:
            prev_day_highs.append(c["high"])
            prev_day_lows.append(c["low"])

    # Fallback to recent 48-bar dealing range if current day hasn't finished Asian window
    recent = m5_closed[-48:] if len(m5_closed) >= 48 else m5_closed
    return {
        "asian_high": max(asian_highs) if asian_highs else max(c["high"] for c in recent),
        "asian_low": min(asian_lows) if asian_lows else min(c["low"] for c in recent),
        "pdh": max(prev_day_highs[-24:]) if prev_day_highs else max(c["high"] for c in h1_closed[-24:]),
        "pdl": min(prev_day_lows[-24:]) if prev_day_lows else min(c["low"] for c in h1_closed[-24:]),
    }


def evaluate_smc_v6(
    symbol: str,
    m5: list[dict[str, float]],
    h1: list[dict[str, float]],
    live_price: float,
    upcoming_news: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Exact port of SMC_ICT_v8 (H1 EMA50 + Asian/PDH/PDL Sweep + MSS + FVG + 1:3R)."""
    dec = 5 if live_price < 10 else 2
    pip = _pip_size(symbol, live_price)
    session_kh, kh_hour = get_cambodia_session()
    sess = _in_cambodia_sessions(kh_hour)

    m5_c = m5[:-1] if len(m5) >= 40 else m5
    h1_c = h1[:-1] if len(h1) >= 55 else h1

    h1_closes = [c["close"] for c in h1_c]
    h1_ema50 = _ema(h1_closes, 50)[-1]
    h1_bias = "BUY" if h1_closes[-1] > h1_ema50 else "SELL"

    atr5 = _atr(m5_c, 14)
    levels = _compute_liquidity_levels(m5_c, h1_c)
    news_hit, news_label = _is_news_blackout(upcoming_news, 30)

    # Check last 15 closed M5 bars (InpSweepExpiryBars = 15) for sweep of Asian/PDH/PDL or local swing
    recent_15 = m5_c[-15:]
    prior_25 = m5_c[-40:-15] if len(m5_c) >= 40 else m5_c[:-5]
    local_high = max(c["high"] for c in prior_25) if prior_25 else levels["asian_high"]
    local_low = min(c["low"] for c in prior_25) if prior_25 else levels["asian_low"]

    bull_sweep = False
    bear_sweep = False
    sweep_extreme = live_price

    for bar in recent_15:
        for lvl in (levels["asian_low"], levels["pdl"], local_low):
            if bar["low"] < lvl and bar["close"] > lvl:
                bull_sweep = True
                sweep_extreme = min(sweep_extreme, bar["low"])
        for lvl in (levels["asian_high"], levels["pdh"], local_high):
            if bar["high"] > lvl and bar["close"] < lvl:
                bear_sweep = True
                sweep_extreme = max(sweep_extreme, bar["high"])

    # Check MSS + Displacement FVG (>= 5 pips & body >= 1.0x ATR) in last 10 closed bars
    min_fvg = 5.0 * pip
    bull_fvg_edge = None
    bear_fvg_edge = None
    disp_ok = False
    for idx in range(max(2, len(m5_c) - 10), len(m5_c)):
        c1, c2, c3 = m5_c[idx - 2], m5_c[idx - 1], m5_c[idx]
        body2 = abs(c2["close"] - c2["open"])
        if c3["low"] - c1["high"] >= min_fvg and c2["close"] > c2["open"]:
            bull_fvg_edge = c3["low"]
            if body2 >= atr5 * 1.0:
                disp_ok = True
        if c1["low"] - c3["high"] >= min_fvg and c2["close"] < c2["open"]:
            bear_fvg_edge = c3["high"]
            if body2 >= atr5 * 1.0:
                disp_ok = True

    # Recent MSS break confirmation
    mss_window = m5_c[-10:-1]
    last_bar = m5_c[-1]
    bull_mss = bool(mss_window) and last_bar["close"] > max(c["high"] for c in mss_window[-5:-1] or mss_window)
    bear_mss = bool(mss_window) and last_bar["close"] < min(c["low"] for c in mss_window[-5:-1] or mss_window)

    sweep_ok = (h1_bias == "BUY" and bull_sweep) or (h1_bias == "SELL" and bear_sweep)
    fvg_ok = (h1_bias == "BUY" and bull_fvg_edge is not None) or (h1_bias == "SELL" and bear_fvg_edge is not None)
    mss_ok = (h1_bias == "BUY" and bull_mss) or (h1_bias == "SELL" and bear_mss)

    checks = [
        {"label": f"H1 EMA(50) Bias: {h1_bias}", "ok": True},
        {"label": f"Killzone Active ({_kz_text()} GMT+7)", "ok": sess["in_killzone"] and not sess["rollover"]},
        {"label": f"News Guard (±30m): {'BLOCKED ' + news_label if news_hit else 'CLEAR'}", "ok": not news_hit},
        {"label": f"Liquidity Sweep ({'Found' if sweep_ok else 'Hunting Asian/PDH/PDL'})", "ok": sweep_ok},
        {"label": f"FVG ≥ 5p + Displacement ({'Confirmed' if fvg_ok else 'Waiting'})", "ok": fvg_ok},
        {"label": f"MSS Structure Shift ({'Confirmed' if mss_ok else 'Waiting'})", "ok": mss_ok},
    ]

    passed = sum(1 for ch in checks if ch["ok"])
    score = int(round((passed / len(checks)) * 100))

    signal = "WAIT"
    state = "HUNTING SWEEP"
    if news_hit:
        state = "NEWS BLACKOUT"
    elif sess["rollover"]:
        state = "ROLLOVER PAUSE"
    elif not sess["in_killzone"]:
        state = "OUTSIDE KILLZONE"
    elif sweep_ok and fvg_ok and (mss_ok or disp_ok):
        signal = h1_bias
        state = "SIGNAL READY"
    elif sweep_ok:
        state = "SWEEP FOUND → WAIT FVG/MSS"

    # Compute exact SMC SL (beyond sweep + 10 pips buffer, clamped 15..350 pips) & 1:1.5 / 1:3.0 TP
    entry = live_price
    sl_buf = 10.0 * pip
    min_sl = 15.0 * pip
    max_sl = 350.0 * pip
    if h1_bias == "BUY":
        raw_sl = min(sweep_extreme, *(c["low"] for c in m5_c[-10:])) - sl_buf
        dist = max(min_sl, min(max_sl, abs(entry - raw_sl)))
        sl = entry - dist
        tp1 = entry + dist * 1.5
        tp2 = entry + dist * 3.0
    else:
        raw_sl = max(sweep_extreme, *(c["high"] for c in m5_c[-10:])) + sl_buf
        dist = max(min_sl, min(max_sl, abs(raw_sl - entry)))
        sl = entry + dist
        tp1 = entry - dist * 1.5
        tp2 = entry - dist * 3.0

    return {
        "bot": "SMC_ICT_v8",
        "timeframe": "5m",
        "magic": 20260601,
        "signal": signal,
        "bias": h1_bias,
        "state": state,
        "score": score,
        "entry_price": round(entry, dec),
        "stop_loss": round(sl, dec),
        "tp1": round(tp1, dec),
        "tp2": round(tp2, dec),
        "rr_tp1": 1.5,
        "rr_tp2": 3.0,
        "levels": {k: round(v, dec) for k, v in levels.items()},
        "checks": checks,
        "session_kh": session_kh,
    }


def evaluate_scalper_v6(
    symbol: str,
    m5: list[dict[str, float]],
    m15: list[dict[str, float]],
    h1: list[dict[str, float]],
    live_price: float,
    upcoming_news: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Exact port of Active_Scalper_v8 (Triple-TF H1+M15+M5 Pullback + ADX>=24 + 1:3.5R)."""
    dec = 5 if live_price < 10 else 2
    pip = _pip_size(symbol, live_price)
    session_kh, kh_hour = get_cambodia_session()
    sess = _in_cambodia_sessions(kh_hour)

    m5_c = m5[:-1] if len(m5) >= 60 else m5
    m15_c = m15[:-1] if len(m15) >= 60 else m15
    h1_c = h1[:-1] if len(h1) >= 55 else h1

    # 1. H1 EMA50 + Slope
    h1_closes = [c["close"] for c in h1_c]
    h1_ema50_arr = _ema(h1_closes, 50)
    h1_slope = h1_ema50_arr[-1] - h1_ema50_arr[-4] if len(h1_ema50_arr) >= 4 else 0.0
    h1_dir = (
        "BUY"
        if (h1_closes[-1] > h1_ema50_arr[-1] and h1_slope > 0)
        else ("SELL" if (h1_closes[-1] < h1_ema50_arr[-1] and h1_slope < 0) else "NEUTRAL")
    )

    # 2. M15 EMA20/50 + Gap >= 0.50 * M5 ATR + M15 ADX >= 24 (27 in Asia)
    m15_closes = [c["close"] for c in m15_c]
    m15_e20 = _ema(m15_closes, 20)[-1]
    m15_e50 = _ema(m15_closes, 50)[-1]
    m15_adx = _adx(m15_c, 14)
    min_adx = 27.0 if sess["asian"] else 24.0

    # 3. M5 ATR Floor (18 pips = $1.80 on Gold) + Spike Guard (<= 2.1x AvgATR50)
    m5_atr, m5_avg_atr = _avg_atr(m5_c, 14, 50)
    atr_ratio = round(m5_atr / m5_avg_atr, 2)
    m5_atr_pips = round(m5_atr / pip, 1)
    min_atr_pips = 18.0 if symbol.upper().startswith("XAU") else 2.0

    m15_gap = abs(m15_e20 - m15_e50)
    m15_sync = (h1_dir == "BUY" and m15_e20 > m15_e50 and m15_gap >= 0.50 * m5_atr) or (
        h1_dir == "SELL" and m15_e20 < m15_e50 and m15_gap >= 0.50 * m5_atr
    )

    # 4. M5 Pullback + Rejection Close + Momentum Break + RSI
    m5_closes = [c["close"] for c in m5_c]
    m5_e20 = _ema(m5_closes, 20)[-1]
    m5_e50 = _ema(m5_closes, 50)[-1]
    m5_rsi = _rsi(m5_closes, 14)

    bar = m5_c[-1]
    prev_bar = m5_c[-2]
    bar_range = max(bar["high"] - bar["low"], 1e-9)
    body = abs(bar["close"] - bar["open"])
    ema_sep_ok = abs(m5_e20 - m5_e50) >= 0.35 * m5_atr

    if h1_dir == "BUY":
        touched_zone = bar["low"] <= m5_e20 + 0.30 * m5_atr and bar["close"] > m5_e20
        close_qual = (bar["close"] - bar["low"]) / bar_range >= 0.70
        mom_break = bar["close"] > prev_bar["high"]
        anti_chase = (bar["close"] - m5_e20) <= 1.4 * m5_atr
        rsi_ok = 44.0 <= m5_rsi <= 68.0
    elif h1_dir == "SELL":
        touched_zone = bar["high"] >= m5_e20 - 0.30 * m5_atr and bar["close"] < m5_e20
        close_qual = (bar["high"] - bar["close"]) / bar_range >= 0.70
        mom_break = bar["close"] < prev_bar["low"]
        anti_chase = (m5_e20 - bar["close"]) <= 1.4 * m5_atr
        rsi_ok = 32.0 <= m5_rsi <= 56.0
    else:
        touched_zone = close_qual = mom_break = anti_chase = rsi_ok = False

    candle_ok = (body >= 0.40 * m5_atr) and (bar_range <= 2.3 * m5_atr) and close_qual and mom_break and anti_chase
    news_hit, news_label = _is_news_blackout(upcoming_news, 30)

    checks = [
        {"label": f"H1 EMA(50)+Slope: {h1_dir}", "ok": h1_dir != "NEUTRAL"},
        {"label": "M15 Sync & Gap ≥ 0.5×ATR", "ok": m15_sync},
        {"label": f"M15 ADX {m15_adx} ≥ {min_adx}", "ok": m15_adx >= min_adx},
        {
            "label": f"M5 ATR {m5_atr_pips}p ≥ {min_atr_pips}p (Ratio {atr_ratio}≤2.1)",
            "ok": m5_atr_pips >= min_atr_pips and atr_ratio <= 2.1,
        },
        {"label": f"M5 RSI {m5_rsi} in zone & EMA Sep", "ok": rsi_ok and ema_sep_ok},
        {"label": "M5 EMA20 Pullback + Mom Break", "ok": touched_zone and candle_ok},
        {
            "label": (
                "Session & News (±30m): "
                + ("BLOCKED" if news_hit else ("OK" if sess["in_killzone"] else "Outside Ldn/NY"))
            ),
            "ok": sess["in_killzone"] and not sess["rollover"] and not news_hit,
        },
    ]

    passed = sum(1 for ch in checks if ch["ok"])
    score = int(round((passed / len(checks)) * 100))

    signal = "WAIT"
    state = "WATCHING PULLBACK"
    if news_hit:
        state = "NEWS BLACKOUT"
    elif sess["rollover"] or not sess["in_killzone"]:
        state = "OUTSIDE LDN/NY SESSION"
    elif m15_adx < min_adx:
        state = f"CHOP FILTER (ADX {m15_adx})"
    elif all(ch["ok"] for ch in checks):
        signal = h1_dir
        state = "SIGNAL READY"
    elif h1_dir != "NEUTRAL" and m15_sync and m15_adx >= min_adx and rsi_ok:
        state = "TREND ALIGNED → WAIT M5 PULLBACK"

    entry = live_price
    dist = max(m5_atr * 1.8, 22.0 * pip)
    if h1_dir == "BUY":
        sl = min(entry - dist, min(c["low"] for c in m5_c[-6:]) - m5_atr * 0.25)
        risk = max(entry - sl, 18.0 * pip)
        tp1 = entry + risk * 1.35
        tp2 = entry + risk * 3.5
    else:
        sl = max(entry + dist, max(c["high"] for c in m5_c[-6:]) + m5_atr * 0.25)
        risk = max(sl - entry, 18.0 * pip)
        tp1 = entry - risk * 1.35
        tp2 = entry - risk * 3.5

    return {
        "bot": "Active_Scalper_v8",
        "timeframe": "5m",
        "magic": 20260603,
        "signal": signal,
        "bias": h1_dir,
        "state": state,
        "score": score,
        "entry_price": round(entry, dec),
        "stop_loss": round(sl, dec),
        "tp1": round(tp1, dec),
        "tp2": round(tp2, dec),
        "rr_tp1": 1.35,
        "rr_tp2": 3.5,
        "checks": checks,
        "session_kh": session_kh,
    }


def evaluate_m1_v3(
    symbol: str,
    m5: list[dict[str, float]],
    m15: list[dict[str, float]],
    h1: list[dict[str, float]],
    live_price: float,
    upcoming_news: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Port of Gold_M1_Fast_Scalper_EA_v3 (H1+M15 Alignment + M5 ADX>=25 + Fast Momentum + 1:3.2R)."""
    dec = 5 if live_price < 10 else 2
    pip = _pip_size(symbol, live_price)
    session_kh, kh_hour = get_cambodia_session()
    sess = _in_cambodia_sessions(kh_hour)

    m5_c = m5[:-1] if len(m5) >= 60 else m5
    m15_c = m15[:-1] if len(m15) >= 60 else m15
    h1_c = h1[:-1] if len(h1) >= 55 else h1

    h1_closes = [c["close"] for c in h1_c]
    h1_e50 = _ema(h1_closes, 50)
    h1_slope = h1_e50[-1] - h1_e50[-4] if len(h1_e50) >= 4 else 0.0
    h1_dir = (
        "BUY"
        if (h1_closes[-1] > h1_e50[-1] and h1_slope > 0)
        else ("SELL" if (h1_closes[-1] < h1_e50[-1] and h1_slope < 0) else "NEUTRAL")
    )

    m15_closes = [c["close"] for c in m15_c]
    m15_e20 = _ema(m15_closes, 20)[-1]
    m15_e50 = _ema(m15_closes, 50)[-1]
    m15_aligned = (h1_dir == "BUY" and m15_e20 > m15_e50) or (h1_dir == "SELL" and m15_e20 < m15_e50)

    m5_adx = _adx(m5_c, 14)
    min_adx = 28.0 if sess["asian"] else 25.0
    m5_atr = _atr(m5_c, 14)
    m5_closes = [c["close"] for c in m5_c]
    m5_e20 = _ema(m5_closes, 20)[-1]
    m5_rsi = _rsi(m5_closes, 14)

    bar = m5_c[-1]
    prev_bar = m5_c[-2]
    bar_range = max(bar["high"] - bar["low"], 1e-9)
    if h1_dir == "BUY":
        rsi_ok = 45.0 <= m5_rsi <= 68.0
        mom_ok = (
            bar["close"] > prev_bar["high"]
            and (bar["close"] - bar["low"]) / bar_range >= 0.65
            and bar["close"] > m5_e20
        )
    elif h1_dir == "SELL":
        rsi_ok = 32.0 <= m5_rsi <= 55.0
        mom_ok = (
            bar["close"] < prev_bar["low"]
            and (bar["high"] - bar["close"]) / bar_range >= 0.65
            and bar["close"] < m5_e20
        )
    else:
        rsi_ok = mom_ok = False

    news_hit, news_label = _is_news_blackout(upcoming_news, 25)
    session_ok = (not sess["rollover"]) and (not news_hit)

    checks = [
        {"label": f"H1 EMA(50)+Slope: {h1_dir}", "ok": h1_dir != "NEUTRAL"},
        {"label": "M15 EMA(20/50) Sync", "ok": m15_aligned},
        {"label": f"M5 ADX {m5_adx} ≥ {min_adx}", "ok": m5_adx >= min_adx},
        {"label": f"RSI {m5_rsi} in Momentum Band", "ok": rsi_ok},
        {"label": "Momentum Break + Close Quality", "ok": mom_ok},
        {
            "label": f"22h Session & News (±25m): {'BLOCKED' if news_hit else ('OK' if session_ok else 'Rollover')}",
            "ok": session_ok,
        },
    ]

    passed = sum(1 for ch in checks if ch["ok"])
    score = int(round((passed / len(checks)) * 100))

    signal = "WAIT"
    state = "WATCHING MOMENTUM"
    if news_hit:
        state = "NEWS BLACKOUT"
    elif sess["rollover"]:
        state = "ROLLOVER PAUSE"
    elif m5_adx < min_adx:
        state = f"LOW ADX ({m5_adx} < {min_adx})"
    elif all(ch["ok"] for ch in checks):
        signal = h1_dir
        state = "SIGNAL READY"
    elif h1_dir != "NEUTRAL" and m15_aligned and m5_adx >= min_adx:
        state = "ALIGNED → WAIT BREAK"

    entry = live_price
    dist = max(22.0 * pip, m5_atr * 1.4)
    if h1_dir == "BUY":
        sl = entry - dist
        tp1 = entry + dist * 1.4
        tp2 = entry + dist * 3.2
    else:
        sl = entry + dist
        tp1 = entry - dist * 1.4
        tp2 = entry - dist * 3.2

    return {
        "bot": "M1_Fast_v3",
        "timeframe": "1m/5m",
        "magic": 20260606,
        "signal": signal,
        "bias": h1_dir,
        "state": state,
        "score": score,
        "entry_price": round(entry, dec),
        "stop_loss": round(sl, dec),
        "tp1": round(tp1, dec),
        "tp2": round(tp2, dec),
        "rr_tp1": 1.4,
        "rr_tp2": 3.2,
        "checks": checks,
        "session_kh": session_kh,
    }


def evaluate_all_three_eas(
    symbol: str,
    m5: list[dict[str, float]],
    m15: list[dict[str, float]],
    h1: list[dict[str, float]],
    live_price: float,
    data_source: str,
    upcoming_news: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    smc = evaluate_smc_v6(symbol, m5, h1, live_price, upcoming_news)
    scalper = evaluate_scalper_v6(symbol, m5, m15, h1, live_price, upcoming_news)

    bots = [smc, scalper]
    buy_bots = [b for b in bots if b["signal"] == "BUY"]
    sell_bots = [b for b in bots if b["signal"] == "SELL"]

    # Active VPS v8 lineup (2 bots): SMC_ICT_v8 -> Active_Scalper_v8
    winner = None
    if buy_bots:
        winner = buy_bots[0]
        consensus = f"{len(buy_bots)}/2 Bots BUY"
    elif sell_bots:
        winner = sell_bots[0]
        consensus = f"{len(sell_bots)}/2 Bots SELL"
    else:
        consensus = "0/2 Active (Strict WAIT)"

    return {
        "symbol": symbol,
        "live_price": live_price,
        "data_source": data_source,
        "consensus": consensus,
        "winner": winner,
        "bots": bots,
    }

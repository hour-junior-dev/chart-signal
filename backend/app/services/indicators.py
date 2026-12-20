from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from app.services.sessions import session_label

KH_TZ = timezone(timedelta(hours=7))


def _ema(values: list[float], period: int) -> list[float]:
    if not values:
        return []
    k = 2.0 / (period + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def _rsi(closes: list[float], period: int = 14) -> float:
    if len(closes) < period + 2:
        return 50.0
    gains: list[float] = []
    losses: list[float] = []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 2)


def _macd(closes: list[float]) -> dict[str, float]:
    if len(closes) < 35:
        return {"macd": 0.0, "signal": 0.0, "histogram": 0.0}
    ema12 = _ema(closes, 12)
    ema26 = _ema(closes, 26)
    macd_line = [a - b for a, b in zip(ema12, ema26, strict=False)]
    signal_line = _ema(macd_line, 9)
    hist = macd_line[-1] - signal_line[-1]
    return {
        "macd": round(macd_line[-1], 4),
        "signal": round(signal_line[-1], 4),
        "histogram": round(hist, 4),
    }


def _atr(candles: list[dict[str, float]], period: int = 14) -> float:
    if len(candles) < period + 2:
        return max(0.01, abs(candles[-1]["high"] - candles[-1]["low"])) if candles else 1.0
    trs: list[float] = []
    for i in range(1, len(candles)):
        high_ = candles[i]["high"]
        low_ = candles[i]["low"]
        prev_close = candles[i - 1]["close"]
        trs.append(max(high_ - low_, abs(high_ - prev_close), abs(low_ - prev_close)))
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr


def _adx(candles: list[dict[str, float]], period: int = 14) -> float:
    if len(candles) < period * 2 + 2:
        return 20.0
    plus_dm: list[float] = []
    minus_dm: list[float] = []
    trs: list[float] = []
    for i in range(1, len(candles)):
        up = candles[i]["high"] - candles[i - 1]["high"]
        dn = candles[i - 1]["low"] - candles[i]["low"]
        plus_dm.append(up if (up > dn and up > 0) else 0.0)
        minus_dm.append(dn if (dn > up and dn > 0) else 0.0)
        high_, low_, prev_close = candles[i]["high"], candles[i]["low"], candles[i - 1]["close"]
        trs.append(max(high_ - low_, abs(high_ - prev_close), abs(low_ - prev_close)))

    sm_tr = sum(trs[:period])
    sm_p = sum(plus_dm[:period])
    sm_m = sum(minus_dm[:period])
    dx_list: list[float] = []

    for i in range(period, len(trs)):
        sm_tr = sm_tr - (sm_tr / period) + trs[i]
        sm_p = sm_p - (sm_p / period) + plus_dm[i]
        sm_m = sm_m - (sm_m / period) + minus_dm[i]
        if sm_tr == 0:
            continue
        pdi = 100.0 * (sm_p / sm_tr)
        mdi = 100.0 * (sm_m / sm_tr)
        denom = pdi + mdi
        dx_list.append(100.0 * abs(pdi - mdi) / denom if denom > 0 else 0.0)

    if not dx_list:
        return 20.0
    adx = sum(dx_list[:period]) / min(period, len(dx_list))
    for dx in dx_list[period:]:
        adx = (adx * (period - 1) + dx) / period
    return round(adx, 2)


def get_cambodia_session() -> tuple[str, int]:
    now_kh = datetime.now(KH_TZ)
    h = now_kh.hour
    return f"{session_label(h)} ({now_kh.strftime('%H:%M')} GMT+7)", h


def _detect_fvg_and_sweep(candles: list[dict[str, float]]) -> dict[str, Any]:
    if len(candles) < 30:
        return {"fvg": "NONE", "sweep": "NONE", "swing_high": 0.0, "swing_low": 0.0}

    recent_25 = candles[-26:-1]
    swing_high = max(c["high"] for c in recent_25)
    swing_low = min(c["low"] for c in recent_25)

    # Check last 3 closed candles for SMC liquidity sweep
    sweep = "NONE"
    prev_20 = candles[-25:-4]
    prev_high = max(c["high"] for c in prev_20)
    prev_low = min(c["low"] for c in prev_20)
    for c in candles[-4:-1]:
        if c["low"] < prev_low and c["close"] > prev_low:
            sweep = "BULLISH_SWEEP"
        elif c["high"] > prev_high and c["close"] < prev_high:
            sweep = "BEARISH_SWEEP"

    # Check Fair Value Gap on last 5 candles
    fvg = "NONE"
    for idx in range(len(candles) - 5, len(candles) - 2):
        if idx < 1:
            continue
        c1, c3 = candles[idx - 1], candles[idx + 1]
        if c3["low"] > c1["high"]:
            fvg = "BULLISH_FVG"
        elif c3["high"] < c1["low"]:
            fvg = "BEARISH_FVG"

    return {
        "fvg": fvg,
        "sweep": sweep,
        "swing_high": swing_high,
        "swing_low": swing_low,
    }


def compute_indicators(
    candles: list[dict[str, float]],
    htf_candles: list[dict[str, float]] | None = None,
) -> dict[str, Any]:
    # Live tick comes from the current forming candle; all indicators & SMC
    # structure use strictly CLOSED candles (candles[:-1]) to prevent repainting.
    live_price = candles[-1]["close"]
    closed_candles = candles[:-1] if len(candles) >= 40 else candles
    closes = [c["close"] for c in closed_candles]
    last_closed_price = closes[-1]

    ema20_arr = _ema(closes, 20)
    ema50_arr = _ema(closes, 50)
    ema200_arr = _ema(closes, 200) if len(closes) >= 120 else _ema(closes, min(len(closes), 100))

    ema20 = ema20_arr[-1]
    ema50 = ema50_arr[-1]
    ema200 = ema200_arr[-1]
    ema50_slope = ema50_arr[-1] - ema50_arr[-6] if len(ema50_arr) >= 6 else 0.0

    rsi14 = _rsi(closes, 14)
    macd = _macd(closes)
    atr14 = _atr(closed_candles, 14)
    adx14 = _adx(closed_candles, 14)
    smc = _detect_fvg_and_sweep(closed_candles)

    # Higher timeframe trend alignment strictly on closed HTF bars
    htf_bias = "NEUTRAL"
    if htf_candles and len(htf_candles) >= 56:
        htf_closed = htf_candles[:-1]
        htf_closes = [c["close"] for c in htf_closed]
        htf_ema50 = _ema(htf_closes, 50)
        htf_slope = htf_ema50[-1] - htf_ema50[-4]
        if htf_closes[-1] > htf_ema50[-1] and htf_slope > 0:
            htf_bias = "BULLISH"
        elif htf_closes[-1] < htf_ema50[-1] and htf_slope < 0:
            htf_bias = "BEARISH"

    price = live_price
    chase_atr = round(abs(live_price - last_closed_price) / atr14, 2) if atr14 > 0 else 0.0

    # Market regime classification
    if adx14 >= 25:
        if ema20 > ema50 and price > ema50:
            regime = "Trending Up"
        elif ema20 < ema50 and price < ema50:
            regime = "Trending Down"
        else:
            regime = "Volatile Reversal"
    elif adx14 < 18:
        regime = "Ranging / Choppy"
    else:
        regime = "Transitional"

    # Agreement score across 4 technical pillars (EMA stack, RSI momentum, MACD, HTF alignment)
    bull_votes = 0
    bear_votes = 0
    if price > ema20 > ema50:
        bull_votes += 1
    elif price < ema20 < ema50:
        bear_votes += 1

    if 52 <= rsi14 <= 72:
        bull_votes += 1
    elif 28 <= rsi14 <= 48:
        bear_votes += 1

    if macd["histogram"] > 0:
        bull_votes += 1
    elif macd["histogram"] < 0:
        bear_votes += 1

    if htf_bias == "BULLISH" or (htf_bias == "NEUTRAL" and price > ema200):
        bull_votes += 1
    elif htf_bias == "BEARISH" or (htf_bias == "NEUTRAL" and price < ema200):
        bear_votes += 1

    if bull_votes >= 3:
        bias = "BULLISH"
        agreement = f"{bull_votes} of 4 factors agree"
    elif bear_votes >= 3:
        bias = "BEARISH"
        agreement = f"{bear_votes} of 4 factors agree"
    else:
        bias = "NEUTRAL"
        agreement = "Factors mixed"

    # Round precision based on asset magnitude
    dec = 5 if price < 10 else (2 if price < 50000 else 1)
    session_kh, kh_hour = get_cambodia_session()

    return {
        "price": round(price, dec),
        "last_closed_price": round(last_closed_price, dec),
        "chase_atr": chase_atr,
        "decimals": dec,
        "ema20": round(ema20, dec),
        "ema50": round(ema50, dec),
        "ema200": round(ema200, dec),
        "ema50_slope": round(ema50_slope, dec),
        "rsi14": rsi14,
        "macd": macd,
        "adx14": adx14,
        "atr14": round(atr14, dec),
        "htf_bias": htf_bias,
        "bias": bias,
        "agreement": agreement,
        "bull_votes": bull_votes,
        "bear_votes": bear_votes,
        "regime": regime,
        "swing_high": round(smc["swing_high"], dec),
        "swing_low": round(smc["swing_low"], dec),
        "sweep": smc["sweep"],
        "fvg": smc["fvg"],
        "session_kh": session_kh,
        "kh_hour": kh_hour,
    }

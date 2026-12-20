from __future__ import annotations

import json
from typing import Any

import httpx

from app.config import settings
from app.services.sessions import sessions_at_hour


def _rule_based_plan(
    symbol: str,
    timeframe: str,
    ind: dict[str, Any],
    upcoming_news: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Deterministic SMC + Triple-TF Rule Engine (works 100% even without Gemini API key)."""
    price = ind["price"]
    atr = max(ind["atr14"], price * 0.0008)
    dec = ind["decimals"]
    adx = ind["adx14"]
    rsi = ind["rsi14"]
    bias = ind["bias"]
    htf = ind["htf_bias"]

    reasons: list[str] = []
    warnings: list[str] = []

    # Decide direction
    direction = "WAIT"
    if bias == "BULLISH" and (htf in ("BULLISH", "NEUTRAL")):
        direction = "BUY"
    elif bias == "BEARISH" and (htf in ("BEARISH", "NEUTRAL")):
        direction = "SELL"
    elif ind["sweep"] == "BULLISH_SWEEP" and rsi < 62:
        direction = "BUY"
    elif ind["sweep"] == "BEARISH_SWEEP" and rsi > 38:
        direction = "SELL"

    # Compute confidence score (0-100)
    score = 50
    if direction == "BUY":
        score += ind["bull_votes"] * 8
        if htf == "BULLISH":
            score += 8
            reasons.append("Higher timeframe (HTF) EMA50 trend & slope aligned bullish.")
        if ind["sweep"] == "BULLISH_SWEEP":
            score += 10
            reasons.append("SMC bullish liquidity sweep detected below recent lows.")
        if ind["fvg"] == "BULLISH_FVG":
            score += 6
            reasons.append("Bullish Fair Value Gap (FVG) confirms institutional impulse.")
        if rsi > 70:
            score -= 14
            warnings.append(f"Overbought RSI ({rsi}) — risk of short-term pullback.")
        if ind["price"] > ind["ema20"] > ind["ema50"]:
            reasons.append("Clean bullish EMA(20/50) stack with upward momentum.")
    elif direction == "SELL":
        score += ind["bear_votes"] * 8
        if htf == "BEARISH":
            score += 8
            reasons.append("Higher timeframe (HTF) EMA50 trend & slope aligned bearish.")
        if ind["sweep"] == "BEARISH_SWEEP":
            score += 10
            reasons.append("SMC bearish liquidity sweep detected above recent highs.")
        if ind["fvg"] == "BEARISH_FVG":
            score += 6
            reasons.append("Bearish Fair Value Gap (FVG) confirms institutional sell impulse.")
        if rsi < 30:
            score -= 14
            warnings.append(f"Oversold RSI ({rsi}) — risk of bounce before continuation.")
        if ind["price"] < ind["ema20"] < ind["ema50"]:
            reasons.append("Clean bearish EMA(20/50) stack with downward momentum.")
    else:
        score = 42
        reasons.append("Indicators are mixed — waiting for cleaner EMA/HTF alignment.")

    if adx >= 25:
        score += 6
        reasons.append(f"Strong trend strength confirmed (ADX {adx}).")
    elif adx < 18:
        score -= 15
        warnings.append(f"Low ADX ({adx}) — market is choppy/ranging; consider smaller risk or waiting.")

    if sessions_at_hour(ind["kh_hour"])["rollover"]:
        score -= 12
        warnings.append("Daily rollover window (spreads may widen) — skip new entries.")

    # Anti-chase guard: avoid chasing if live candle already expanded > 0.9x ATR beyond closed bar
    chase_atr = float(ind.get("chase_atr", 0.0))
    if chase_atr > 0.9:
        score -= 12
        warnings.append(f"Extended live candle ({chase_atr}x ATR from last close) — wait for minor pullback.")

    # High-impact macro news blackout guard (±30m, matching MT5 SMC v8 / Scalper v8 bots)
    news_blackout = False
    for ev in upcoming_news or []:
        if ev.get("impact") == "High" and ev.get("currency") in ("USD", "EUR"):
            mins = ev.get("minutes_until")
            if mins is not None and -30 <= mins <= 30:
                news_blackout = True
                warnings.append(
                    f"High-Impact News Blackout: {ev.get('currency')} {ev.get('title')} ({mins:+d}m) — avoid new entry."
                )
                break

    confidence = max(20, min(95, int(score)))

    # If choppy, news blackout, or weak conviction, downgrade to WAIT
    if direction != "WAIT" and news_blackout:
        direction = "WAIT"
        confidence = min(confidence, 45)
    elif direction != "WAIT" and confidence < 58:
        warnings.append("Conviction below 58% threshold — downgraded to WAIT plan.")
        direction = "WAIT"

    # Compute structure + ATR-anchored SL/TP (1:1.5 TP1 partial, 1:3.0 TP2 runner)
    sl_dist = max(atr * 1.6, price * 0.0012)
    if direction == "BUY":
        struct_sl = ind["swing_low"] - atr * 0.25
        sl = (
            min(price - sl_dist, struct_sl)
            if (price - struct_sl) <= atr * 3.5 and struct_sl < price
            else (price - sl_dist)
        )
        risk = max(price - sl, price * 0.0005)
        tp1 = price + risk * 1.5
        tp2 = price + risk * 3.0
    elif direction == "SELL":
        struct_sl = ind["swing_high"] + atr * 0.25
        sl = (
            max(price + sl_dist, struct_sl)
            if (struct_sl - price) <= atr * 3.5 and struct_sl > price
            else (price + sl_dist)
        )
        risk = max(sl - price, price * 0.0005)
        tp1 = price - risk * 1.5
        tp2 = price - risk * 3.0
    else:
        sl = price - sl_dist
        tp1 = price + sl_dist * 1.5
        tp2 = price + sl_dist * 3.0

    risk_dist = abs(price - sl) or 1.0
    rr1 = round(abs(tp1 - price) / risk_dist, 2)
    rr2 = round(abs(tp2 - price) / risk_dist, 2)

    if direction == "BUY":
        summary_en = (
            f"Bullish {timeframe} continuation setup on {symbol} aligned with "
            f"{ind['regime']} structure (Confidence {confidence}%)."
        )
        summary_kh = f"ឱកាសទិញ (BUY) លើ {symbol} ({timeframe}) ស្របតាមនិន្នាការ {ind['regime']} — កម្រិតទំនុកចិត្ត {confidence}%។"
    elif direction == "SELL":
        summary_en = (
            f"Bearish {timeframe} continuation setup on {symbol} aligned with "
            f"{ind['regime']} structure (Confidence {confidence}%)."
        )
        summary_kh = (
            f"ឱកាសលក់ (SELL) លើ {symbol} ({timeframe}) ស្របតាមនិន្នាការ {ind['regime']} — កម្រិតទំនុកចិត្ត {confidence}%។"
        )
    else:
        summary_en = (
            f"No clean edge on {symbol} ({timeframe}) right now — mixed structure ({ind['regime']}). Stay patient."
        )
        summary_kh = (
            f"មិនទាន់មាន Setup ច្បាស់លើ {symbol} ({timeframe}) ទេ ({ind['regime']}) — គួររង់ចាំឱ្យទីផ្សារបង្ហាញទិសដៅច្បាស់សិន។"
        )

    return {
        "direction": direction,
        "entry_price": round(price, dec),
        "stop_loss": round(sl, dec),
        "tp1": round(tp1, dec),
        "tp2": round(tp2, dec),
        "rr_tp1": rr1,
        "rr_tp2": rr2,
        "confidence": confidence,
        "engine_mode": "Rule Engine (SMC + Triple-TF)",
        "summary_en": summary_en,
        "summary_kh": summary_kh,
        "reasons": reasons[:4] or ["Technical structure evaluated using EMA, ADX, RSI, and ATR."],
        "warnings": warnings[:3],
    }


async def _call_gemini_json(prompt: str) -> dict[str, Any] | None:
    if not settings.gemini_api_key:
        return None
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.gemini_model}:generateContent"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.25,
            "responseMimeType": "application/json",
        },
    }
    try:
        async with httpx.AsyncClient(timeout=18.0) as client:
            resp = await client.post(
                url,
                headers={"x-goog-api-key": settings.gemini_api_key},
                json=payload,
            )
            if resp.status_code != 200:
                return None
            data = resp.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            parsed: dict[str, Any] = json.loads(text)
            return parsed
    except Exception:
        return None


async def analyze_market_setup(
    symbol: str,
    timeframe: str,
    ind: dict[str, Any],
    upcoming_news: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Combine Rule Engine baseline with Gemini LLM structured review when API key is present."""
    base = _rule_based_plan(symbol, timeframe, ind, upcoming_news)
    if not settings.gemini_api_key:
        return base

    news_brief = [
        {"title": n["title"], "impact": n["impact"], "time_kh": n.get("time_kh", "")} for n in (upcoming_news or [])[:4]
    ]

    prompt = f"""You are a disciplined institutional Gold/Crypto risk-first trading analyst.
Analyze this live market snapshot for {symbol} on {timeframe} and return ONLY valid JSON.

Live Indicators:
{json.dumps(ind, indent=2)}

Baseline Rule-Engine Plan:
{json.dumps(base, indent=2)}

Upcoming High-Impact News:
{json.dumps(news_brief, indent=2)}

Rules:
1. Keep Entry close to current price ({ind["price"]}). Never invent absurd prices.
2. If ADX < 18 or indicators strongly conflict, set direction to "WAIT".
3. Minimum R:R for TP1 should be >= 1.3 and TP2 >= 2.2 when direction is BUY or SELL.
4. Provide concise, practical English AND natural Khmer summaries.

Return exact JSON schema:
{{
  "direction": "BUY" | "SELL" | "WAIT",
  "stop_loss": number,
  "tp1": number,
  "tp2": number,
  "confidence": integer (20-95),
  "summary_en": "1-2 short sentences",
  "summary_kh": "1-2 short natural Khmer sentences",
  "reasons": ["bullet 1", "bullet 2", "bullet 3"],
  "warnings": ["risk note 1", "risk note 2"]
}}"""

    ai = await _call_gemini_json(prompt)
    if not ai:
        return base

    try:
        dec = ind["decimals"]
        direction = str(ai.get("direction", base["direction"])).upper()
        if direction not in ("BUY", "SELL", "WAIT"):
            direction = base["direction"]

        entry = base["entry_price"]
        sl = round(float(ai.get("stop_loss", base["stop_loss"])), dec)
        tp1 = round(float(ai.get("tp1", base["tp1"])), dec)
        tp2 = round(float(ai.get("tp2", base["tp2"])), dec)

        # Sanity-check geometry so LLM can never invert SL/TP
        if direction == "BUY" and not (sl < entry < tp1 < tp2) or direction == "SELL" and not (tp2 < tp1 < entry < sl):
            sl, tp1, tp2 = base["stop_loss"], base["tp1"], base["tp2"]

        risk_dist = abs(entry - sl) or 1.0
        rr1 = round(abs(tp1 - entry) / risk_dist, 2)
        rr2 = round(abs(tp2 - entry) / risk_dist, 2)

        return {
            "direction": direction,
            "entry_price": entry,
            "stop_loss": sl,
            "tp1": tp1,
            "tp2": tp2,
            "rr_tp1": rr1,
            "rr_tp2": rr2,
            "confidence": max(20, min(95, int(ai.get("confidence", base["confidence"])))),
            "engine_mode": f"Gemini AI ({settings.gemini_model})",
            "summary_en": str(ai.get("summary_en") or base["summary_en"]),
            "summary_kh": str(ai.get("summary_kh") or base["summary_kh"]),
            "reasons": [str(x) for x in (ai.get("reasons") or base["reasons"])][:4],
            "warnings": [str(x) for x in (ai.get("warnings") or base["warnings"])][:3],
        }
    except Exception:
        return base


async def review_ea_signal(
    bot_name: str,
    symbol: str,
    timeframe: str,
    direction: str,
    entry: float,
    sl: float,
    tp1: float,
    tp2: float,
    ind: dict[str, Any] | None,
) -> dict[str, Any]:
    """Add AI confidence score & Khmer/English commentary to an incoming MT5 EA setup."""
    risk = abs(entry - sl) or 1.0
    rr1 = round(abs(tp1 - entry) / risk, 2)
    rr2 = round(abs(tp2 - entry) / risk, 2)

    aligned = False
    reasons = [f"Triggered directly by {bot_name} on MT5 ({timeframe})."]
    warnings: list[str] = []
    score = 72

    if ind:
        if (direction == "BUY" and ind["bias"] == "BULLISH") or (direction == "SELL" and ind["bias"] == "BEARISH"):
            aligned = True
            score += 12
            reasons.append(f"Live market indicators confirm {direction} bias ({ind['agreement']}).")
        elif ind["bias"] != "NEUTRAL":
            score -= 14
            warnings.append(f"Counter-trend alert: live indicators currently lean {ind['bias']}.")
        if ind["adx14"] < 18:
            score -= 8
            warnings.append(f"Low ADX ({ind['adx14']}) — choppy conditions; monitor partial TP1 closely.")
        else:
            reasons.append(f"Market regime: {ind['regime']} (ADX {ind['adx14']}, RSI {ind['rsi14']}).")

    if rr1 < 1.3:
        warnings.append(f"TP1 R:R ({rr1}) is tight — watch broker spread.")

    score = max(35, min(96, score))
    summary_en = f"{bot_name} opened {direction} on {symbol} ({timeframe}) with R:R 1:{rr1} / 1:{rr2}."
    summary_kh = f"Bot {bot_name} បានចេញ Signal {direction} លើ {symbol} ({timeframe}) — គោលដៅ R:R 1:{rr1} / 1:{rr2}។"

    if settings.gemini_api_key and ind:
        prompt = f"""Review this live MT5 EA signal from {bot_name} on {symbol} ({timeframe}):
Direction: {direction}, Entry: {entry}, SL: {sl}, TP1: {tp1} (1:{rr1}R), TP2: {tp2} (1:{rr2}R)
Live Indicators: {json.dumps(ind)}
Return JSON: {{"confidence": int 30-95, "summary_en": str, "summary_kh": str, "reasons": [str], "warnings": [str]}}"""
        ai = await _call_gemini_json(prompt)
        if ai:
            return {
                "confidence": max(30, min(95, int(ai.get("confidence", score)))),
                "engine_mode": f"MT5 EA + Gemini ({settings.gemini_model})",
                "summary_en": str(ai.get("summary_en") or summary_en),
                "summary_kh": str(ai.get("summary_kh") or summary_kh),
                "reasons": [str(x) for x in (ai.get("reasons") or reasons)][:4],
                "warnings": [str(x) for x in (ai.get("warnings") or warnings)][:3],
            }

    return {
        "confidence": score,
        "engine_mode": "MT5 EA + Rule Review" + (" (Aligned)" if aligned else ""),
        "summary_en": summary_en,
        "summary_kh": summary_kh,
        "reasons": reasons,
        "warnings": warnings,
    }

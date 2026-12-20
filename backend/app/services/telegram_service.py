from __future__ import annotations

import html
from typing import Any

import httpx

from app.config import settings


def _esc(val: Any) -> str:
    return html.escape(str(val), quote=False)


def is_telegram_configured() -> bool:
    return bool(settings.telegram_bot_token and settings.telegram_chat_id)


async def send_telegram_message(text: str) -> dict[str, Any]:
    if not is_telegram_configured():
        return {"sent": False, "reason": "Telegram not configured in .env"}

    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    payload = {
        "chat_id": settings.telegram_chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code == 200:
                return {"sent": True}
            return {"sent": False, "reason": f"HTTP {resp.status_code}: {resp.text[:160]}"}
    except Exception as exc:
        return {"sent": False, "reason": str(exc)}


async def notify_new_signal(sig: dict[str, Any]) -> dict[str, Any]:
    if sig["direction"] == "WAIT":
        return {"sent": False, "reason": "WAIT plans are not pushed"}

    arrow = "🟢 BUY" if sig["direction"] == "BUY" else "🔴 SELL"
    reasons_txt = "\n".join(f"• {_esc(r)}" for r in sig.get("reasons", [])[:3])
    warn_txt = ""
    if sig.get("warnings"):
        warn_txt = "\n\n⚠️ <b>Risk Notes:</b>\n" + "\n".join(f"• {_esc(w)}" for w in sig["warnings"][:2])

    msg = (
        f"<b>{arrow} {_esc(sig['symbol'])} ({_esc(sig['timeframe'])})</b>\n"
        f"Source: <code>{_esc(sig['source'])}</code> · Score: <b>{_esc(sig['confidence'])}%</b>\n\n"
        f"🎯 Entry: <code>{_esc(sig['entry_price'])}</code>\n"
        f"🛑 Stop Loss: <code>{_esc(sig['stop_loss'])}</code>\n"
        f"✅ TP1 (1:{_esc(sig['rr_tp1'])}R): <code>{_esc(sig['tp1'])}</code>\n"
        f"🚀 TP2 (1:{_esc(sig['rr_tp2'])}R): <code>{_esc(sig['tp2'])}</code>\n\n"
        f"📊 Regime: {_esc(sig['regime'])} · {_esc(sig['session_kh'])}\n"
        f"🧠 {_esc(sig['summary_kh'])}\n\n"
        f"{reasons_txt}{warn_txt}"
    )
    return await send_telegram_message(msg)


async def notify_signal_outcome(sig: dict[str, Any]) -> dict[str, Any]:
    status = sig["status"]
    icon = "✅" if status in ("TP1_HIT", "TP2_HIT") else ("🛑" if status == "SL_HIT" else "⚪")
    r_str = f"{sig['result_r']:+.2f}R" if sig.get("result_r") is not None else ""
    msg = (
        f"{icon} <b>{_esc(sig['symbol'])} {_esc(sig['direction'])} — {_esc(status)}</b> {_esc(r_str)}\n"
        f"Source: <code>{_esc(sig['source'])}</code> · Signal #{_esc(sig['id'])}\n"
        f"Entry: <code>{_esc(sig['entry_price'])}</code> → Close: <code>{_esc(sig.get('close_price', '-'))}</code>\n"
        f"{_esc(sig.get('outcome_note') or '')}"
    )
    return await send_telegram_message(msg)


async def notify_daily_dd_guard(risk: dict[str, Any], level: str) -> dict[str, Any]:
    """Push a high-priority Telegram alert when MT5 Daily Drawdown hits WARNING (1.5%) or LOCKED (2.5%)."""
    is_locked = level == "LOCKED"
    title = (
        "🚨 <b>DAILY DD LOCK TRIGGERED (STOP TRADING)</b>"
        if is_locked
        else "⚠️ <b>DAILY DD WARNING — APPROACHING LIMIT</b>"
    )
    note_kh = (
        "🛑 ប្រព័ន្ធបានឈានដល់ដែនខាតប្រចាំថ្ងៃហើយ! សូមផ្អាកការជួញដូរសម្រាប់ថ្ងៃនេះ។"
        if is_locked
        else "⚠️ ការខាតប្រចាំថ្ងៃជិតដល់កម្រិតកំណត់ហើយ សូមប្រុងប្រយ័ត្នហានិភ័យ។"
    )
    dd = float(risk.get("daily_drawdown_pct") or 0.0)
    limit = float(risk.get("max_daily_dd_pct") or 2.5)
    rem = float(risk.get("remaining_dd_pct") or 0.0)
    eq = float(risk.get("equity") or 0.0)
    pnl = float(risk.get("daily_pnl") or 0.0)
    broker = _esc(risk.get("broker") or "MT5")
    day = _esc(risk.get("trading_day") or "")

    msg = (
        f"{title}\n"
        f"Broker: <code>{broker}</code> · Day: <code>{day}</code>\n\n"
        f"📉 Drawdown: <b>{dd:.2f}% / {limit:.2f}%</b> (Remaining: <b>{rem:.2f}%</b>)\n"
        f"💰 Equity: <code>${eq:,.2f}</code> · Daily P/L: <code>{pnl:+,.2f}</code>\n\n"
        f"{note_kh}"
    )
    return await send_telegram_message(msg)

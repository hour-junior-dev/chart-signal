from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import httpx

KH_TZ = timezone(timedelta(hours=7))

_news_cache: dict[str, Any] = {"ts": 0.0, "events": [], "source": "ForexFactory"}


async def fetch_macro_news() -> dict[str, Any]:
    now = time.time()
    if now - _news_cache["ts"] < 900 and _news_cache["events"]:
        return {"source": _news_cache["source"], "events": _news_cache["events"]}

    events: list[dict[str, Any]] = []
    source = "ForexFactory Live Feed"
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get("https://nfs.faireconomy.media/ff_calendar_thisweek.json")
            if resp.status_code == 200:
                raw = resp.json()
                now_utc = datetime.now(UTC)
                for item in raw:
                    currency = str(item.get("country", "")).upper()
                    impact = str(item.get("impact", "")).capitalize()
                    if currency not in ("USD", "EUR", "GBP"):
                        continue
                    if impact not in ("High", "Medium"):
                        continue
                    dt_str = item.get("date", "")
                    time_kh = dt_str
                    is_upcoming = True
                    minutes_until = None
                    try:
                        dt = datetime.fromisoformat(dt_str)
                        dt_kh = dt.astimezone(KH_TZ)
                        time_kh = dt_kh.strftime("%a %d %b · %H:%M GMT+7")
                        diff_min = int((dt.astimezone(UTC) - now_utc).total_seconds() // 60)
                        is_upcoming = diff_min >= -30
                        minutes_until = diff_min
                    except Exception:
                        pass

                    events.append(
                        {
                            "title": item.get("title", "Macro Release"),
                            "currency": currency,
                            "impact": impact,
                            "forecast": item.get("forecast") or "—",
                            "previous": item.get("previous") or "—",
                            "time_kh": time_kh,
                            "is_upcoming": is_upcoming,
                            "minutes_until": minutes_until,
                        }
                    )
    except Exception:
        source = "Cached Macro Schedule"

    # Prioritize upcoming High-Impact USD events (critical for Gold XAUUSD)
    events.sort(key=lambda e: (not e["is_upcoming"], e["impact"] != "High", e["minutes_until"] or 99999))
    events = events[:16]

    if events:
        _news_cache["ts"] = now
        _news_cache["events"] = events
        _news_cache["source"] = source

    return {"source": source, "events": events}

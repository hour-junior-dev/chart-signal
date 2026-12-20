"""Single source of truth for trading-session hours.

The MT5 EAs (SMC v8, Scalper v8) write their session inputs in
MetaQuotes server time: GMT+2 in winter and GMT+3 during US daylight saving.
Cambodia is GMT+7 all year, so every window shifts by 1 hour when US DST flips
(second Sunday of March to first Sunday of November).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any

KH_TZ = timezone(timedelta(hours=7))

# Windows in MetaQuotes hours, taken from the v8 EA inputs: (start, end), end exclusive.
_MQ_WINDOWS: dict[str, tuple[int, int]] = {
    "asian_range": (0, 7),  # SMC InpAsianStartHour/EndHour: liquidity range
    "asian": (1, 9),  # Scalper InpAsianStartHour/EndHour: stricter ADX filter
    "london_kz": (9, 12),  # SMC InpKillzone1
    "ny_kz": (14, 19),  # SMC InpKillzone2
    "rollover": (23, 1),  # InpRolloverStartHour/EndHour
}


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    first_sunday = first + timedelta(days=(6 - first.weekday()) % 7)
    return first_sunday + timedelta(weeks=n - 1)


def is_us_dst(d: date) -> bool:
    start = _nth_sunday(d.year, 3, 2)
    end = _nth_sunday(d.year, 11, 1)
    return start <= d < end


def hour_in_window(hour: int, start: int, end: int) -> bool:
    if start <= end:
        return start <= hour < end
    return hour >= start or hour < end


def get_session_windows(now: datetime | None = None) -> dict[str, Any]:
    """Session windows expressed in Cambodia (GMT+7) hours for the given moment."""
    now_utc = (now or datetime.now(UTC)).astimezone(UTC)
    dst = is_us_dst(now_utc.date())
    shift = 4 if dst else 5  # MetaQuotes hour -> Cambodia hour
    windows = {key: {"start": (s + shift) % 24, "end": (e + shift) % 24} for key, (s, e) in _MQ_WINDOWS.items()}
    return {
        "us_dst": dst,
        "mt_server_gmt_offset": 3 if dst else 2,
        "windows": windows,
    }


def sessions_at_hour(kh_hour: int, now: datetime | None = None) -> dict[str, bool]:
    w = get_session_windows(now)["windows"]
    flags = {k: hour_in_window(kh_hour, v["start"], v["end"]) for k, v in w.items()}
    flags["in_killzone"] = flags["london_kz"] or flags["ny_kz"]
    return flags


def session_label(kh_hour: int, now: datetime | None = None) -> str:
    f = sessions_at_hour(kh_hour, now)
    if f["rollover"]:
        return "Rollover"
    if f["ny_kz"]:
        return "New York Killzone"
    if f["london_kz"]:
        return "London Killzone"
    if f["asian_range"]:
        return "Asia Session"
    return "Off-hours"

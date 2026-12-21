"""UTC times of the form `YYYY-MM-DDTHH:MM:SSZ`, by arithmetic alone.

A merge's `merged_at` has this form (spec section 6, "Merge time"). Pure: no clock
and no `datetime`, so the projection's neighbours stay deterministic (invariant 3).
Days are counted from 1970-01-01 in the proleptic Gregorian calendar.
"""

from __future__ import annotations

import re

DAY_MS = 86_400_000
_UTC = re.compile(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})Z")


def _leap(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def days_in_month(year: int, month: int) -> int:
    if month == 2:
        return 29 if _leap(year) else 28
    return 30 if month in (4, 6, 9, 11) else 31


def days_from_civil(year: int, month: int, day: int) -> int:
    """Days since 1970-01-01 of a calendar date."""
    year -= month <= 2
    era = year // 400
    yoe = year - era * 400
    doy = (153 * (month + (-3 if month > 2 else 9)) + 2) // 5 + day - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146_097 + doe - 719_468


def civil_from_days(days: int) -> tuple[int, int, int]:
    """(year, month, day) of a count of days since 1970-01-01."""
    days += 719_468
    era = days // 146_097
    doe = days - era * 146_097
    yoe = (doe - doe // 1460 + doe // 36_524 - doe // 146_096) // 365
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    day = doy - (153 * mp + 2) // 5 + 1
    month = mp + (3 if mp < 10 else -9)
    return yoe + era * 400 + (month <= 2), month, day


def parse_utc(text: object) -> int | None:
    """Milliseconds since the epoch of `YYYY-MM-DDTHH:MM:SSZ`; None for any other form,
    an impossible date, or a time outside 00:00:00-23:59:59."""
    match = _UTC.fullmatch(text) if isinstance(text, str) else None
    if match is None:
        return None
    year, month, day, hour, minute, second = map(int, match.groups())
    if not (1 <= month <= 12 and 1 <= day <= days_in_month(year, month)):
        return None
    if hour > 23 or minute > 59 or second > 59:
        return None
    seconds = ((days_from_civil(year, month, day) * 24 + hour) * 60 + minute) * 60 + second
    return seconds * 1000


def iso_day(day: int) -> str:
    """`YYYY-MM-DD` of a count of days since 1970-01-01."""
    year, month, dom = civil_from_days(day)
    return f"{year:04d}-{month:02d}-{dom:02d}"


def format_utc(ms: int) -> str:
    """`YYYY-MM-DDTHH:MM:SSZ` of a clock in milliseconds (truncated to the second)."""
    day, rest = divmod(ms, DAY_MS)
    seconds = rest // 1000
    hour, minute, second = seconds // 3600, seconds % 3600 // 60, seconds % 60
    return f"{iso_day(day)}T{hour:02d}:{minute:02d}:{second:02d}Z"

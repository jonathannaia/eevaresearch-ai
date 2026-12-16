"""Publication dates that are a calendar date only (Japan step 1
follow-up, 2026-12-16, design/DECISIONS.md).

An official news-release list page states the day an item was released
and nothing more. That day is stored as it is, as a bare ISO date
("2026-12-16"), never as a timestamp: a midnight in one zone shown in
another would move it to the previous day. Every display shows the
stored date exactly, with no time of day and no zone.

Where an instant is needed (freshness windows, ordering, "not in the
future" guards), a bare date stands for the first moment that date
exists anywhere: 00:00 at UTC+14. So a date is never "in the future"
once it has begun somewhere on Earth, and no time of day is invented
for display.

Pure; imported by data_access, logic and ui alike."""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone

_CALENDAR_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_EARLIEST_ZONE = timezone(timedelta(hours=14))


def calendar_date_of(value: str | None) -> date | None:
    """The date, when `value` is a bare calendar date ("2026-12-16");
    None for a timestamp or anything else."""
    if not value or not _CALENDAR_DATE_RE.match(value.strip()):
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def is_calendar_date(value: str | None) -> bool:
    return calendar_date_of(value) is not None


def published_instant(value: str | None) -> datetime | None:
    """A timezone-aware instant for ordering and windows. A bare
    calendar date is its first moment anywhere (00:00 UTC+14); a naive
    timestamp is taken as UTC; anything unparseable is None."""
    if not value:
        return None
    day = calendar_date_of(value)
    if day is not None:
        return datetime.combine(day, time(0, 0), tzinfo=_EARLIEST_ZONE)
    try:
        parsed = datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)

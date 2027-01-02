"""Filing times (發言時間) in TWSE/TPEx payloads, to aware datetimes.

The field is HHMMSS in Taipei time with the leading zero dropped:
`92125` is 09:21:25 and `63837` is 06:38:37, beside six-digit values
such as `183904` (design/research/taiwan-coverage.md, section 5). TWSE's
rule says filing deadlines are "based on Taiwan time" (section 2.6).

Only five- and six-digit values are read. A shorter value would mean a
time before 01:00 written with more than one zero dropped; none was
seen, so it is rejected rather than padded on an assumption.

Taiwan has kept UTC+8 without daylight saving since 1979, so a fixed
offset is exact for every filing these feeds carry.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, time, timedelta, timezone

from src.data_access.taiwan.dates import parse_roc_compact_date

TAIPEI = timezone(timedelta(hours=8), "Asia/Taipei")

_FILING_TIME = re.compile(r"\d{5,6}")


def parse_filing_time(text: str | None) -> time | None:
    """`92125` -> 09:21:25. None for anything else than five or six
    digits forming a real time of day."""
    if text is None:
        return None
    folded = unicodedata.normalize("NFKC", text).strip()
    if _FILING_TIME.fullmatch(folded) is None:
        return None
    padded = folded.zfill(6)
    hour, minute, second = int(padded[:2]), int(padded[2:4]), int(padded[4:])
    if hour > 23 or minute > 59 or second > 59:
        return None
    return time(hour, minute, second)


def filed_at(filing_date: date | None, filing_time: time | None) -> datetime | None:
    """The filing moment, aware, in Taipei time."""
    if filing_date is None or filing_time is None:
        return None
    return datetime.combine(filing_date, filing_time, tzinfo=TAIPEI)


def parse_filed_at(roc_date_text: str | None, time_text: str | None) -> datetime | None:
    """發言日期 (7-digit ROC) plus 發言時間 -> an aware Taipei datetime,
    or None if either part does not read."""
    return filed_at(parse_roc_compact_date(roc_date_text), parse_filing_time(time_text))

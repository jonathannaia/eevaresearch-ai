"""Dates in TWSE/TPEx payloads: ROC (民國) and Gregorian, to `date`.

The same payload mixes calendars (design/research/taiwan-coverage.md,
section 5):

- fixed-width fields: 出表日期/發言日期/事實發生日 are 7-digit ROC
  (`1160101`); 資料年月 is a 5-digit ROC year-month (`11511`); but the
  company-basics 上市日期/成立日期 are 8-digit Gregorian (`19940905`);
- inside 說明 text: `115/12/31`, `115/6/2`, `115年12月31日`,
  `民國115年11月09日`, and also Gregorian `2026年6月5日`, `2026.12.31`.

Rules, so nothing is guessed:

- Fixed-width fields have one parser per calendar; the caller names it.
  A fixed-width value of the wrong length is rejected, never re-read in
  the other calendar.
- In free text the year's digit count decides: three digits (or an
  explicit 民國 prefix) is ROC, four digits is Gregorian. A two-digit
  year without 民國 could be either, so it is rejected, and so is a
  month/day with no year (`9/23`, as in the subject "(補充9/23)").
- Mixed separators, impossible dates and year 0 are rejected.

Every parser returns None for anything it rejects. ROC year N is
Gregorian N + 1911.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date

ROC_YEAR_OFFSET = 1911

_COMPACT_ROC_DATE = re.compile(r"(\d{3})(\d{2})(\d{2})")
_COMPACT_GREGORIAN_DATE = re.compile(r"(\d{4})(\d{2})(\d{2})")
_COMPACT_ROC_YEAR_MONTH = re.compile(r"(\d{3})(\d{2})")

# One date in text. The separator is captured twice and must repeat
# (backreference), so `115/12.31` does not match.
_SEPARATED_DATE = re.compile(
    r"(?<![\d.,/])(?P<roc>民國\s*)?(?P<y>\d{2,4})\s*(?P<sep>[/.\-])\s*(?P<m>\d{1,2})\s*(?P=sep)\s*(?P<d>\d{1,2})(?!\d|[.,]\d)"
)
_CJK_DATE = re.compile(
    r"(?<!\d)(?P<roc>民國\s*)?(?P<y>\d{2,4})\s*年\s*(?P<m>\d{1,2})\s*月\s*(?P<d>\d{1,2})\s*日"
)
_CJK_YEAR_MONTH = re.compile(r"(?P<roc>民國\s*)?(?P<y>\d{2,4})\s*年\s*(?P<m>\d{1,2})\s*月(?!\s*\d{1,2}\s*日)")
_RANGE_SEPARATOR = re.compile(r"\s*(?:~|～|至)\s*")


def _fold(text: str) -> str:
    """Full-width digits and separators to ASCII, for parsing only."""
    return unicodedata.normalize("NFKC", text).strip()


def _real_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _calendar_year(year_text: str, explicit_roc: bool) -> int | None:
    """The Gregorian year a year written in free text names, or None if
    the text alone cannot say which calendar it is in."""
    year = int(year_text)
    if explicit_roc:
        return year + ROC_YEAR_OFFSET if 1 <= year <= 999 and len(year_text) <= 3 else None
    if len(year_text) == 3:
        return year + ROC_YEAR_OFFSET if year >= 1 else None
    if len(year_text) == 4:
        return year if year >= 1000 else None
    return None  # two digits without 民國: ROC or a Gregorian short year


def parse_roc_compact_date(text: str | None) -> date | None:
    """A 7-digit ROC date field (`1160101` is 2027-01-01)."""
    if text is None:
        return None
    match = _COMPACT_ROC_DATE.fullmatch(_fold(text))
    if match is None:
        return None
    year = int(match.group(1))
    if year < 1:
        return None
    return _real_date(year + ROC_YEAR_OFFSET, int(match.group(2)), int(match.group(3)))


def parse_gregorian_compact_date(text: str | None) -> date | None:
    """An 8-digit Gregorian date field (`19940905`)."""
    if text is None:
        return None
    match = _COMPACT_GREGORIAN_DATE.fullmatch(_fold(text))
    if match is None:
        return None
    year = int(match.group(1))
    if year < 1000:
        return None
    return _real_date(year, int(match.group(2)), int(match.group(3)))


@dataclass(frozen=True)
class YearMonth:
    year: int
    month: int

    def iso(self) -> str:
        return f"{self.year:04d}-{self.month:02d}"


def parse_roc_year_month(text: str | None) -> YearMonth | None:
    """The 5-digit ROC 資料年月 field (`11511` is November 2026)."""
    if text is None:
        return None
    match = _COMPACT_ROC_YEAR_MONTH.fullmatch(_fold(text))
    if match is None:
        return None
    year, month = int(match.group(1)), int(match.group(2))
    if year < 1 or not 1 <= month <= 12:
        return None
    return YearMonth(year + ROC_YEAR_OFFSET, month)


def _date_from_match(match: re.Match[str]) -> date | None:
    year = _calendar_year(match.group("y"), bool(match.group("roc")))
    if year is None:
        return None
    return _real_date(year, int(match.group("m")), int(match.group("d")))


def parse_filed_date(text: str | None) -> date | None:
    """One date written in text, in any form seen in 說明 or 主旨; the
    whole string must be the date."""
    if text is None:
        return None
    folded = _fold(text)
    for pattern in (_SEPARATED_DATE, _CJK_DATE):
        match = pattern.fullmatch(folded)
        if match is not None:
            return _date_from_match(match)
    return None


def parse_filed_year_month(text: str | None) -> YearMonth | None:
    """A year and month written in text (`115年12月`, as in a company's
    own self-settled revenue subject); the whole string must be it."""
    if text is None:
        return None
    match = _CJK_YEAR_MONTH.fullmatch(_fold(text))
    if match is None:
        return None
    year = _calendar_year(match.group("y"), bool(match.group("roc")))
    month = int(match.group("m"))
    if year is None or not 1 <= month <= 12:
        return None
    return YearMonth(year, month)


@dataclass(frozen=True)
class DateRange:
    """A 事實發生日 as filed: one date, or a range such as
    `115/6/2~115/12/31` (a cumulative disclosure, not one event)."""

    start: date
    end: date

    @property
    def is_range(self) -> bool:
        return self.start != self.end


def parse_filed_date_range(text: str | None) -> DateRange | None:
    """A date or a `start~end` range. Both ends must parse, and the end
    may not come before the start."""
    if text is None:
        return None
    parts = _RANGE_SEPARATOR.split(_fold(text))
    if len(parts) == 1:
        single = parse_filed_date(parts[0])
        return DateRange(single, single) if single is not None else None
    if len(parts) != 2:
        return None
    start, end = parse_filed_date(parts[0]), parse_filed_date(parts[1])
    if start is None or end is None or end < start:
        return None
    return DateRange(start, end)


def find_filed_dates(text: str | None) -> tuple[date, ...] | None:
    """Every full date written in a piece of text, in order. None if the
    text holds a date-like token that cannot be read with certainty (a
    two-digit year, an impossible day), so a caller never gets a partial
    list presented as complete."""
    if text is None:
        return None
    folded = _fold(text)
    found: list[tuple[int, date]] = []
    for pattern in (_SEPARATED_DATE, _CJK_DATE):
        for match in pattern.finditer(folded):
            parsed = _date_from_match(match)
            if parsed is None:
                return None
            found.append((match.start(), parsed))
    return tuple(parsed for _, parsed in sorted(found))

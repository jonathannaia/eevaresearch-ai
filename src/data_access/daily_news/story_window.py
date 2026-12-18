"""The date window a windowed editorial read uses (dashboard speed pass,
design/DECISIONS.md 2026-12-18).

A windowed read is a PRE-FILTER, never the display rule. The freshness
checks (High and Early: 7 days; Background: 72 hours, with the
per-source/total caps) in editorial_pipeline still run, unchanged, on
whatever the window returns. So the window only has to
be a superset of every story those rules could show, and it is built to
err on the side of returning too much:

  * the stored `published_at` is text in several shapes (production on
    2026-12-18: ISO with offset, ISO with microseconds, a bare
    YYYY-MM-DD, a bare YYYYMMDD, ISO without offset). Only a value that
    starts with YYYY-MM-DD is compared against the bound; any other
    shape, an empty value or a missing one is always kept;
  * the bound is a calendar date compared as text, and the caller adds a
    margin of whole days on top of the display window, which covers any
    UTC offset (at most 14 hours) and a cached read that is up to one
    TTL old.

This module is pure: no I/O, no clock read.
"""
from __future__ import annotations

import re
from datetime import date

_ISO_DATE_PREFIX = re.compile(r"^\d{4}-\d{2}-\d{2}")

# The SQL counterpart of _ISO_DATE_PREFIX, for the Postgres read. Kept
# here so the two predicates are reviewed side by side.
SQL_ISO_DATE_PREFIX_PATTERN = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}"


def published_on_or_after_superset(published_at: str | None, since: date) -> bool:
    """True when the story may be on or after `since` — the Python
    mirror of the Postgres predicate in
    postgres_state_db.editorial_story_repository.load_stories_published_since."""
    if not published_at or not _ISO_DATE_PREFIX.match(published_at):
        return True
    return published_at >= since.isoformat()

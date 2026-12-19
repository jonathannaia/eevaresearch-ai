"""Shared, cached reads of the Daily News story stores (dashboard speed
pass, design/DECISIONS.md 2026-12-18).

Before this module, every section that needed stories loaded the whole
table for itself: `SELECT *` of every issuer story and every editorial
story, excerpts included, through a factory that opened a new Postgres
connection each time. A cold dashboard render did that three times per
table (sidebar badge, Signals feed, "More from tracked coverage"); the
Signals page and a Company page did it twice for editorial alone.

Three layers, each with one job:

  1. A WINDOWED read where the view only shows recent stories. Every
     editorial view that goes through editorial_pipeline's display rules
     shows at most 7 days (High and Early; Background 72 hours), so it
     reads an 11-day window (EDITORIAL_READ_WINDOW_DAYS) instead of the
     whole table. The display
     rules still run, unchanged, on what the window returns; the window
     is only a superset pre-filter (see story_window.py).
     Issuer stories are NOT windowed: the Signals page falls back to a
     company's older official updates when it has none in 7 days, and
     cross-language duplicate pairing walks the whole set, so both need
     the full table (857 rows on 2026-12-18).

  2. A CROSS-USER cache: `st.cache_data`, TTL STORY_READ_CACHE_TTL_SECONDS
     (60 s). These are shared reads — the same stories for every
     signed-in user — and the cache key is only the backend name, the
     cache directory and whether a state DB URL is configured (never the
     URL, a DSN or the Settings object, which is passed underscore-
     prefixed so Streamlit never hashes it). A worker write therefore
     shows up on the next read after the entry expires, at most 60 s
     later. Nothing user-scoped goes through this module.
     The issuer entry holds the raw stories AND their reconciled
     canonical set (select_canonical_stories, an O(n^2) pairing pass of
     150-700 ms at 857 rows), computed once per entry instead of once
     per render. Both come from the same read, so they never disagree.

     Today speed pass (2026-12-18): on Postgres the same reads are cached
     instead under a DATA VERSION of their tables (src/ui/data_version.py)
     for 15 minutes, so a worker write shows on the very next render and
     an idle hour no longer makes every visit cold; a miss reads on one
     shared connection. JSON and SQLite keep the 60 s TTL above. When the
     version read fails, the read goes to the store and nothing is
     cached. Reconciliation now compares only same-company,
     different-language pairs (exactly the pairs that can match).

  3. A PER-RERUN memo (src/ui/rerun_memo.py), so the sections of one
     render share one object instead of each unpickling its own copy of
     a cache hit.

Fail closed. A read that raises is never cached and never memoized: the
exception reaches the caller exactly as before, and each caller keeps
its own existing "unavailable" handling. `st.cache_data` stores only a
value that was returned, never an exception.

Outside a running Streamlit script (workers, scripts, plain unit tests)
the cache layer is skipped and every call reads the store, which is what
those callers did before.

Every real read is logged by render_timing.repository_read() (names and
counts only).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import sqlite3

import psycopg
import streamlit as st

from src.config.settings import Settings
from src.data_access.daily_news import daily_news_backend, editorial_pipeline
from src.data_access.daily_news.story_window import published_on_or_after_superset
from src.models.daily_news_models import EditorialStory, NewsStory
from src.ui import data_version, render_timing, rerun_memo

STORY_READ_CACHE_TTL_SECONDS = 60

# editorial_pipeline shows High and Early editorial stories from the last
# 7 days (SIGNAL_WINDOW_DAYS; Background: 72 hours). The read window adds
# four days on top: enough for any UTC offset in a stored timestamp (at
# most 14 h) and for a cache entry that is up to one TTL old, with room to
# spare. Over-reading is harmless; under-reading would hide a story, so
# the margin errs wide.
EDITORIAL_READ_WINDOW_DAYS = editorial_pipeline.SIGNAL_WINDOW_DAYS + 4


def _identity(settings: Settings) -> tuple[str, str, bool]:
    """Non-secret cache identity: backend name, cache directory, and
    whether a state DB URL is configured at all (never its value)."""
    return (
        (settings.db_backend or "json").strip().lower(),
        str(settings.cache_dir),
        bool(settings.state_db_url),
    )


def _in_script_run() -> bool:
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx

        return get_script_run_ctx(suppress_warning=True) is not None
    except Exception:  # noqa: BLE001 — no runtime means no cache, never an error
        return False


def _close(repository) -> None:
    """Closes the connection a Postgres/SQLite repository was built
    around. The factory opens a new one per call and nothing used to
    close it; a JSON repository has none."""
    conn = getattr(repository, "conn", None)
    if isinstance(conn, (psycopg.Connection, sqlite3.Connection)):
        try:
            conn.close()
        except Exception:  # noqa: BLE001 — closing must never mask the read
            pass


# --- the reads themselves (no cache) --------------------------------------

def _read_issuer_stories(settings: Settings, conn: psycopg.Connection | None = None) -> dict[str, NewsStory]:
    """`conn`, when given, is the borrowed shared connection
    (src/ui/data_version.py): the same Postgres repository class runs on
    it, and it is never closed here."""
    with render_timing.repository_read("daily_news_stories.all") as read:
        if conn is not None:
            stories = daily_news_backend.PostgresDailyNewsRepository(conn=conn).load_stories()
        else:
            repository = daily_news_backend.get_daily_news_repository(settings)
            try:
                stories = repository.load_stories()
            finally:
                _close(repository)
        read.rows = len(stories)
    return stories


def _read_editorial_stories(
    settings: Settings, since: date | None, conn: psycopg.Connection | None = None,
) -> dict[str, EditorialStory]:
    name = "editorial_stories.all" if since is None else "editorial_stories.recent"
    with render_timing.repository_read(name) as read:
        if conn is not None:
            repository = daily_news_backend.PostgresEditorialStoryRepository(conn=conn)
        else:
            repository = daily_news_backend.get_editorial_story_repository(settings)
        try:
            if since is None:
                stories = repository.load_stories()
            elif hasattr(repository, "load_stories_published_since"):
                stories = repository.load_stories_published_since(since)
            else:
                # A repository without the windowed read (an older
                # implementation of the protocol): read everything and
                # apply the same superset rule, so the result is the same.
                stories = {
                    story_id: story for story_id, story in repository.load_stories().items()
                    if published_on_or_after_superset(story.published_at, since)
                }
        finally:
            if conn is None:  # a borrowed connection is never closed here
                _close(repository)
        read.rows = len(stories)
    return stories


def _editorial_window_start() -> date:
    return (datetime.now(timezone.utc) - timedelta(days=EDITORIAL_READ_WINDOW_DAYS)).date()


# --- the cross-user cache (only inside a running script) ------------------

def _reconcile(settings: Settings, raw: dict[str, NewsStory]) -> dict[str, NewsStory]:
    from src.data_access.daily_news import daily_news_pipeline

    return daily_news_pipeline.select_canonical_stories(raw, settings.cache_dir)


@st.cache_data(ttl=STORY_READ_CACHE_TTL_SECONDS, show_spinner=False, max_entries=8)
def _issuer_bundle_cached(
    identity: tuple[str, str, bool], _settings: Settings,
) -> tuple[dict[str, NewsStory], dict[str, NewsStory]]:
    """(raw, canonical) from ONE read, cached together. Reconciliation is
    a pure function of the stories plus the translations already cached
    on disk, so it is shared for the same TTL as the read it came from —
    the two can never disagree."""
    raw = _read_issuer_stories(_settings)
    return raw, _reconcile(_settings, raw)


@st.cache_data(ttl=STORY_READ_CACHE_TTL_SECONDS, show_spinner=False, max_entries=8)
def _recent_editorial_cached(identity: tuple[str, str, bool], _settings: Settings) -> dict[str, EditorialStory]:
    # The window start is computed inside the cached body, so an entry
    # covers [fill time - 7 days, now]; the 4-day margin above absorbs
    # the up-to-60-second age of the entry.
    return _read_editorial_stories(_settings, _editorial_window_start())


@st.cache_data(ttl=STORY_READ_CACHE_TTL_SECONDS, show_spinner=False, max_entries=8)
def _all_editorial_cached(identity: tuple[str, str, bool], _settings: Settings) -> dict[str, EditorialStory]:
    return _read_editorial_stories(_settings, None)


def _issuer_bundle_uncached(settings: Settings) -> tuple[dict[str, NewsStory], dict[str, NewsStory]]:
    raw = _read_issuer_stories(settings)
    return raw, _reconcile(settings, raw)


# --- the data-version cache (Postgres; see src/ui/data_version.py) --------
#
# Keyed on (identity, version): the entry lives VERSIONED_CACHE_TTL_SECONDS
# but a committed write to any table behind it changes `version`, so the
# next render misses and reads again. On a miss the read runs on the
# shared connection (no new connection per read), falling back to the
# factories if that fails. A read that raises is never cached.

@st.cache_data(ttl=data_version.VERSIONED_CACHE_TTL_SECONDS, show_spinner=False, max_entries=4)
def _issuer_bundle_versioned(
    identity: tuple[str, str, bool], version: str, _settings: Settings,
) -> tuple[dict[str, NewsStory], dict[str, NewsStory]]:
    data_version.note_miss()
    raw = data_version.read_shared(
        _settings, lambda conn: _read_issuer_stories(_settings, conn), lambda: _read_issuer_stories(_settings),
    )
    return raw, _reconcile(_settings, raw)


@st.cache_data(ttl=data_version.VERSIONED_CACHE_TTL_SECONDS, show_spinner=False, max_entries=4)
def _recent_editorial_versioned(identity: tuple[str, str, bool], version: str, _settings: Settings) -> dict[str, EditorialStory]:
    data_version.note_miss()
    # The window start is fixed when the entry is filled; the 4-day
    # margin of EDITORIAL_READ_WINDOW_DAYS covers an entry up to one TTL
    # (15 minutes) old many times over.
    since = _editorial_window_start()
    return data_version.read_shared(
        _settings, lambda conn: _read_editorial_stories(_settings, since, conn),
        lambda: _read_editorial_stories(_settings, since),
    )


@st.cache_data(ttl=data_version.VERSIONED_CACHE_TTL_SECONDS, show_spinner=False, max_entries=4)
def _all_editorial_versioned(identity: tuple[str, str, bool], version: str, _settings: Settings) -> dict[str, EditorialStory]:
    data_version.note_miss()
    return data_version.read_shared(
        _settings, lambda conn: _read_editorial_stories(_settings, None, conn),
        lambda: _read_editorial_stories(_settings, None),
    )


def _issuer_version(settings: Settings):
    """The issuer group's version plus the translation cache file the
    reconciliation reads (a newly cached translation can hide a
    localized duplicate, so it must refresh the entry too)."""
    from pathlib import Path

    from src.data_access.translation import translation_service

    version = data_version.version_of(settings, "issuer_stories")
    if not isinstance(version, str):
        return version
    return f"{version}#{data_version.file_token(translation_service._cache_path(Path(settings.cache_dir)))}"


def _shared(kind: str, settings: Settings, cached, uncached, versioned=None, group: str = ""):
    identity = _identity(settings)

    def _load():
        if not _in_script_run():
            return uncached(settings)
        from src.ui import today_warmup

        if kind in today_warmup.KIND_GROUPS:
            warm = today_warmup.served(settings, kind)
            if warm is not today_warmup.MISSING:
                return warm
        if versioned is not None:
            version = data_version.version_of(settings, group)
            if version is None:
                # The version read failed: read normally, cache nothing.
                return uncached(settings)
            if version is not data_version.UNSUPPORTED:
                return versioned(identity, version, settings)
        return cached(identity, settings)

    return rerun_memo.get_or_load((kind, identity), _load)


# --- public API ------------------------------------------------------------

def _issuer_bundle(settings: Settings) -> tuple[dict[str, NewsStory], dict[str, NewsStory]]:
    """Inside a running script only: the cached (raw, canonical) pair,
    once per rerun."""
    identity = _identity(settings)

    def _load():
        from src.ui import today_warmup

        warm = today_warmup.served(settings, "issuer_bundle")
        if warm is not today_warmup.MISSING:
            return warm
        version = _issuer_version(settings)
        if version is None:
            return _issuer_bundle_uncached(settings)  # version unknown: read normally, cache nothing
        if version is data_version.UNSUPPORTED:
            return _issuer_bundle_cached(identity, settings)
        return _issuer_bundle_versioned(identity, version, settings)

    return rerun_memo.get_or_load(("issuer_bundle", identity), _load)


def issuer_stories(settings: Settings) -> dict[str, NewsStory]:
    """Every persisted issuer story (the same dict
    get_daily_news_repository(settings).load_stories() returns). Read-only:
    every caller in a rerun gets the same object."""
    if _in_script_run():
        return _issuer_bundle(settings)[0]
    return rerun_memo.get_or_load(("issuer_stories", _identity(settings)), lambda: _read_issuer_stories(settings))


def canonical_issuer_stories(settings: Settings, raw: dict[str, NewsStory] | None = None) -> dict[str, NewsStory]:
    """issuer_stories() after cross-language duplicate reconciliation —
    the exact call the Signals feed and the dashboard each made, made
    once (and, in a running app, cached with the read it came from).
    Reads only an already-cached translation, never a live one (see
    select_canonical_stories).

    `raw`, when given, must be what issuer_stories(settings) just
    returned (a successful read) — it saves a second read outside a
    running app. Never pass a stand-in for a failed read: the result is
    remembered for the rest of the rerun."""
    if _in_script_run():
        return _issuer_bundle(settings)[1]
    return rerun_memo.get_or_load(
        ("canonical_issuer_stories", _identity(settings)),
        lambda: _reconcile(settings, raw if raw is not None else issuer_stories(settings)),
    )


def recent_editorial_stories(settings: Settings) -> dict[str, EditorialStory]:
    """Editorial stories that may be from the last EDITORIAL_READ_WINDOW_DAYS
    days — a superset of everything the display rules (7 days at most)
    can show.
    Use only for a view that applies those rules."""
    return _shared(
        "recent_editorial_stories", settings, _recent_editorial_cached, _recent_editorial_uncached,
        _recent_editorial_versioned, "editorial_stories",
    )


def all_editorial_stories(settings: Settings) -> dict[str, EditorialStory]:
    """Every non-suppressed editorial story, for a view with no date rule
    (Theme evidence: newest first, any age)."""
    return _shared(
        "all_editorial_stories", settings, _all_editorial_cached, _all_editorial_uncached,
        _all_editorial_versioned, "editorial_stories",
    )


def _recent_editorial_uncached(settings: Settings) -> dict[str, EditorialStory]:
    return _read_editorial_stories(settings, _editorial_window_start())


def _all_editorial_uncached(settings: Settings) -> dict[str, EditorialStory]:
    return _read_editorial_stories(settings, None)


def clear_cache() -> None:
    """Drops every cached story read. For tests (each test builds its own
    stores, often under the same default cache directory) and for any
    caller that has just written and must not wait out the TTL."""
    for cached in (
        _issuer_bundle_cached, _recent_editorial_cached, _all_editorial_cached,
        _issuer_bundle_versioned, _recent_editorial_versioned, _all_editorial_versioned,
    ):
        cached.clear()

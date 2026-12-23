"""Version-keyed shared reads for Today and the sidebar (Today speed pass,
design/DECISIONS.md 2026-12-18): the worker scan status behind "Filings
refreshed" / "Updated", the measured coverage rows, and the published
theses with their evidence.

Each read returns exactly what its previous call site read, through the
same repository methods. On Postgres (src/ui/data_version.py) it is
cached under the version of its own tables and, on a miss, read on the
shared connection; with any other backend, or when the version read
fails, it is read normally each rerun and nothing is cached.

Fail closed, as before: a read that raises is never cached. Where the
old call site turned a failure into a value (None, or a per-theme None),
the same value is returned here, but an incomplete result is never put
in the cache, so the next render reads again instead of replaying a
failure as if it were current.
"""
from __future__ import annotations

import streamlit as st

from src.config.settings import Settings
from src.ui import data_version, rerun_memo


def _in_script_run() -> bool:
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx

        return get_script_run_ctx(suppress_warning=True) is not None
    except Exception:  # noqa: BLE001 — no runtime means no cache, never an error
        return False


class _Incomplete(Exception):
    """Carries a fail-closed result out of a cached function so it is
    returned to the caller but not cached."""

    def __init__(self, value) -> None:
        super().__init__("incomplete read")
        self.value = value


def _load(kind: str, group: str, settings: Settings, versioned, read):
    """`read(settings, conn)` with conn None reads through the factories.
    `versioned(identity, version, settings)` is the st.cache_data
    wrapper. An _Incomplete from either is unwrapped and returned."""
    identity = data_version.identity(settings)

    def _once():
        try:
            if _in_script_run():
                # The warm generation first (src/ui/today_warmup.py): a
                # complete set of Today's reads built in the background.
                from src.ui import today_warmup

                warm = today_warmup.served(settings, kind)
                if warm is not today_warmup.MISSING:
                    return warm
                version = data_version.version_of(settings, group)
                if isinstance(version, str):
                    return versioned(identity, version, settings)
            return read(settings, None)
        except _Incomplete as incomplete:
            return incomplete.value

    return rerun_memo.get_or_load((kind, identity), _once)


def _shared_then_factories(settings: Settings, read):
    """Inside a cached function: the read on the shared connection, or
    through the factories when that is unavailable or failed."""
    return data_version.read_shared(settings, lambda conn: read(settings, conn), lambda: read(settings, None))


# --- worker scan status ("Filings refreshed" / "Updated") -----------------

def _read_scan_statuses(settings: Settings, conn) -> dict:
    """The same read radar_inbox._worker_scan_status_snapshot() makes.
    Raises on failure."""
    from src.data_access import backend_factory

    if conn is not None:
        return backend_factory.PostgresScanStatusRepository(conn=conn).get_all_scan_statuses()
    return backend_factory.get_scan_status_repository(settings).get_all_scan_statuses()


@st.cache_data(ttl=data_version.VERSIONED_CACHE_TTL_SECONDS, show_spinner=False, max_entries=4)
def _scan_statuses_versioned(identity: tuple, version: str, _settings: Settings) -> dict:
    data_version.note_miss()
    return _shared_then_factories(_settings, _read_scan_statuses)


def scan_statuses(settings: Settings) -> dict:
    """Every provider's ProviderScanStatus. Raises when it cannot be read."""
    return _load("scan_statuses", "scan_status", settings, _scan_statuses_versioned, _read_scan_statuses)


# --- measured coverage rows (Coverage health card) ------------------------

def _read_coverage_rows(settings: Settings, conn) -> tuple:
    """coverage_health.load_rows()'s read, raising instead of None."""
    from src.data_access import backend_factory

    if conn is not None:
        repository = backend_factory.PostgresCoverageStatusRepository(conn=conn)
    else:
        repository = backend_factory.get_coverage_status_repository(settings)
    return tuple(repository.get_all_coverage_statuses().values())


@st.cache_data(ttl=data_version.VERSIONED_CACHE_TTL_SECONDS, show_spinner=False, max_entries=4)
def _coverage_rows_versioned(identity: tuple, version: str, _settings: Settings) -> tuple:
    data_version.note_miss()
    return _shared_then_factories(_settings, _read_coverage_rows)


def coverage_rows(settings: Settings):
    """Every measured row, or None when coverage cannot be read — the
    same answer as coverage_health.load_rows()."""
    try:
        return _load("coverage_rows", "coverage", settings, _coverage_rows_versioned, _read_coverage_rows)
    except Exception:  # noqa: BLE001 — observability must never take down a page
        return None


# --- published theses (Active thesis card, Theses badge) ------------------

def _read_published_themes(settings: Settings, conn):
    """The same reads dashboard._published_theme_stats() made: the
    published list (raises on failure), then each theme's evidence and
    company map, a failed one mapped to None. A result with any None
    detail is raised as _Incomplete so it is returned but not cached."""
    from src.data_access import backend_factory

    if conn is not None:
        repository = backend_factory.PostgresThemeRepository(conn=conn)
    else:
        repository = backend_factory.get_theme_repository(settings)
    themes = repository.list_published_themes()
    details: dict = {}
    for theme in themes:
        try:
            details[theme.id] = (tuple(repository.evidence_for_theme(theme.id)), tuple(repository.company_map_for_theme(theme.id)))
        except Exception:  # noqa: BLE001 — one theme's count lookup failing must not take down the row
            details[theme.id] = None
    value = (list(themes), details)
    if any(detail is None for detail in details.values()):
        raise _Incomplete(value)
    return value


@st.cache_data(ttl=data_version.VERSIONED_CACHE_TTL_SECONDS, show_spinner=False, max_entries=4)
def _published_themes_versioned(identity: tuple, version: str, _settings: Settings):
    data_version.note_miss()
    # An incomplete result on the shared connection is retried once
    # through the factories (a fresh connection, as before); if that is
    # incomplete too it propagates as _Incomplete and is not cached.
    return _shared_then_factories(_settings, _read_published_themes)


def published_themes(settings: Settings):
    """(themes, details) as dashboard._published_theme_stats() returns
    them. Raises when the published list cannot be read."""
    return _load("published_themes", "themes", settings, _published_themes_versioned, _read_published_themes)


def clear_cache() -> None:
    for cached in (_scan_statuses_versioned, _coverage_rows_versioned, _published_themes_versioned):
        cached.clear()

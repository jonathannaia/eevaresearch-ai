"""Today's shared reads, built before anyone asks (launch speed pass,
design/DECISIONS.md 2026-12-19).

Before this, the version-keyed caches (src/ui/data_version.py) filled
only when a visitor asked: the first visitor after every deploy, and the
first after every worker write, read the stores while they waited
(production 2026-12-18: Today 0.8-1.3 s with cache_status=miss, and
almost every launch in the logs was the first render of its process).

Now one background thread per process keeps a GENERATION of Today's
shared reads ready:

  * it starts at boot (serve.py's lifespan) and, as a fallback, on the
    first page run of a process;
  * every POLL_SECONDS it reads the data version (one statement, a few
    milliseconds) on its own connection, and rebuilds the generation
    when the version changed or the generation is REBUILD_AFTER_SECONDS
    old;
  * a generation is complete or it does not exist: every read in it
    succeeded, under the versions read BEFORE the data. A failed or
    partial build stores nothing.

A render uses the generation in exactly two cases (generation_for_render):

  1. "hit": its keys equal the versions this render just read. The data
     is current: the same values the per-group caches would return.
  2. "previous": the versions changed, a rebuild was requested at most
     PREVIOUS_MAX_SECONDS ago, and no build has failed since. The render
     shows the last complete generation WHOLE, including the scan status
     behind "Updated hh:mm", so that line always describes the data on
     the page: it is the time of the scan the page shows, never a newer
     one. The new generation replaces it as soon as it is ready.

In every other case (no generation yet, it failed, it is older than
MAX_AGE_SECONDS, the version read failed, any other backend) the render
returns None and every loader reads exactly as before this module
existed. Nothing here can make a page show data older than its own
"Updated" line, and nothing here is shown when it failed.

Values are stored pickled and unpickled once per rerun, like an
st.cache_data hit, so no two sessions ever share a mutable object.
"""
from __future__ import annotations

import os
import pickle
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Mapping

from src.config.settings import Settings
from src.ui import data_version, rerun_memo

POLL_SECONDS = 15.0
REBUILD_AFTER_SECONDS = 10 * 60.0
# A generation is never served past the old cache TTL, whatever happens.
MAX_AGE_SECONDS = float(data_version.VERSIONED_CACHE_TTL_SECONDS)
# How long a render may show the previous generation while the next one
# builds (a build takes about a second on production data).
PREVIOUS_MAX_SECONDS = 30.0

# Off switch, read at start: EDGE_TODAY_WARMUP_ENABLED=0 (or false/off/no)
# restores the old behaviour exactly (no thread, no generation).
_ENABLED_ENV = "EDGE_TODAY_WARMUP_ENABLED"

# Each kind is one loader's cross-user read, keyed exactly as that
# loader keys its own cache (the data-version group it comes from).
KIND_GROUPS: Mapping[str, str] = {
    "scan_statuses": "scan_status",
    "coverage_rows": "coverage",
    "published_themes": "themes",
    "issuer_bundle": "issuer_stories",
    "recent_editorial_stories": "editorial_stories",
    "source_reads": "radar",
}

MISSING = object()


def enabled() -> bool:
    return os.environ.get(_ENABLED_ENV, "1").strip().lower() not in {"0", "false", "off", "no"}


def _translation_token(settings: Settings) -> str:
    from pathlib import Path

    from src.data_access.translation import translation_service

    return data_version.file_token(translation_service._cache_path(Path(settings.cache_dir)))


def keys_from_versions(versions: Mapping[str, str], translation_token: str) -> dict[str, str] | None:
    """{kind: key}. The issuer key also names the translation cache file
    that reconciliation reads (as story_reads._issuer_version does).
    None when any group is missing (never a partial key set)."""
    try:
        keys = {kind: versions[group] for kind, group in KIND_GROUPS.items()}
    except (KeyError, TypeError):
        return None
    keys["issuer_bundle"] = f"{keys['issuer_bundle']}#{translation_token}"
    return keys


@dataclass(frozen=True)
class Generation:
    keys: Mapping[str, str]
    payloads: Mapping[str, bytes] = field(repr=False)
    built_at: float  # time.monotonic()

    def value(self, kind: str) -> Any:
        return pickle.loads(self.payloads[kind])


class IncompleteBuild(Exception):
    """A read in the build failed or returned a fail-closed partial result."""


def build_generation(settings: Settings, conn) -> Generation:
    """Every kind, read on `conn` through the same functions the loaders
    use on a cache miss. The versions are read first, so each value is
    the same as or newer than its key. Raises on any failure: a build is
    complete or nothing."""
    from src.data_access import backend_factory
    from src.data_access.postgres_state_db import data_version as pg_data_version
    from src.ui import shared_reads, story_reads
    from src.ui.pages import dashboard

    keys = keys_from_versions(pg_data_version.read_versions(conn), _translation_token(settings))
    if keys is None:
        raise IncompleteBuild("version groups missing")
    values: dict[str, Any] = {}
    values["scan_statuses"] = shared_reads._read_scan_statuses(settings, conn)
    values["coverage_rows"] = shared_reads._read_coverage_rows(settings, conn)
    try:
        values["published_themes"] = shared_reads._read_published_themes(settings, conn)
    except shared_reads._Incomplete as incomplete:
        raise IncompleteBuild("theme details") from incomplete
    raw = story_reads._read_issuer_stories(settings, conn)
    values["issuer_bundle"] = (raw, story_reads._reconcile(settings, raw))
    values["recent_editorial_stories"] = story_reads._read_editorial_stories(
        settings, story_reads._editorial_window_start(), conn,
    )
    reads = dashboard._load_source_reads(settings, backend_factory.BorrowedPostgresSourceReads(conn=conn))
    if not dashboard._source_reads_complete(reads):
        raise IncompleteBuild("source reads")
    values["source_reads"] = reads
    payloads = {kind: pickle.dumps(value, protocol=pickle.HIGHEST_PROTOCOL) for kind, value in values.items()}
    return Generation(keys=keys, payloads=payloads, built_at=time.monotonic())


class Warmer:
    """One per process. All state changes happen under `_lock`; a build
    runs outside it on the warmer's own connection (never the render
    connection, so a build never makes a render wait)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._identity: tuple | None = None
        self.current: Generation | None = None
        self.requested_at: float | None = None
        self.failed_at: float | None = None
        self.first_attempt_done = threading.Event()
        self.builds = 0
        self.failures = 0

    # --- lifecycle ---------------------------------------------------------

    def start(self, settings: Settings) -> bool:
        """Starts the thread once per process. False (and nothing starts)
        when disabled or when the backend has no version read."""
        if not enabled() or not data_version.supported(settings):
            return False
        with self._lock:
            if self._thread is not None:
                return True
            self._identity = data_version.identity(settings)
            self._thread = threading.Thread(
                target=self._run, args=(settings,), name="eeva-today-warmup", daemon=True,
            )
            self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def started_for(self, settings: Settings) -> bool:
        return self._thread is not None and self._identity == data_version.identity(settings)

    def _run(self, settings: Settings) -> None:
        preload_pages()
        open_render_connection(settings)
        holder = data_version._SharedConnection()
        try:
            while not self._stop.is_set():
                self.tick(settings, holder)
                self.refresh_side_caches()
                self.first_attempt_done.set()
                self._wake.wait(POLL_SECONDS)
                self._wake.clear()
        finally:
            with holder.lock:
                holder.discard()

    # --- one poll ----------------------------------------------------------

    def tick(self, settings: Settings, holder) -> None:
        """Rebuilds when the generation is missing, out of date or due.
        Never raises: a failure is recorded and the next poll tries again."""
        from src.data_access.postgres_state_db import data_version as pg_data_version

        started = time.monotonic()
        try:
            with holder.lock:
                conn = holder.acquire(settings)
                keys = keys_from_versions(pg_data_version.read_versions(conn), _translation_token(settings))
                current = self.current
                if (
                    current is not None and keys is not None and current.keys == keys
                    and started - current.built_at < REBUILD_AFTER_SECONDS
                ):
                    self._settle_request(started)
                    return
                generation = build_generation(settings, conn)
        except Exception:  # noqa: BLE001 — a failed build caches nothing; pages read as before
            with holder.lock:
                holder.discard()
            with self._lock:
                self.failed_at = time.monotonic()
                self.failures += 1
            # One sanitized line: the event only, never the exception text.
            print("[warmup] Today warm-up build failed; pages read the stores directly.", flush=True)
            return
        with self._lock:
            self.current = generation
            self.builds += 1
        self._settle_request(started)

    def refresh_side_caches(self) -> None:
        """Process caches Today reads outside the generation, refreshed
        before they expire so no render waits on them. Never raises."""
        try:
            from src.data_access.policy_monitor import federal_register_client
            from src.ui.components import policy_developments

            federal_register_client.fetch_candidate_documents(
                per_page=policy_developments._CANDIDATE_FETCH_COUNT,
                max_age_seconds=federal_register_client.FEDERAL_REGISTER_CACHE_TTL_SECONDS - 2 * POLL_SECONDS,
            )
        except Exception:  # noqa: BLE001 — the render fetches it itself, as before
            pass

    def _settle_request(self, started: float) -> None:
        """A request made before this poll began is answered by it."""
        with self._lock:
            if self.requested_at is not None and self.requested_at <= started:
                self.requested_at = None

    def request(self) -> float:
        """Asks for a rebuild now; returns when the oldest open request was made."""
        with self._lock:
            if self.requested_at is None:
                self.requested_at = time.monotonic()
            requested_at = self.requested_at
        self._wake.set()
        return requested_at

    # --- the render side -----------------------------------------------------

    def choose(self, settings: Settings, versions: Mapping[str, str]) -> tuple[Generation, str] | None:
        """(generation, "hit" | "previous") or None; see the module docstring."""
        keys = keys_from_versions(versions, _translation_token(settings))
        now = time.monotonic()
        with self._lock:
            generation = self.current
        if keys is None or generation is None:
            self.request()
            return None
        if now - generation.built_at > MAX_AGE_SECONDS:
            self.request()
            return None
        if generation.keys == keys:
            return generation, "hit"
        requested_at = self.request()
        with self._lock:
            failed_since = self.failed_at is not None and self.failed_at >= requested_at
        if failed_since or now - requested_at > PREVIOUS_MAX_SECONDS:
            return None
        return generation, "previous"


def preload_pages() -> None:
    """Imports every page module, so the first page run of a process
    does not pay for it (about 1.1 s locally, measured 2026-12-19).
    A module that fails to import is left for the page run to report."""
    import importlib
    import pkgutil

    from src.ui import pages

    for module in pkgutil.iter_modules(pages.__path__):
        try:
            importlib.import_module(f"{pages.__name__}.{module.name}")
        except Exception:  # noqa: BLE001 — the page run imports it again and shows its own error
            pass


def open_render_connection(settings: Settings) -> None:
    """Opens the renders' shared read connection (src/ui/data_version.py)
    now, so the first page run does not pay for it (about 140 ms on
    Render). A failure here changes nothing: the first render opens it,
    or falls back, exactly as before."""
    slot = data_version._slot(settings)
    with slot.held() as got:
        if not got:
            return
        try:
            slot.acquire(settings)
        except Exception:  # noqa: BLE001 — the render path retries and falls back on its own
            slot.discard()


# Readiness for a platform health check (serve.py's /healthz): ready once
# the first build was attempted (whatever its outcome) or after
# READY_AFTER_SECONDS, so a database outage can never hold a deploy.
READY_AFTER_SECONDS = 60.0


def ready(started_at: float, now: float | None = None) -> bool:
    if _WARMER._thread is None:
        return True  # disabled or unsupported: nothing to wait for
    now = time.monotonic() if now is None else now
    return _WARMER.first_attempt_done.is_set() or now - started_at >= READY_AFTER_SECONDS


_WARMER = Warmer()


def warmer() -> Warmer:
    return _WARMER


def start(settings: Settings) -> bool:
    return _WARMER.start(settings)


def start_from_page_run(settings: Settings) -> bool:
    """The fallback for `streamlit run app.py` (no lifespan): starts the
    warmer on the first page run of a real server process. Not under
    AppTest or bare script runs, which have no server mode: tests and
    tools never get a background thread they did not ask for."""
    try:
        from streamlit import config

        if getattr(config, "_server_mode", None) is None:
            return False
    except Exception:  # noqa: BLE001
        return False
    if _WARMER._thread is not None:
        return True
    try:
        return _WARMER.start(settings)
    except Exception:  # noqa: BLE001 — never stops a page
        return False


def _in_script_run() -> bool:
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx

        return get_script_run_ctx(suppress_warning=True) is not None
    except Exception:  # noqa: BLE001
        return False


def generation_for_render(settings: Settings) -> Generation | None:
    """The generation this rerun uses for every kind, decided once per
    rerun (so a page never mixes two generations), or None."""
    if not _in_script_run() or not _WARMER.started_for(settings):
        return None

    def _decide() -> Generation | None:
        versions = data_version.versions(settings)
        if not isinstance(versions, dict):
            return None  # version unknown or unsupported: read as before
        chosen = _WARMER.choose(settings, versions)
        if chosen is None:
            return None
        generation, status = chosen
        from src.ui import render_timing

        render_timing.set_cache_status(status)
        return generation

    return rerun_memo.get_or_load(("today_generation", data_version.identity(settings)), _decide)


def served(settings: Settings, kind: str) -> Any:
    """The generation's value for `kind` (a fresh copy), or MISSING."""
    generation = generation_for_render(settings)
    if generation is None:
        return MISSING
    return generation.value(kind)

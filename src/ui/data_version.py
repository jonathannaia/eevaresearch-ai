"""Data-version keys for the dashboard's shared caches (Today speed pass,
design/DECISIONS.md 2026-12-18).

Before this, the shared reads lived behind a 60-second TTL. With little
traffic most visits arrived after the entry had expired, so most Today
loads were cold: every store read again, through a new Postgres
connection each (about 140 ms apiece on Render, before any query).

Now each cached read is keyed on a VERSION of the tables it comes from
(src/data_access/postgres_state_db/data_version.py: one statement, a few
milliseconds). The entry can live long (VERSIONED_CACHE_TTL_SECONDS) and
still refreshes on the first render after any committed write, because
the write changes the version and so the key.

Three answers, never confused with one another:

  * a token (str): the version was read; cache under it;
  * None: the version read FAILED; the caller reads normally and caches
    nothing (fail closed, never a guess that the data is unchanged);
  * UNSUPPORTED: the backend has no version read (JSON, SQLite: local
    and test only); the caller keeps its previous behaviour exactly.

The version is read once per rerun (rerun_memo), before any data it
keys, so a read made afterwards is the same or newer than its key.

The version statement and, on a cache miss, the reads behind it run on
one long-lived connection per process (psycopg_pool is not a
dependency; this is a pool of one). It is autocommit, so every
statement sees the latest committed data and nothing is left idle in a
transaction, and it is used under a lock, one statement sequence at a
time. A connection that fails is closed and dropped, and the next use
opens a new one; a read that fails on it is retried once through the
repository factories, exactly the path that existed before.
"""
from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from typing import Callable, Iterator, TypeVar

import psycopg

from src.config.settings import Settings
from src.ui import rerun_memo

VERSIONED_CACHE_TTL_SECONDS = 15 * 60

# A render never queues long behind another session's use of the shared
# connection: past this wait the version counts as unknown (read
# normally, cache nothing) and a miss reads through the factories.
LOCK_WAIT_SECONDS = 3.0

# Applied to the shared connection only (session-level SET): a statement
# that hangs fails here and its read falls back to the factories.
STATEMENT_TIMEOUT_MS = 10_000

class _Unsupported:
    """The backend has no version read; never equal to any token."""

    def __repr__(self) -> str:
        return "UNSUPPORTED"


UNSUPPORTED = _Unsupported()

T = TypeVar("T")


def identity(settings: Settings) -> tuple[str, str, bool]:
    """Non-secret identity: backend name, cache directory, and whether a
    state DB URL is configured (never its value)."""
    return (
        (getattr(settings, "db_backend", None) or "json").strip().lower(),
        str(getattr(settings, "cache_dir", "")),
        bool(getattr(settings, "state_db_url", None)),
    )


def supported(settings: Settings) -> bool:
    """Postgres with a configured URL: the only backend with a version read."""
    backend, _, has_url = identity(settings)
    return backend == "postgres" and has_url


class _SharedConnection:
    def __init__(self) -> None:
        # Re-entrant: a caller holding the connection may drop it.
        self.lock = threading.RLock()
        self.conn: psycopg.Connection | None = None

    def _open(self, settings: Settings) -> psycopg.Connection:
        from src.data_access import backend_factory

        # The same factory every repository uses: sanitized errors and
        # the once-per-process migration. Then end whatever transaction
        # the migration check left open and switch to autocommit.
        conn = backend_factory._require_postgres_connection(settings)
        try:
            conn.rollback()
            conn.autocommit = True
            conn.execute(f"SET statement_timeout = {int(STATEMENT_TIMEOUT_MS)}")
        except Exception:
            _close_quietly(conn)
            raise
        return conn

    @contextmanager
    def held(self) -> Iterator[bool]:
        """The lock for at most LOCK_WAIT_SECONDS; yields whether it is held."""
        got = self.lock.acquire(timeout=LOCK_WAIT_SECONDS)
        try:
            yield got
        finally:
            if got:
                self.lock.release()

    def acquire(self, settings: Settings) -> psycopg.Connection:
        """Caller holds self.lock."""
        if self.conn is None or self.conn.closed:
            self.conn = self._open(settings)
        return self.conn

    def discard(self) -> None:
        """Caller holds self.lock."""
        conn, self.conn = self.conn, None
        if conn is not None:
            _close_quietly(conn)


_SLOTS: dict[tuple, _SharedConnection] = {}
_SLOTS_LOCK = threading.Lock()


def _slot(settings: Settings) -> _SharedConnection:
    key = identity(settings)
    with _SLOTS_LOCK:
        slot = _SLOTS.get(key)
        if slot is None:
            slot = _SLOTS[key] = _SharedConnection()
        return slot


def _close_quietly(conn) -> None:
    try:
        conn.close()
    except Exception:  # noqa: BLE001 — closing never masks anything
        pass


def reset() -> None:
    """Closes every shared connection (tests, and a process that wants a
    clean slate)."""
    with _SLOTS_LOCK:
        slots = list(_SLOTS.values())
        _SLOTS.clear()
    for slot in slots:
        with slot.lock:
            slot.discard()


def _in_script_run() -> bool:
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx

        return get_script_run_ctx(suppress_warning=True) is not None
    except Exception:  # noqa: BLE001 — no runtime means no cache, never an error
        return False


def _read_all(settings: Settings) -> dict[str, str] | None:
    from src.data_access.postgres_state_db import data_version

    slot = _slot(settings)
    with slot.held() as got:
        if not got:
            return None
        for attempt in range(2):
            try:
                return data_version.read_versions(slot.acquire(settings))
            except Exception:  # noqa: BLE001 — unknown version = no cache, never an error on the page
                slot.discard()
                # One retry on a fresh connection covers a connection the
                # server closed while it sat idle; a second failure is a
                # real one.
                if attempt == 1:
                    return None
    return None


def versions(settings: Settings) -> "dict[str, str] | None | _Unsupported":
    """Every group's token, None when the read failed, or UNSUPPORTED.
    Only inside a running page script: workers, scripts and plain unit
    tests read exactly as before (UNSUPPORTED)."""
    if not supported(settings) or not _in_script_run():
        return UNSUPPORTED
    return rerun_memo.get_or_load(("data_versions", identity(settings)), lambda: _read_and_note(settings))


def _read_and_note(settings: Settings) -> dict[str, str] | None:
    """The version read, recorded on the render's timing line for free:
    "hit" once versions are known (a cached read that then misses calls
    note_miss(), which overrides it), "miss" when the read failed and
    every read below goes to the store."""
    from src.ui import render_timing

    found = _read_all(settings)
    render_timing.set_cache_status("hit" if found is not None else "miss")
    return found


def note_miss() -> None:
    """Called from inside a version-keyed cached function's body, which
    only runs on a miss."""
    from src.ui import render_timing

    render_timing.set_cache_status("miss")


def version_of(settings: Settings, group: str) -> "str | None | _Unsupported":
    """One group's token (see the module docstring for None and
    UNSUPPORTED)."""
    found = versions(settings)
    if found is UNSUPPORTED or found is None:
        return found
    return found.get(group)


def file_token(path: os.PathLike | str) -> str:
    """A key part for a file a cached computation reads: its size and
    modification time, or "absent"."""
    try:
        stat = os.stat(path)
    except FileNotFoundError:
        return "absent"
    except OSError:
        return "unreadable"
    return f"{stat.st_size}:{stat.st_mtime_ns}"


@contextmanager
def borrowed_connection(settings: Settings) -> Iterator[psycopg.Connection | None]:
    """The shared connection for a cache-miss read, held under its lock
    for the block; None when it cannot be opened. The caller must not
    close it. If the block raises, the connection is dropped (a new one
    opens next time) and the exception propagates."""
    if not supported(settings):
        yield None
        return
    slot = _slot(settings)
    with slot.held() as got:
        if not got:
            yield None
            return
        try:
            conn = slot.acquire(settings)
        except Exception:  # noqa: BLE001 — the caller falls back to the factories
            slot.discard()
            conn = None
        try:
            yield conn
        except BaseException:
            slot.discard()
            raise


def read_shared(settings: Settings, on_connection: Callable[[psycopg.Connection], T], fallback: Callable[[], T]) -> T:
    """`on_connection(shared_conn)` when the shared connection is usable;
    otherwise, or if that raised, `fallback()` (the factories path, which
    opens and closes its own connection exactly as before). A fallback
    that raises propagates: the read failed."""
    try:
        with borrowed_connection(settings) as conn:
            if conn is not None:
                return on_connection(conn)
    except Exception:  # noqa: BLE001 — retried once below through the factories
        pass
    return fallback()

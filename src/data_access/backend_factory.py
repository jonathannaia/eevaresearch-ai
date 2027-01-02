"""Durable-State — the one composition seam that decides JSON-backed vs.
SQLite-backed collaborators, based on `Settings.db_backend`. No source
service (a pipeline, a resolver, a UI page) imports `sqlite3` or picks
its own storage here — this module is the single place that does,
matching the existing `container.py` composition-root pattern exactly
(its own docstring: "Phase 2 swaps in real implementations here only,
without touching any page or component code").

**Phase 2A** wired only `get_signal_repository()` into the running app
(via `container.py`). **Phase 2B** additionally wires the standalone,
already-network-free application-facing paths: Radar Inbox's display
read path (`radar_inbox._build_items`), human
review decisions (`review_actions.record_review_decision`), and
identifier-cache reads used for readiness/company resolution
(`edgar_service.get_edgar_companies`, `dart/radar_service.
get_radar_companies`) — each via an **additive, optional `settings`
parameter** that preserves every existing caller/test exactly when
omitted.

**Deliberately NOT wired this phase, and why**: `run_pipeline()`/
`process_single_candidate()` in all three pipelines
(`edgar_pipeline.py`, `radar_pipeline.py`, `edinet_pipeline.py`) call
`candidate_store.upsert_new_candidates()`/`update_candidate()` from
*inside* the same function bodies that make live network calls
(`document_service`, translation, `scan_service.scan()` itself) — there
is no already-separated persistence-only seam within those functions to
swap without restructuring live, already-production-validated control
flow (these exact pipelines processed real AMD/Marvell/SK Hynix/
Trio-Tech/Rocket Lab filings earlier this session). Candidate
persistence *during a scan or a "Process" action* therefore remains
JSON-only regardless of `EDGE_DB_BACKEND` — a deliberate, documented
limitation, not an oversight (see design/DECISIONS.md). EDINET's
identifier cache has no equivalent read function to wire at all: its
five tracked companies' identifiers are hardcoded directly in
`tracked_companies.py`, never resolved from a runtime cache (confirmed
by that module's own docstring) — not a gap, genuinely not applicable.
`candidate_backfill.py` is out of scope too — a separate, already-
executed, one-off production tool with its own bespoke atomic
multi-file rollback transaction, not an ongoing pipeline path.

"json" (the default, whenever `EDGE_DB_BACKEND` is unset/blank/
unrecognized) always returns exactly today's existing collaborators,
completely unchanged. "sqlite" requires an explicit, non-empty
`EDGE_STATE_DB_PATH` — selecting sqlite without one raises
`BackendConfigurationError` rather than silently falling back to JSON.

Durable-State Phase 4B adds "postgres" alongside "sqlite" — an
isolated, independently-implemented backend (`src/data_access/
postgres_state_db/`, no shared code with `state_db/`, per that phase's
explicit no-dialect-abstraction constraint) requiring an explicit,
non-empty `EDGE_STATE_DB_URL`; selecting postgres without one raises
the same `BackendConfigurationError`, never a silent JSON fallback. Local-
test-only this phase (see design/DECISIONS.md's Phase 4B-0/4B-1
records) — no real service entry point selects it; it is reachable only
through direct calls to this module's own factory functions, exactly
matching how "sqlite" itself was introduced in Phase 2A before later,
separate phases wired it into specific call sites. Unlike the sqlite
path, a postgres connection-establishment failure is deliberately
reported as `BackendConfigurationError` with only the underlying
exception's class name — never `str(exc)`, the DSN, host, port,
database, role, user, or password — since a real network connection
error can embed exactly that information in its message text, unlike a
local SQLite file-path error."""
from __future__ import annotations

import json
import logging
import sqlite3
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, Sequence

import psycopg
from psycopg.conninfo import conninfo_to_dict

from src.config.settings import Settings
from src.data_access import comparison_store
from src.data_access import research_store
from src.data_access import theme_matching_store
from src.data_access import theme_store
from src.data_access.comparison_store import ComparisonRecord
from src.data_access.dart import candidate_store
from src.data_access.dart import corp_code_resolver
from src.data_access.dart import scan_service as dart_scan_service
from src.data_access.edgar import cik_resolver
from src.data_access.edgar import edgar_pipeline
from src.data_access.edgar import scan_service as edgar_scan_service
from src.data_access.edinet import edinet_pipeline
from src.data_access.edinet import scan_service as edinet_scan_service
from src.data_access.interfaces import SignalRepository
from src.data_access.live.radar_signal_repository import RadarSignalRepository
from src.data_access.postgres_state_db import candidate_repository as postgres_candidates
from src.data_access.postgres_state_db import comparison_repository as postgres_comparisons
from src.data_access.postgres_state_db import connection as postgres_state_db_connection
from src.data_access.postgres_state_db import filing_event_repository as postgres_filing_events
from src.data_access.postgres_state_db import identifier_repository as postgres_identifiers
from src.data_access.postgres_state_db import research_repository as postgres_research
from src.data_access.postgres_state_db import theme_matching_repository as postgres_theme_matching
from src.data_access.postgres_state_db import theme_repository as postgres_themes
from src.data_access.postgres_state_db import feedback_repository as postgres_feedback
from src.data_access.postgres_state_db import account_entitlement_repository as postgres_entitlements
from src.data_access.postgres_state_db import user_account_repository as postgres_user_accounts
from src.data_access.postgres_state_db import user_preferences_repository as postgres_user_preferences
from src.data_access.postgres_state_db import agent_repository as postgres_agent_store
from src.data_access.postgres_state_db import scan_status_repository as postgres_scan_status
from src.data_access.postgres_state_db import coverage_status_repository as postgres_coverage_status
from src.data_access.postgres_state_db import edgar_publication_control_repository as postgres_edgar_publication_control
from src.data_access.postgres_state_db import six_k_classification_repository as postgres_six_k_classification
from src.data_access.postgres_state_db import schema as postgres_schema
from src.data_access.postgres_state_db.identifier_repository import (
    ResolvedIdentifierRecord as PostgresResolvedIdentifierRecord,
)
from src.data_access.postgres_state_db.scan_status_repository import ProviderScanStatus as PostgresProviderScanStatus
from src.data_access.postgres_state_db.signal_repository import PostgresSignalRepository
from src.data_access.state_db import candidate_repository as sqlite_candidates
from src.data_access.state_db import comparison_repository as sqlite_comparisons
from src.data_access.state_db import connection as state_db_connection
from src.data_access.state_db import filing_event_repository as sqlite_filing_events
from src.data_access.state_db import identifier_repository as sqlite_identifiers
from src.data_access.state_db import research_repository as sqlite_research
from src.data_access.state_db import theme_matching_repository as sqlite_theme_matching
from src.data_access.state_db import theme_repository as sqlite_themes
from src.data_access.state_db import feedback_repository as sqlite_feedback
from src.data_access.state_db import account_entitlement_repository as sqlite_entitlements
from src.data_access.state_db import user_account_repository as sqlite_user_accounts
from src.data_access.state_db import user_preferences_repository as sqlite_user_preferences
from src.data_access.state_db import agent_repository as sqlite_agent_store
from src.data_access.state_db import scan_status_repository as sqlite_scan_status
from src.data_access.state_db import coverage_status_repository as sqlite_coverage_status
from src.data_access.state_db import edgar_publication_control_repository as sqlite_edgar_publication_control
from src.data_access.state_db import six_k_classification_repository as sqlite_six_k_classification
from src.data_access.state_db import schema as state_db_schema
from src.data_access.state_db.identifier_repository import ResolvedIdentifierRecord
from src.data_access.state_db.scan_status_repository import ProviderScanStatus
from src.data_access.state_db.coverage_status_repository import CoverageEvent, InstrumentLaneCoverage
from src.data_access.state_db.signal_repository import SqliteSignalRepository
from src.models.models import CandidateSignal, FilingEvent
from src.logic.research_case_validation import ResearchCaseBundle
from src.models.research_case import DependencyAssertion, RelationshipAssertion, ResearchCase, ResearchEvidenceItem
from src.models.theme_matching import ResearchCaseThemeMatch, ThemeMatchingScope, ThemeMatchReviewDecision
from src.models.theme_research import (
    ResearchTheme,
    ThemeCompanyMapEntry,
    ThemeEvidenceItem,
    ThemeResearchNote,
    ThemeVisibility,
)
from src.models.feedback_submission import (
    FeedbackPrimaryInterest,
    FeedbackRole,
    FeedbackSubmission,
    FeedbackTrackingWorkflow,
)
from src.models.account_access import (
    AccessEvent,
    AccessRequest,
    AccessStatus,
    AccessTier,
    AccountEntitlement,
    EntitlementConflictError,
)
from src.models.user_account import UserAccount
from src.models.user_preferences import UserPreferences, is_theme_preference
from src.models.agent_records import (
    AgentAuditRow,
    AgentControl,
    AgentDecisionRow,
    AgentJob,
    AgentPacket,
    AgentRun,
    DecisionListRow,
)

_CANDIDATE_FILENAME_BY_SOURCE = {
    "OpenDART / DART": "dart_candidates.json",
    "SEC EDGAR": edgar_pipeline.CANDIDATE_STORE_FILENAME,
    "EDINET": edinet_pipeline.CANDIDATE_STORE_FILENAME,
}
_FILING_EVENTS_LOADER_BY_SOURCE = {
    "OpenDART / DART": dart_scan_service.load_filing_events,
    "SEC EDGAR": edgar_scan_service.load_filing_events,
    "EDINET": edinet_scan_service.load_filing_events,
}


class BackendConfigurationError(Exception):
    """Raised when db_backend="sqlite" is explicitly selected but the
    configuration needed to use it is missing or invalid — never a
    silent fallback to JSON. Raised before any database is opened."""


class AgentSchedulingRequiresDurableBackend(BackendConfigurationError):
    """The agent scheduler asked the JSON backend for something only a
    durable backend can answer.

    The JSON candidate store keeps no row-creation timestamp, which is
    the scheduler's ordering key. Returning an empty mapping would be
    worse than failing: every candidate would sort as equally old, the
    oldest-first guarantee would silently become candidate_id order, and
    nothing in the logs would say so. A run that cannot order its backlog
    correctly must stop, not guess."""


# --- Postgres schema-migration guard (performance Phase 1) -----------------
#
# Before this guard, `_require_postgres_connection` ran
# `postgres_schema.migrate(conn)` on EVERY call, and every repository
# factory in this module calls that helper. A single cold Radar Inbox
# render constructs roughly a dozen repositories, so it paid roughly a
# dozen migration checks — each one a `CREATE TABLE IF NOT EXISTS` DDL
# plus two queries (see postgres_state_db/schema.py's migrate()), i.e.
# three extra network round trips per connection against a database
# holding a few hundred rows. A read-only production diagnosis measured
# ~196-270ms per repository construction with CPU idle at ~20%, which is
# the signature of per-connection round-trip overhead rather than query
# work.
#
# This guard runs the migration at most once per process per database
# identity. It deliberately does NOT reduce the number of connections
# opened — connection creation, close semantics, query behavior and
# every public API are untouched. It removes repeated migration checks
# only.
#
# Scope note: SQLite is deliberately left unchanged. Its migrate() costs
# no network round trip, so there is nothing to win, and tests routinely
# delete and recreate a SQLite database at the same tmp path within one
# process — a path-keyed guard there could skip a migration a recreated
# file genuinely needs.
_MIGRATION_LOCK = threading.Lock()
_MIGRATED_POSTGRES_IDENTITIES: set[tuple] = set()
_MIGRATION_ORDINALS: dict[tuple, int] = {}

# The ONLY libpq connection parameters that take part in a database
# identity. `user` and `password` — and every other field — are
# deliberately excluded, so the identity tuple can never carry
# credential material. `options` IS included because it is where a
# libpq `-c search_path=...` lives: the Postgres test harness gives each
# isolated test schema its own uuid-named search_path, and without this
# key one isolated schema could wrongly skip a migration another schema
# already performed.
_NONSECRET_CONNINFO_KEYS = ("host", "hostaddr", "port", "dbname", "options")

_LOGGER_HANDLER_MARKER = "_eeva_backend_factory_owned"
_LOGGER = logging.getLogger("eeva.backend_factory")


def _ensure_logger_configured() -> None:
    """Idempotently attach exactly one handler this module owns.

    The project configures no logging anywhere (no `logging.basicConfig`,
    no handlers on the root logger), so an INFO record emitted here would
    otherwise be dropped entirely. This deliberately does NOT call
    `logging.basicConfig` and never touches the root logger — it
    configures only this module's own named logger, with
    `propagate=False` so nothing is duplicated into a root handler a host
    application may add later.

    Ownership is tracked with a private attribute marker rather than a
    bare `if not _LOGGER.handlers`, so a handler attached by someone else
    never suppresses ours and repeated calls (module reload, repeated
    initialization) never stack duplicates.

    The handler writes to `sys.stderr`, which is line-buffered, so each
    record reaches the hosting platform's log stream as it is emitted.
    That is the specific reason a logger is used here rather than
    `print()`: stdout is block-buffered when it is not a TTY, so printed
    diagnostics are held until the process exits."""
    for handler in _LOGGER.handlers:
        if getattr(handler, _LOGGER_HANDLER_MARKER, False):
            return
    handler = logging.StreamHandler(sys.stderr)
    setattr(handler, _LOGGER_HANDLER_MARKER, True)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    _LOGGER.addHandler(handler)
    _LOGGER.setLevel(logging.INFO)
    _LOGGER.propagate = False


def _postgres_identity(dsn: str) -> tuple | None:
    """A non-secret, in-memory-only identity for the database a DSN
    points at. Returns None when the DSN cannot be parsed, which the
    caller treats as "identity unknown — migrate unconditionally", so a
    malformed DSN keeps exactly its pre-guard behavior instead of raising
    a new kind of error here.

    Missing keys are preserved as explicit `None` tuple entries rather
    than dropped or normalized, so two DSNs that genuinely differ in
    which parameters they set never collapse to the same identity.

    The returned tuple is used only as an in-process dictionary/set key.
    It is never logged, serialized, persisted, returned to a caller, or
    included in an exception message."""
    try:
        parsed = conninfo_to_dict(dsn)
    except Exception:  # noqa: BLE001 — unparseable DSN: fall back to always migrating
        return None
    return tuple((key, parsed.get(key)) for key in _NONSECRET_CONNINFO_KEYS)


def _migrate_postgres_once(conn: psycopg.Connection, identity: tuple | None) -> None:
    """Runs `postgres_schema.migrate(conn)` at most once per process per
    identity. Never swallows or caches a failure: the identity is
    recorded ONLY after migrate() returns normally, so a migration that
    raises propagates unchanged and the next call retries from scratch.

    An unknown identity (None) always migrates — the safe direction.

    The fast path is an unsynchronized set membership test; the lock is
    taken only on a miss and is held across migrate() so concurrent first
    use performs exactly one migration rather than one per thread."""
    if identity is None:
        postgres_schema.migrate(conn)
        return

    if identity in _MIGRATED_POSTGRES_IDENTITIES:
        return

    with _MIGRATION_LOCK:
        if identity in _MIGRATED_POSTGRES_IDENTITIES:
            return
        ordinal = _MIGRATION_ORDINALS.setdefault(identity, len(_MIGRATION_ORDINALS) + 1)
        _ensure_logger_configured()
        _LOGGER.info("schema_migration outcome=attempted db_ordinal=%d", ordinal)
        started_at = time.monotonic()
        postgres_schema.migrate(conn)
        _MIGRATED_POSTGRES_IDENTITIES.add(identity)
        _LOGGER.info(
            "schema_migration outcome=completed db_ordinal=%d elapsed_ms=%.1f "
            "identities_migrated_this_process=%d",
            ordinal,
            (time.monotonic() - started_at) * 1000,
            len(_MIGRATED_POSTGRES_IDENTITIES),
        )


def _normalized_backend(settings: Settings) -> str:
    return (settings.db_backend or "json").strip().lower()


def _require_sqlite_connection(settings: Settings) -> sqlite3.Connection:
    path_value = settings.state_db_path
    if not path_value or not str(path_value).strip():
        raise BackendConfigurationError(
            "EDGE_DB_BACKEND=sqlite requires an explicit, non-empty EDGE_STATE_DB_PATH — "
            "none was configured. Refusing to silently use the JSON backend instead."
        )
    conn = state_db_connection.connect(Path(path_value))
    state_db_schema.migrate(conn)
    return conn


def _require_postgres_connection(settings: Settings) -> psycopg.Connection:
    """Durable-State Phase 4B. Same fail-closed discipline as
    _require_sqlite_connection above — an explicit, non-empty
    `EDGE_STATE_DB_URL` is required, and a missing one raises before any
    connection is attempted. A genuine connection-establishment failure
    is caught and re-raised with only the exception's class name (see
    this module's own docstring for why) — never str(exc), which for a
    real network driver can embed host/port/dbname/user.

    Performance Phase 1: the schema migration is now run at most once per
    process per database identity (see _migrate_postgres_once above). A
    connection is still opened on every call, exactly as before — nothing
    about connection creation, close semantics, or the returned object
    changes. The identity is derived only AFTER a successful connect, so
    every error path above is reached in the same order and raises the
    same exception type with the same sanitized message as it did before
    this guard existed."""
    dsn = settings.state_db_url
    if not dsn or not str(dsn).strip():
        raise BackendConfigurationError(
            "EDGE_DB_BACKEND=postgres requires an explicit, non-empty EDGE_STATE_DB_URL — "
            "none was configured. Refusing to silently use the JSON backend instead."
        )
    try:
        conn = postgres_state_db_connection.connect(dsn)
    except psycopg.Error as exc:
        raise BackendConfigurationError(
            f"EDGE_DB_BACKEND=postgres connection attempt failed ({type(exc).__name__}). "
            "No connection information is included in this message."
        ) from None
    _migrate_postgres_once(conn, _postgres_identity(dsn))
    return conn


# --- Signal repository — the one factory actually wired into container.py ---

def get_signal_repository(settings: Settings) -> SignalRepository:
    backend = _normalized_backend(settings)
    if backend == "sqlite":
        return SqliteSignalRepository(_require_sqlite_connection(settings))
    if backend == "postgres":
        return PostgresSignalRepository(_require_postgres_connection(settings))
    return RadarSignalRepository(settings)


# --- Candidate repository — factory exists and is tested; not yet wired into any pipeline ---

@dataclass(frozen=True)
class UpdateOutcome:
    status: str  # "updated" | "conflict" | "not_found" — see each adapter's own docstring
    current: CandidateSignal | None


class CandidateRepositoryProtocol(Protocol):
    def load_candidates(self) -> dict[str, CandidateSignal]: ...
    def get_candidate(self, candidate_id: str) -> CandidateSignal | None: ...
    def get_candidate_version(self, candidate_id: str) -> int | None: ...
    def load_candidate_created_at(self) -> dict[str, str]: ...
    def upsert_new_candidates(self, new_candidates: list[CandidateSignal]) -> dict[str, CandidateSignal]: ...
    def update_candidate(self, candidate: CandidateSignal, expected_version: int | None = None) -> UpdateOutcome: ...
    # Durable-State Phase 4M-2 (Stage 0) — see CandidatePersistence's own
    # copy of this method in src/data_access/dart/candidate_store.py for
    # the full contract; declared identically here so this Protocol's own
    # structural shape stays a superset of that one.
    def upsert_filing_events_only(self, filings: list[FilingEvent]) -> None: ...


@dataclass(frozen=True)
class JsonCandidateRepository:
    """Wraps candidate_store.py exactly as-is — no new write path, no
    format change. update_candidate() always succeeds (JSON has no
    optimistic-concurrency concept — see candidate_store.update_candidate's
    own docstring on why that's an accepted, documented pilot-scale
    assumption); `expected_version` is accepted for Protocol compatibility
    and ignored, matching that real behavior honestly rather than faking
    a lock JSON doesn't have."""

    cache_dir: Path
    filename: str

    def load_candidates(self) -> dict[str, CandidateSignal]:
        return candidate_store.load_candidates(self.cache_dir, self.filename)

    def get_candidate(self, candidate_id: str) -> CandidateSignal | None:
        return self.load_candidates().get(candidate_id)

    def load_candidate_created_at(self) -> dict[str, str]:
        raise AgentSchedulingRequiresDurableBackend(
            "agent scheduling requires the durable PostgreSQL backend and cannot use the JSON backend: "
            "the JSON candidate store keeps no candidates.created_at, which is the scheduler's ordering key"
        )

    def get_candidate_version(self, candidate_id: str) -> int | None:
        # JSON has no version concept at all — always None, honestly,
        # rather than faking a number update_candidate() below ignores
        # anyway (see this class's own docstring).
        return None

    def upsert_new_candidates(self, new_candidates: list[CandidateSignal]) -> dict[str, CandidateSignal]:
        return candidate_store.upsert_new_candidates(self.cache_dir, new_candidates, self.filename)

    def update_candidate(self, candidate: CandidateSignal, expected_version: int | None = None) -> UpdateOutcome:
        candidate_store.update_candidate(self.cache_dir, candidate, self.filename)
        return UpdateOutcome(status="updated", current=candidate)

    def upsert_filing_events_only(self, filings: list[FilingEvent]) -> None:
        # No-op: scan_service.scan() (for every source) already writes
        # every scanned FilingEvent into its own on-disk JSON cache
        # unconditionally, matched or not, before this method could ever
        # be called — the JSON backend has no equivalent gap to close.
        return None


@dataclass(frozen=True)
class SqliteCandidateRepository:
    """`update_candidate`'s `expected_version` is a real optimistic-lock
    check when the caller supplies one obtained from its own earlier
    `get_candidate`/`get_candidate_version` call — a mismatch at write
    time means someone else changed the row in between, and the write is
    rejected (see UpdateOutcome). Left as `None` (the default), this
    class re-reads the current version immediately before writing —
    convenient for a caller that only wants "write, don't care about
    races" (matches Phase 2A's original scope), but that path provides
    *no* actual conflict protection, since the version it compares
    against is fetched fresh rather than carried from an earlier read.
    `review_actions.record_review_decision` (Phase 2B) always supplies
    an explicit `expected_version` for exactly this reason."""

    conn: sqlite3.Connection
    source: str

    def load_candidates(self) -> dict[str, CandidateSignal]:
        return sqlite_candidates.load_candidates(self.conn, self.source)

    def get_candidate(self, candidate_id: str) -> CandidateSignal | None:
        return sqlite_candidates.get_candidate(self.conn, candidate_id)

    def get_candidate_version(self, candidate_id: str) -> int | None:
        return sqlite_candidates.get_candidate_version(self.conn, candidate_id)

    def load_candidate_created_at(self) -> dict[str, str]:
        return sqlite_candidates.load_candidate_created_at(self.conn, self.source)

    def upsert_new_candidates(self, new_candidates: list[CandidateSignal]) -> dict[str, CandidateSignal]:
        return sqlite_candidates.upsert_new_candidates(self.conn, self.source, new_candidates)

    def update_candidate(self, candidate: CandidateSignal, expected_version: int | None = None) -> UpdateOutcome:
        if expected_version is None:
            expected_version = sqlite_candidates.get_candidate_version(self.conn, candidate.id) or 1
        outcome = sqlite_candidates.update_candidate(self.conn, candidate, expected_version)
        return UpdateOutcome(status=outcome.status, current=outcome.current)

    def upsert_filing_events_only(self, filings: list[FilingEvent]) -> None:
        for filing in filings:
            sqlite_filing_events.upsert_filing_event(self.conn, filing)


@dataclass(frozen=True)
class PostgresCandidateRepository:
    """Durable-State Phase 4B — the isolated Postgres counterpart to
    SqliteCandidateRepository above, same `expected_version` re-read
    convenience/no-real-conflict-protection caveat when omitted, backed
    by src/data_access/postgres_state_db/candidate_repository.py instead
    of the SQLite module. Local-test-only this phase; never constructed
    by any real service entry point (see this module's own docstring)."""

    conn: psycopg.Connection
    source: str

    def load_candidates(self) -> dict[str, CandidateSignal]:
        return postgres_candidates.load_candidates(self.conn, self.source)

    def get_candidate(self, candidate_id: str) -> CandidateSignal | None:
        return postgres_candidates.get_candidate(self.conn, candidate_id)

    def get_candidate_version(self, candidate_id: str) -> int | None:
        return postgres_candidates.get_candidate_version(self.conn, candidate_id)

    def load_candidate_created_at(self) -> dict[str, str]:
        return postgres_candidates.load_candidate_created_at(self.conn, self.source)

    def upsert_new_candidates(self, new_candidates: list[CandidateSignal]) -> dict[str, CandidateSignal]:
        return postgres_candidates.upsert_new_candidates(self.conn, self.source, new_candidates)

    def update_candidate(self, candidate: CandidateSignal, expected_version: int | None = None) -> UpdateOutcome:
        if expected_version is None:
            expected_version = postgres_candidates.get_candidate_version(self.conn, candidate.id) or 1
        outcome = postgres_candidates.update_candidate(self.conn, candidate, expected_version)
        return UpdateOutcome(status=outcome.status, current=outcome.current)

    def upsert_filing_events_only(self, filings: list[FilingEvent]) -> None:
        for filing in filings:
            postgres_filing_events.upsert_filing_event(self.conn, filing)


def get_candidate_repository(settings: Settings, source: str) -> CandidateRepositoryProtocol:
    """`source` is one of "OpenDART / DART" / "SEC EDGAR" / "EDINET" —
    the same source_name strings used throughout this codebase."""
    backend = _normalized_backend(settings)
    if backend == "sqlite":
        return SqliteCandidateRepository(conn=_require_sqlite_connection(settings), source=source)
    if backend == "postgres":
        return PostgresCandidateRepository(conn=_require_postgres_connection(settings), source=source)
    return JsonCandidateRepository(cache_dir=settings.cache_dir, filename=_CANDIDATE_FILENAME_BY_SOURCE[source])


_SOURCE_BY_CANDIDATE_FILENAME = {filename: source for source, filename in _CANDIDATE_FILENAME_BY_SOURCE.items()}


def source_for_candidate_filename(filename: str) -> str:
    """Reverse lookup for callers (review_actions.py) that only have the
    JSON filename on hand — the same routing-by-id-prefix convention
    radar_inbox.py already uses to pick that filename in the first
    place."""
    return _SOURCE_BY_CANDIDATE_FILENAME[filename]


# --- Filing-event repository — read-only in both backends (see module docstring) ---
#
# Neither backend exposes a standalone, non-network "write one filing
# event" path in production: the JSON stores only ever write inside
# scan_service.scan() (a live-network-calling function, correctly out of
# scope this phase); the SQLite store's own upsert_filing_event() exists
# but has no real caller yet either (see candidate_repository above for
# the same "factory exists, not yet wired" posture). This adapter is
# read-only for both, matching what's actually safe/legitimate to expose
# without a scan.

class FilingEventRepositoryProtocol(Protocol):
    def load_filing_events(self) -> tuple[FilingEvent, ...]: ...
    def exists(self, corp_code: str, rcept_no: str) -> bool: ...


@dataclass(frozen=True)
class JsonFilingEventRepository:
    cache_dir: Path
    source: str

    def load_filing_events(self) -> tuple[FilingEvent, ...]:
        loader = _FILING_EVENTS_LOADER_BY_SOURCE[self.source]
        return loader(self.cache_dir)

    def exists(self, corp_code: str, rcept_no: str) -> bool:
        return any(f.corp_code == corp_code and f.rcept_no == rcept_no for f in self.load_filing_events())


@dataclass(frozen=True)
class SqliteFilingEventRepository:
    conn: sqlite3.Connection
    source: str

    def load_filing_events(self) -> tuple[FilingEvent, ...]:
        return sqlite_filing_events.load_filing_events(self.conn, self.source)

    def exists(self, corp_code: str, rcept_no: str) -> bool:
        return sqlite_filing_events.filing_event_exists(self.conn, self.source, corp_code, rcept_no)


@dataclass(frozen=True)
class PostgresFilingEventRepository:
    """Durable-State Phase 4B — the isolated Postgres counterpart to
    SqliteFilingEventRepository above. Read-only in the same sense as
    the SQLite/JSON adapters (see this section's own header comment
    above SqliteFilingEventRepository) — no standalone, non-network
    write path exists in production for any backend this phase."""

    conn: psycopg.Connection
    source: str

    def load_filing_events(self) -> tuple[FilingEvent, ...]:
        return postgres_filing_events.load_filing_events(self.conn, self.source)

    def exists(self, corp_code: str, rcept_no: str) -> bool:
        return postgres_filing_events.filing_event_exists(self.conn, self.source, corp_code, rcept_no)


def get_filing_event_repository(settings: Settings, source: str) -> FilingEventRepositoryProtocol:
    backend = _normalized_backend(settings)
    if backend == "sqlite":
        return SqliteFilingEventRepository(conn=_require_sqlite_connection(settings), source=source)
    if backend == "postgres":
        return PostgresFilingEventRepository(conn=_require_postgres_connection(settings), source=source)
    return JsonFilingEventRepository(cache_dir=settings.cache_dir, source=source)


# --- Render-scoped source-read bundle (Performance Phase 2H) ---
#
# The Dashboard's _load_source_reads() needs a filing AND a candidate
# repository for each of three sources. Going through the two factories
# above six times opens six Postgres connections per render: production
# measured that at 996.3ms median, 89.5% of the whole source-read cost,
# against 95.8ms of actual query work.
#
# This bundle exists so ONE render can own ONE connection. It is
# deliberately NOT a pool, cache, singleton, global or thread-local:
# nothing here is module state, nothing outlives the call that opened
# it, and a second call opens a second, unrelated connection. The
# public factories above are untouched, so no existing caller changes.
#
# Only the Postgres branch shares anything. SQLite keeps going through
# its own factory per repository, which keeps its per-connection
# migrate() exactly as often as today (see _require_sqlite_connection's
# note above for why that must not be collapsed), and the
# connectionless backends never acquire anything at all.

class SourceReadRepositories(Protocol):
    def filing_repository(self, source: str) -> FilingEventRepositoryProtocol: ...
    def candidate_repository(self, source: str) -> CandidateRepositoryProtocol: ...
    def rollback(self) -> None: ...
    def close(self) -> None: ...


@dataclass(frozen=True)
class FactoryBackedSourceReads:
    """SQLite and the connectionless backends: every repository comes
    from the public factory exactly as it does today, so connection and
    migration behavior are bit-for-bit unchanged. rollback() and close()
    are no-ops because this bundle owns nothing — the same posture
    JsonUserPreferencesRepository.close() already takes."""

    settings: Settings

    def filing_repository(self, source: str) -> FilingEventRepositoryProtocol:
        return get_filing_event_repository(self.settings, source)

    def candidate_repository(self, source: str) -> CandidateRepositoryProtocol:
        return get_candidate_repository(self.settings, source)

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        return None


@dataclass(frozen=True)
class PostgresSourceReads:
    """One explicitly owned Postgres connection, shared by all six
    repository uses of one _load_source_reads() call.

    Sharing is safe because both read paths are pure reads over this
    connection — neither commits, rolls back, changes autocommit or
    isolation, replaces the row factory, or manages a cursor — and
    because candidate_repository.load_candidates() ALREADY runs its own
    query plus filing_event_repository.load_filing_events() on a single
    connection, so two modules' reads sharing one connection is the
    established pattern here, not a new one.

    What sharing does change is failure blast radius, and that is why
    rollback() exists. Psycopg connections are autocommit=False, so a
    real database error aborts the open transaction and every later
    statement on that connection fails until it is rolled back. Six
    independent connections used to make that impossible; one shared
    connection makes it the default. The caller must roll back after a
    failed source so the next source still loads."""

    conn: psycopg.Connection
    source_of_failure: BaseException | None = None

    def filing_repository(self, source: str) -> FilingEventRepositoryProtocol:
        self._require_connection()
        return PostgresFilingEventRepository(conn=self.conn, source=source)

    def candidate_repository(self, source: str) -> CandidateRepositoryProtocol:
        self._require_connection()
        return PostgresCandidateRepository(conn=self.conn, source=source)

    def _require_connection(self) -> None:
        """Re-raises an acquisition failure at the point the old code
        raised it — inside the caller's own per-source try block, so an
        unreachable database still degrades each source to empty
        collections rather than escaping _load_source_reads()."""
        if self.source_of_failure is not None:
            raise self.source_of_failure

    def rollback(self) -> None:
        """Returns the shared connection to a usable state after a
        failed source. Guarded: a rollback that itself fails must never
        replace or mask the source failure the caller is already
        handling, and must never fail the render."""
        if self.source_of_failure is not None:
            return
        try:
            self.conn.rollback()
        except Exception:  # noqa: BLE001 — never mask the failure being handled
            return

    def close(self) -> None:
        """Deterministic, idempotent and guarded. psycopg's own close()
        returns early when the connection is already closed, so a second
        call is free; the guard covers a close that raises, which must
        not mask the fail-closed result the caller already computed."""
        if self.source_of_failure is not None:
            return
        try:
            self.conn.close()
        except Exception:  # noqa: BLE001 — cleanup never changes the page
            return


@dataclass(frozen=True)
class BorrowedPostgresSourceReads(PostgresSourceReads):
    """The same bundle around a connection the CALLER owns and keeps
    open (Today speed pass: the dashboard's shared, autocommit read
    connection, src/ui/data_version.py). close() leaves it open; on an
    autocommit connection rollback() has nothing to undo and stays the
    guarded no-op it is when a statement fails."""

    def close(self) -> None:
        return None


def open_source_read_repositories(settings: Settings) -> SourceReadRepositories:
    """Opens one render's source-read repositories.

    The caller OWNS the result and must close() it in a finally block.

    Never raises. An acquisition failure is carried into the bundle and
    re-raised from its repository accessors instead, which is where the
    old code raised it too: _load_source_reads() wraps each source's
    repository construction in its own try/except, so a database that
    cannot be reached degrades every source to empty collections and the
    Dashboard still renders. Raising here would instead take the whole
    page down — a behavior change this optimization must not make."""
    if _normalized_backend(settings) != "postgres":
        return FactoryBackedSourceReads(settings=settings)
    try:
        conn = _require_postgres_connection(settings)
    except Exception as exc:  # noqa: BLE001 — deferred, not swallowed (see docstring)
        return PostgresSourceReads(conn=None, source_of_failure=exc)
    return PostgresSourceReads(conn=conn)


# --- Identifier repository — read-only in both backends, same reasoning as filing events ---
#
# resolve_and_cache() (both EDGAR's and DART's) bundles writing inside a
# live-network-calling function too — out of scope this phase. Read-only
# here for the same honesty-over-convenience reason as filing events.

class IdentifierRepositoryProtocol(Protocol):
    def load_identifiers(self) -> dict[str, ResolvedIdentifierRecord]: ...
    def get_identifier(self, lookup_key: str) -> ResolvedIdentifierRecord | None: ...


@dataclass(frozen=True)
class JsonIdentifierRepository:
    cache_dir: Path
    source: str  # "SEC EDGAR" | "OpenDART / DART"

    def load_identifiers(self) -> dict[str, ResolvedIdentifierRecord]:
        if self.source == "SEC EDGAR":
            cached = cik_resolver.load_cached_ciks(self.cache_dir)
            return {
                ticker: ResolvedIdentifierRecord(
                    identifier=r.cik, display_name=r.company_name,
                    resolution_method=r.source, retrieved_at=r.retrieved_at,
                )
                for ticker, r in cached.items()
            }
        cached = corp_code_resolver.load_cached_corp_codes(self.cache_dir)
        return {
            krx: ResolvedIdentifierRecord(
                identifier=r.corp_code, display_name=r.corp_name,
                resolution_method=r.source, retrieved_at=r.retrieved_at,
            )
            for krx, r in cached.items()
        }

    def get_identifier(self, lookup_key: str) -> ResolvedIdentifierRecord | None:
        return self.load_identifiers().get(lookup_key)


@dataclass(frozen=True)
class SqliteIdentifierRepository:
    conn: sqlite3.Connection
    source: str

    def load_identifiers(self) -> dict[str, ResolvedIdentifierRecord]:
        return sqlite_identifiers.load_resolved_identifiers(self.conn, self.source)

    def get_identifier(self, lookup_key: str) -> ResolvedIdentifierRecord | None:
        return sqlite_identifiers.get_resolved_identifier(self.conn, self.source, lookup_key)


@dataclass(frozen=True)
class PostgresIdentifierRepository:
    """Durable-State Phase 4B — the isolated Postgres counterpart to
    SqliteIdentifierRepository above. Read-only, same reasoning as
    SqliteIdentifierRepository's own header comment."""

    conn: psycopg.Connection
    source: str

    def load_identifiers(self) -> dict[str, PostgresResolvedIdentifierRecord]:
        return postgres_identifiers.load_resolved_identifiers(self.conn, self.source)

    def get_identifier(self, lookup_key: str) -> PostgresResolvedIdentifierRecord | None:
        return postgres_identifiers.get_resolved_identifier(self.conn, self.source, lookup_key)


def get_identifier_repository(settings: Settings, source: str) -> IdentifierRepositoryProtocol:
    backend = _normalized_backend(settings)
    if backend == "sqlite":
        return SqliteIdentifierRepository(conn=_require_sqlite_connection(settings), source=source)
    if backend == "postgres":
        return PostgresIdentifierRepository(conn=_require_postgres_connection(settings), source=source)
    return JsonIdentifierRepository(cache_dir=settings.cache_dir, source=source)


# --- Provider scan-status/cursor repository — sqlite/postgres only ---
#
# Durable-State Phase 4M-0. Deliberately no JSON implementation and no
# JSON fallback: JSON is not safe shared persistence for a separate
# dashboard + continuous-worker process pair (see
# design/RADAR_WORKER_DEPLOYMENT.md), and scripts/run_scan.py's existing
# one-shot invocation needs no cursor at all — its own idempotent
# FilingEvent dedup is sufficient for a single, manually-triggered run.
# Only scripts/radar_worker.py calls get_scan_status_repository(); no
# existing pipeline, page, or component does.

class ScanStatusRepositoryProtocol(Protocol):
    def get_scan_status(self, provider: str) -> ProviderScanStatus | None: ...
    def get_all_scan_statuses(self) -> dict[str, ProviderScanStatus]: ...
    def upsert_scan_status(self, status: ProviderScanStatus) -> None: ...


@dataclass(frozen=True)
class SqliteScanStatusRepository:
    conn: sqlite3.Connection

    def get_scan_status(self, provider: str) -> ProviderScanStatus | None:
        return sqlite_scan_status.get_scan_status(self.conn, provider)

    def get_all_scan_statuses(self) -> dict[str, ProviderScanStatus]:
        return sqlite_scan_status.get_all_scan_statuses(self.conn)

    def upsert_scan_status(self, status: ProviderScanStatus) -> None:
        sqlite_scan_status.upsert_scan_status(self.conn, status)


@dataclass(frozen=True)
class PostgresScanStatusRepository:
    conn: psycopg.Connection

    def get_scan_status(self, provider: str) -> PostgresProviderScanStatus | None:
        return postgres_scan_status.get_scan_status(self.conn, provider)

    def get_all_scan_statuses(self) -> dict[str, PostgresProviderScanStatus]:
        return postgres_scan_status.get_all_scan_statuses(self.conn)

    def upsert_scan_status(self, status: PostgresProviderScanStatus) -> None:
        postgres_scan_status.upsert_scan_status(self.conn, status)


# --- Measured Radar coverage (Coverage Control Plane, Milestone 1) ---
#
# Same posture as the scan-status factory above: sqlite/postgres only,
# no JSON branch. Unlike that one, this repository is read by the
# Coverage page as well as written by the worker, so the page is
# expected to treat a BackendConfigurationError as "no measured
# coverage available" and fall back to its static panel — never to
# surface a backend problem to a reader.

class CoverageStatusRepositoryProtocol(Protocol):
    def get_coverage_status(self, issuer_id: str, lane: str) -> object | None: ...
    def get_all_coverage_statuses(self) -> dict: ...
    def get_coverage_statuses_for_lane(self, lane: str) -> tuple: ...
    def upsert_coverage_status(self, status: object) -> None: ...
    def record_coverage_event(self, event: object) -> None: ...
    def get_coverage_events(self, lane: str | None = None) -> tuple: ...


@dataclass(frozen=True)
class SqliteCoverageStatusRepository:
    conn: sqlite3.Connection

    def get_coverage_status(self, issuer_id: str, lane: str):
        return sqlite_coverage_status.get_coverage_status(self.conn, issuer_id, lane)

    def get_all_coverage_statuses(self) -> dict:
        return sqlite_coverage_status.get_all_coverage_statuses(self.conn)

    def get_coverage_statuses_for_lane(self, lane: str) -> tuple:
        return sqlite_coverage_status.get_coverage_statuses_for_lane(self.conn, lane)

    def upsert_coverage_status(self, status) -> None:
        sqlite_coverage_status.upsert_coverage_status(self.conn, status)

    def record_coverage_event(self, event) -> None:
        sqlite_coverage_status.record_coverage_event(self.conn, event)

    def get_coverage_events(self, lane: str | None = None) -> tuple:
        return sqlite_coverage_status.get_coverage_events(self.conn, lane)


@dataclass(frozen=True)
class PostgresCoverageStatusRepository:
    conn: psycopg.Connection

    def get_coverage_status(self, issuer_id: str, lane: str):
        return postgres_coverage_status.get_coverage_status(self.conn, issuer_id, lane)

    def get_all_coverage_statuses(self) -> dict:
        return postgres_coverage_status.get_all_coverage_statuses(self.conn)

    def get_coverage_statuses_for_lane(self, lane: str) -> tuple:
        return postgres_coverage_status.get_coverage_statuses_for_lane(self.conn, lane)

    def upsert_coverage_status(self, status) -> None:
        postgres_coverage_status.upsert_coverage_status(self.conn, status)

    def record_coverage_event(self, event) -> None:
        postgres_coverage_status.record_coverage_event(self.conn, event)

    def get_coverage_events(self, lane: str | None = None) -> tuple:
        return postgres_coverage_status.get_coverage_events(self.conn, lane)


# --- Autonomous EDGAR 424B5 publication control ---
#
# Same posture as the coverage factory above: sqlite/postgres only. A
# caller that cannot construct this must treat that as "publication
# off", never as "no opinion" — the worker's own resolver does exactly
# that.

class EdgarPublicationControlRepositoryProtocol(Protocol):
    def get_control(self) -> object | None: ...
    def is_publication_enabled(self) -> bool: ...
    def set_control(self, *, enabled: bool, reason: str | None, updated_by: str | None, now: str) -> None: ...
    def close(self) -> None: ...


@dataclass(frozen=True)
class SqliteEdgarPublicationControlRepository:
    conn: sqlite3.Connection

    def get_control(self):
        return sqlite_edgar_publication_control.get_control(self.conn)

    def is_publication_enabled(self) -> bool:
        return sqlite_edgar_publication_control.is_publication_enabled(self.conn)

    def set_control(self, *, enabled: bool, reason: str | None, updated_by: str | None, now: str) -> None:
        sqlite_edgar_publication_control.set_control(
            self.conn, enabled=enabled, reason=reason, updated_by=updated_by, now=now,
        )

    def close(self) -> None:
        """This repository OWNS its connection — the factory opened it —
        so closing it here is correct. Matches the
        UserPreferencesRepository convention already in this module."""
        sqlite_edgar_publication_control.close(self.conn)


@dataclass(frozen=True)
class PostgresEdgarPublicationControlRepository:
    conn: psycopg.Connection

    def get_control(self):
        return postgres_edgar_publication_control.get_control(self.conn)

    def is_publication_enabled(self) -> bool:
        return postgres_edgar_publication_control.is_publication_enabled(self.conn)

    def set_control(self, *, enabled: bool, reason: str | None, updated_by: str | None, now: str) -> None:
        postgres_edgar_publication_control.set_control(
            self.conn, enabled=enabled, reason=reason, updated_by=updated_by, now=now,
        )

    def close(self) -> None:
        """This repository OWNS its connection — the factory opened it —
        so closing it here is correct. Matches the
        UserPreferencesRepository convention already in this module."""
        postgres_edgar_publication_control.close(self.conn)


def get_edgar_publication_control_repository(settings: Settings) -> EdgarPublicationControlRepositoryProtocol:
    backend = _normalized_backend(settings)
    if backend == "sqlite":
        return SqliteEdgarPublicationControlRepository(conn=_require_sqlite_connection(settings))
    if backend == "postgres":
        return PostgresEdgarPublicationControlRepository(conn=_require_postgres_connection(settings))
    raise BackendConfigurationError(
        "Autonomous EDGAR publication control requires an explicit db_backend of "
        f'"sqlite" or "postgres" (got {backend!r}).'
    )


# --- FPI F2: 6-K content classifier results (shadow) ---
#
# sqlite/postgres only, no JSON branch: the classifier's results are what
# F2 makes last, and the JSON cache is not durable. Opened by
# edgar_service.run_scan only when the classifier shadow flag is on; a
# BackendConfigurationError there makes the step report itself
# unavailable and changes nothing else about the scan.

class SixKClassificationRepositoryProtocol(Protocol):
    def load_filing_states(self, accessions) -> dict: ...
    def save_classification(self, filing, announcements) -> None: ...
    def get_filing(self, accession_no: str) -> object | None: ...
    def get_announcements(self, accession_no: str) -> tuple: ...
    def count_announcements_by_class(self) -> dict: ...
    def close(self) -> None: ...


@dataclass(frozen=True)
class SqliteSixKClassificationRepository:
    conn: sqlite3.Connection

    def load_filing_states(self, accessions) -> dict:
        return sqlite_six_k_classification.load_filing_states(self.conn, accessions)

    def save_classification(self, filing, announcements) -> None:
        """One transaction per 6-K: its row and its announcements land
        together or not at all."""
        with state_db_connection.transaction(self.conn):
            sqlite_six_k_classification.replace_filing(self.conn, filing, announcements)

    def get_filing(self, accession_no: str):
        return sqlite_six_k_classification.get_filing(self.conn, accession_no)

    def get_announcements(self, accession_no: str) -> tuple:
        return sqlite_six_k_classification.get_announcements(self.conn, accession_no)

    def count_announcements_by_class(self) -> dict:
        return sqlite_six_k_classification.count_announcements_by_class(self.conn)

    def close(self) -> None:
        """This repository OWNS its connection (the factory opened it)."""
        sqlite_six_k_classification.close(self.conn)


@dataclass(frozen=True)
class PostgresSixKClassificationRepository:
    conn: psycopg.Connection

    def load_filing_states(self, accessions) -> dict:
        states = postgres_six_k_classification.load_filing_states(self.conn, accessions)
        # A read opens a transaction on psycopg; end it so the connection
        # is not left idle in transaction between writes.
        self.conn.commit()
        return states

    def save_classification(self, filing, announcements) -> None:
        """One transaction per 6-K: its row and its announcements land
        together or not at all."""
        with postgres_state_db_connection.transaction(self.conn):
            postgres_six_k_classification.replace_filing(self.conn, filing, announcements)

    def get_filing(self, accession_no: str):
        return postgres_six_k_classification.get_filing(self.conn, accession_no)

    def get_announcements(self, accession_no: str) -> tuple:
        return postgres_six_k_classification.get_announcements(self.conn, accession_no)

    def count_announcements_by_class(self) -> dict:
        return postgres_six_k_classification.count_announcements_by_class(self.conn)

    def close(self) -> None:
        """This repository OWNS its connection (the factory opened it)."""
        postgres_six_k_classification.close(self.conn)


def get_six_k_classification_repository(settings: Settings) -> SixKClassificationRepositoryProtocol:
    backend = _normalized_backend(settings)
    if backend == "sqlite":
        return SqliteSixKClassificationRepository(conn=_require_sqlite_connection(settings))
    if backend == "postgres":
        return PostgresSixKClassificationRepository(conn=_require_postgres_connection(settings))
    raise BackendConfigurationError(
        "The 6-K classifier's results require an explicit db_backend of "
        f'"sqlite" or "postgres" (got {backend!r}).'
    )


def get_coverage_status_repository(settings: Settings) -> CoverageStatusRepositoryProtocol:
    backend = _normalized_backend(settings)
    if backend == "sqlite":
        return SqliteCoverageStatusRepository(conn=_require_sqlite_connection(settings))
    if backend == "postgres":
        return PostgresCoverageStatusRepository(conn=_require_postgres_connection(settings))
    raise BackendConfigurationError(
        "Measured coverage persistence requires an explicit db_backend of "
        f'"sqlite" or "postgres" (got {backend!r}).'
    )


def get_scan_status_repository(settings: Settings) -> ScanStatusRepositoryProtocol:
    """Unlike every other factory function in this module, this one has
    no JSON branch at all — `db_backend` of `"json"` (the default) or
    any other unrecognized/blank value raises BackendConfigurationError
    rather than silently returning something. The caller (
    scripts/radar_worker.py) is expected to construct its own explicit
    `Settings(db_backend=..., state_db_url=...)` from its dedicated
    EDGE_RADAR_WORKER_DB_BACKEND/EDGE_RADAR_WORKER_STATE_DB_URL
    configuration before calling this — never the ambient
    EDGE_DB_BACKEND/EDGE_STATE_DB_URL pair `get_settings()` would
    resolve, which belongs to the ordinary dashboard path."""
    backend = _normalized_backend(settings)
    if backend == "sqlite":
        return SqliteScanStatusRepository(conn=_require_sqlite_connection(settings))
    if backend == "postgres":
        return PostgresScanStatusRepository(conn=_require_postgres_connection(settings))
    raise BackendConfigurationError(
        "Provider scan-status/cursor persistence requires an explicit "
        f'db_backend of "sqlite" or "postgres" for continuous worker mode '
        f"(got {backend!r}). JSON is not supported here — "
        "scripts/run_scan.py's existing one-shot path needs no cursor at all."
    )


# --- Comparison repository — Radar evidence-packet foundation, Phase 3,
# Step 3A (design/DECISIONS.md). Factory exists and is tested; not yet
# wired into radar_inbox.py or any other caller. Deliberately not
# source-scoped (no `source` parameter) — comparison_results, like
# Signals, is not partitioned per source the way candidates/filing_events
# are (see comparison_store.py's own single shared JSON file). The one
# method this Protocol exposes is a pure, read-only bulk lookup — no
# insert/update method is exposed here, matching the underlying
# repositories' own insert-only-elsewhere, read-only-here shape. ---

class ComparisonRepositoryProtocol(Protocol):
    def latest_for_candidate_ids(self, candidate_ids: Sequence[str]) -> dict[str, ComparisonRecord]: ...


@dataclass(frozen=True)
class JsonComparisonRepository:
    cache_dir: Path

    def latest_for_candidate_ids(self, candidate_ids: Sequence[str]) -> dict[str, ComparisonRecord]:
        return comparison_store.latest_comparison_records_for_candidate_ids(self.cache_dir, candidate_ids)


@dataclass(frozen=True)
class SqliteComparisonRepository:
    conn: sqlite3.Connection

    def latest_for_candidate_ids(self, candidate_ids: Sequence[str]) -> dict[str, ComparisonRecord]:
        return sqlite_comparisons.get_latest_comparison_records_for_candidate_ids(self.conn, candidate_ids)


@dataclass(frozen=True)
class PostgresComparisonRepository:
    conn: psycopg.Connection

    def latest_for_candidate_ids(self, candidate_ids: Sequence[str]) -> dict[str, ComparisonRecord]:
        return postgres_comparisons.get_latest_comparison_records_for_candidate_ids(self.conn, candidate_ids)


def get_comparison_repository(settings: Settings) -> ComparisonRepositoryProtocol:
    """Same `settings.db_backend` selection convention as every other
    factory function above — "json" (default/unrecognized) returns the
    JSON adapter, "sqlite"/"postgres" open (and migrate) a real
    connection via the same `_require_sqlite_connection`/
    `_require_postgres_connection` helpers every other backend-selecting
    factory already uses. Not called from any real service entry point
    yet — a future Radar-page caller (Phase 3, Step 3B) is expected to
    use this exactly once per page render, not once per card."""
    backend = _normalized_backend(settings)
    if backend == "sqlite":
        return SqliteComparisonRepository(conn=_require_sqlite_connection(settings))
    if backend == "postgres":
        return PostgresComparisonRepository(conn=_require_postgres_connection(settings))
    return JsonComparisonRepository(cache_dir=settings.cache_dir)


# --- Research Case repository — EevaResearch Phase 4, Step 3C (design/
# DECISIONS.md). Read-only by construction: no append/insert/update/
# delete/bundle-persistence method is exposed here — the only write path
# for Research Cases remains scripts/create_research_case.py's direct
# calls to research_store.append_research_case_bundle()/
# state_db.research_repository.insert_research_case_bundle()/
# postgres_state_db.research_repository.insert_research_case_bundle(),
# none of which this factory or its Protocol ever calls. Same
# `settings.db_backend` selection convention, and the same narrow-
# Protocol shape, as ComparisonRepositoryProtocol above. ---

class ResearchCaseRepositoryProtocol(Protocol):
    def list_recent_cases(self, limit: int) -> tuple[ResearchCase, ...]: ...
    def get_case(self, case_id: str) -> ResearchCase | None: ...
    def evidence_items_for_case_ids(self, case_ids: Sequence[str]) -> dict[str, tuple[ResearchEvidenceItem, ...]]: ...
    def assertions_for_case_ids(
        self, case_ids: Sequence[str],
    ) -> dict[str, tuple[RelationshipAssertion | DependencyAssertion, ...]]: ...
    def existing_case_ids(self, case_ids: Sequence[str]) -> frozenset[str]: ...


@dataclass(frozen=True)
class JsonResearchCaseRepository:
    cache_dir: Path

    def list_recent_cases(self, limit: int) -> tuple[ResearchCase, ...]:
        return research_store.list_recent_cases(self.cache_dir, limit)

    def get_case(self, case_id: str) -> ResearchCase | None:
        return research_store.get_research_case(self.cache_dir, case_id)

    def evidence_items_for_case_ids(self, case_ids: Sequence[str]) -> dict[str, tuple[ResearchEvidenceItem, ...]]:
        return research_store.evidence_items_for_case_ids(self.cache_dir, case_ids)

    def assertions_for_case_ids(
        self, case_ids: Sequence[str],
    ) -> dict[str, tuple[RelationshipAssertion | DependencyAssertion, ...]]:
        return research_store.assertions_for_case_ids(self.cache_dir, case_ids)

    def existing_case_ids(self, case_ids: Sequence[str]) -> frozenset[str]:
        if not case_ids:
            return frozenset()
        existing = research_store.load_research_cases(self.cache_dir)
        return frozenset(case_id for case_id in case_ids if case_id in existing)


@dataclass(frozen=True)
class SqliteResearchCaseRepository:
    conn: sqlite3.Connection

    def list_recent_cases(self, limit: int) -> tuple[ResearchCase, ...]:
        return sqlite_research.list_recent_cases(self.conn, limit)

    def get_case(self, case_id: str) -> ResearchCase | None:
        return sqlite_research.get_research_case(self.conn, case_id)

    def evidence_items_for_case_ids(self, case_ids: Sequence[str]) -> dict[str, tuple[ResearchEvidenceItem, ...]]:
        return sqlite_research.get_evidence_items_for_case_ids(self.conn, case_ids)

    def assertions_for_case_ids(
        self, case_ids: Sequence[str],
    ) -> dict[str, tuple[RelationshipAssertion | DependencyAssertion, ...]]:
        return sqlite_research.get_assertions_for_case_ids(self.conn, case_ids)

    def existing_case_ids(self, case_ids: Sequence[str]) -> frozenset[str]:
        return sqlite_research.get_existing_case_ids(self.conn, case_ids)


@dataclass(frozen=True)
class PostgresResearchCaseRepository:
    conn: psycopg.Connection

    def list_recent_cases(self, limit: int) -> tuple[ResearchCase, ...]:
        return postgres_research.list_recent_cases(self.conn, limit)

    def get_case(self, case_id: str) -> ResearchCase | None:
        return postgres_research.get_research_case(self.conn, case_id)

    def evidence_items_for_case_ids(self, case_ids: Sequence[str]) -> dict[str, tuple[ResearchEvidenceItem, ...]]:
        return postgres_research.get_evidence_items_for_case_ids(self.conn, case_ids)

    def assertions_for_case_ids(
        self, case_ids: Sequence[str],
    ) -> dict[str, tuple[RelationshipAssertion | DependencyAssertion, ...]]:
        return postgres_research.get_assertions_for_case_ids(self.conn, case_ids)

    def existing_case_ids(self, case_ids: Sequence[str]) -> frozenset[str]:
        return postgres_research.get_existing_case_ids(self.conn, case_ids)


def get_research_case_repository(settings: Settings) -> ResearchCaseRepositoryProtocol:
    """Same `settings.db_backend` selection convention as every other
    factory function above — "json" (default/unrecognized) returns the
    JSON adapter, "sqlite"/"postgres" open (and migrate) a real
    connection via the same `_require_sqlite_connection`/
    `_require_postgres_connection` helpers every other backend-selecting
    factory already uses. The only caller this phase is
    src/ui/pages/research_cases.py, once per page render — never once
    per row/card."""
    backend = _normalized_backend(settings)
    if backend == "sqlite":
        return SqliteResearchCaseRepository(conn=_require_sqlite_connection(settings))
    if backend == "postgres":
        return PostgresResearchCaseRepository(conn=_require_postgres_connection(settings))
    return JsonResearchCaseRepository(cache_dir=settings.cache_dir)


# --- Research Case bundle writer — EevaResearch Phase 4, Step 4B-1
# (design/DECISIONS.md). A separate, narrow, write-only seam from
# ResearchCaseRepositoryProtocol above (which stays read-only by
# construction, per Step 3C) — this Protocol exposes exactly one
# method, wrapping only the existing atomic, validation-first,
# all-or-nothing bundle-persistence functions (Step 3B). No update/
# upsert/delete/merge/query/single-record write method is exposed here,
# and no new persistence algorithm or SQL is implemented in this
# module — every adapter below delegates entirely to an already-
# existing function.
#
# Unlike every other Research Case factory function above, this one has
# no JSON branch in its dispatch function — same deliberate omission as
# get_scan_status_repository() above, and for the same reason: the only
# intended real caller is a future worker-only entry point
# (scripts/radar_worker.py), which is already hard-required (by that
# script's own _build_worker_settings()) to run on "sqlite" or
# "postgres" only, never "json". JsonResearchCaseBundleWriter exists
# only for direct, isolated unit testing of the adapter class itself —
# it is never reachable through get_research_case_bundle_writer().
#
# Not called by any runtime entry point yet — no worker code references
# this factory or its Protocol as of this step.

class ResearchCaseBundleWriterProtocol(Protocol):
    def insert_bundle(self, bundle: ResearchCaseBundle) -> bool: ...


@dataclass(frozen=True)
class JsonResearchCaseBundleWriter:
    """Test-parity only — see this section's own module-level comment.
    Never returned by get_research_case_bundle_writer()."""

    cache_dir: Path

    def insert_bundle(self, bundle: ResearchCaseBundle) -> bool:
        return research_store.append_research_case_bundle(self.cache_dir, bundle)


@dataclass(frozen=True)
class SqliteResearchCaseBundleWriter:
    conn: sqlite3.Connection

    def insert_bundle(self, bundle: ResearchCaseBundle) -> bool:
        return sqlite_research.insert_research_case_bundle(self.conn, bundle)


@dataclass(frozen=True)
class PostgresResearchCaseBundleWriter:
    conn: psycopg.Connection

    def insert_bundle(self, bundle: ResearchCaseBundle) -> bool:
        return postgres_research.insert_research_case_bundle(self.conn, bundle)


def get_research_case_bundle_writer(settings: Settings) -> ResearchCaseBundleWriterProtocol:
    """No JSON branch — see this section's own module-level comment for
    why. `db_backend` of "json" (the default) or any other
    unrecognized/blank value raises BackendConfigurationError rather
    than silently returning something a future worker must never use."""
    backend = _normalized_backend(settings)
    if backend == "sqlite":
        return SqliteResearchCaseBundleWriter(conn=_require_sqlite_connection(settings))
    if backend == "postgres":
        return PostgresResearchCaseBundleWriter(conn=_require_postgres_connection(settings))
    raise BackendConfigurationError(
        "Autonomous Research Case bundle persistence requires an explicit "
        'db_backend of "sqlite" or "postgres" for worker mode '
        f"(got {backend!r}). JSON is not supported here — this seam exists "
        "only for a future standalone worker entry point, never the ordinary "
        "dashboard's own JSON-backed default."
    )


# --- Theme repository — Evidence-First Themes MVP (design/DECISIONS.md).
# Read-only, PUBLISHED-only by construction: every method here is
# server-side filtered to ThemeVisibility.PUBLISHED — an internal,
# ready_to_publish, or archived theme is indistinguishable from a
# nonexistent one through this Protocol. This is the *only* seam
# src/ui/pages/themes_research.py (the public web UI) is allowed to
# use. A separate, non-public ThemeCuratorRepositoryProtocol below
# supports the insert/update operations a human curator (via
# scripts/create_theme.py) needs — the public protocol exposes none of
# them. ---

class ThemeRepositoryProtocol(Protocol):
    def list_published_themes(self) -> tuple[ResearchTheme, ...]: ...
    def get_published_theme(self, theme_id: str) -> ResearchTheme | None: ...
    def evidence_for_theme(self, theme_id: str) -> tuple[ThemeEvidenceItem, ...]: ...
    def company_map_for_theme(self, theme_id: str) -> tuple[ThemeCompanyMapEntry, ...]: ...
    # Deliberately no research-notes method here at all — unlike
    # evidence/company-map, ThemeResearchNote (hypotheses, decisions,
    # watch items) is internal curator scratchpad content that must
    # never reach the public surface, even after a theme is published.
    # See ThemeCuratorRepositoryProtocol below for the read/write seam.


@dataclass(frozen=True)
class JsonThemeRepository:
    cache_dir: Path

    def list_published_themes(self) -> tuple[ResearchTheme, ...]:
        return theme_store.list_published_themes(self.cache_dir)

    def get_published_theme(self, theme_id: str) -> ResearchTheme | None:
        return theme_store.get_published_theme(self.cache_dir, theme_id)

    def evidence_for_theme(self, theme_id: str) -> tuple[ThemeEvidenceItem, ...]:
        return theme_store.evidence_for_theme_ids(self.cache_dir, [theme_id]).get(theme_id, ())

    def company_map_for_theme(self, theme_id: str) -> tuple[ThemeCompanyMapEntry, ...]:
        return theme_store.company_map_for_theme_ids(self.cache_dir, [theme_id]).get(theme_id, ())


@dataclass(frozen=True)
class SqliteThemeRepository:
    conn: sqlite3.Connection

    def list_published_themes(self) -> tuple[ResearchTheme, ...]:
        return sqlite_themes.list_published_themes(self.conn)

    def get_published_theme(self, theme_id: str) -> ResearchTheme | None:
        return sqlite_themes.get_published_theme(self.conn, theme_id)

    def evidence_for_theme(self, theme_id: str) -> tuple[ThemeEvidenceItem, ...]:
        return sqlite_themes.evidence_for_theme_ids(self.conn, [theme_id]).get(theme_id, ())

    def company_map_for_theme(self, theme_id: str) -> tuple[ThemeCompanyMapEntry, ...]:
        return sqlite_themes.company_map_for_theme_ids(self.conn, [theme_id]).get(theme_id, ())


@dataclass(frozen=True)
class PostgresThemeRepository:
    conn: psycopg.Connection

    def list_published_themes(self) -> tuple[ResearchTheme, ...]:
        return postgres_themes.list_published_themes(self.conn)

    def get_published_theme(self, theme_id: str) -> ResearchTheme | None:
        return postgres_themes.get_published_theme(self.conn, theme_id)

    def evidence_for_theme(self, theme_id: str) -> tuple[ThemeEvidenceItem, ...]:
        return postgres_themes.evidence_for_theme_ids(self.conn, [theme_id]).get(theme_id, ())

    def company_map_for_theme(self, theme_id: str) -> tuple[ThemeCompanyMapEntry, ...]:
        return postgres_themes.company_map_for_theme_ids(self.conn, [theme_id]).get(theme_id, ())


def get_theme_repository(settings: Settings) -> ThemeRepositoryProtocol:
    """Same `settings.db_backend` selection convention as every other
    factory function above. The only intended caller is
    src/ui/pages/themes_research.py, once or twice per page render
    (one list_published_themes() call for the index, or one
    get_published_theme()+evidence_for_theme()+company_map_for_theme()
    trio for the detail view) — never once per card/row."""
    backend = _normalized_backend(settings)
    if backend == "sqlite":
        return SqliteThemeRepository(conn=_require_sqlite_connection(settings))
    if backend == "postgres":
        return PostgresThemeRepository(conn=_require_postgres_connection(settings))
    return JsonThemeRepository(cache_dir=settings.cache_dir)


# --- Theme curator repository — private, non-public write seam. Never
# imported by src/ui/pages/themes_research.py or any other runtime UI
# path; the only intended caller is scripts/create_theme.py. Unlike
# get_research_case_bundle_writer() (worker-only, no JSON branch), this
# supports all three backends — the curator script's own --backend
# json|sqlite|postgres flag requires it. Exposes get_theme() (any
# visibility — the curator needs to see a theme regardless of its
# publish state) and the one visibility-transition update, alongside
# the three insert functions. No query/search/listing method beyond
# get_theme() is exposed here — that stays out of scope for this MVP's
# curator tool, per its own approval's "narrow" instruction. ---

class ThemeCuratorRepositoryProtocol(Protocol):
    def get_theme(self, theme_id: str) -> ResearchTheme | None: ...
    # Citrini-style Theme research workspace vertical slice (design/
    # DECISIONS.md) — list_themes()/evidence_for_theme()/
    # company_map_for_theme() are new curator-side reads for
    # src/ui/pages/theme_workspace.py, the internal-only workspace UI.
    # The latter two mirror ThemeRepositoryProtocol's own read shape
    # above, but through this private seam — the internal page must
    # never depend on the public, published-only protocol.
    def list_themes(self) -> tuple[ResearchTheme, ...]: ...
    def insert_theme(self, theme: ResearchTheme) -> bool: ...
    def insert_evidence_item(self, item: ThemeEvidenceItem) -> bool: ...
    def evidence_for_theme(self, theme_id: str) -> tuple[ThemeEvidenceItem, ...]: ...
    def insert_company_map_entry(self, entry: ThemeCompanyMapEntry) -> bool: ...
    def company_map_for_theme(self, theme_id: str) -> tuple[ThemeCompanyMapEntry, ...]: ...
    def insert_research_note(self, note: ThemeResearchNote) -> bool: ...
    def research_notes_for_theme(self, theme_id: str) -> tuple[ThemeResearchNote, ...]: ...
    def set_visibility(self, theme_id: str, new_visibility: ThemeVisibility, updated_at: str) -> ResearchTheme | None: ...


@dataclass(frozen=True)
class JsonThemeCuratorRepository:
    cache_dir: Path

    def get_theme(self, theme_id: str) -> ResearchTheme | None:
        return theme_store.get_theme(self.cache_dir, theme_id)

    def list_themes(self) -> tuple[ResearchTheme, ...]:
        return theme_store.list_themes(self.cache_dir)

    def insert_theme(self, theme: ResearchTheme) -> bool:
        return theme_store.append_theme(self.cache_dir, theme)

    def insert_evidence_item(self, item: ThemeEvidenceItem) -> bool:
        return theme_store.append_theme_evidence_item(self.cache_dir, item)

    def evidence_for_theme(self, theme_id: str) -> tuple[ThemeEvidenceItem, ...]:
        return theme_store.evidence_for_theme_ids(self.cache_dir, [theme_id]).get(theme_id, ())

    def insert_company_map_entry(self, entry: ThemeCompanyMapEntry) -> bool:
        return theme_store.append_theme_company_map_entry(self.cache_dir, entry)

    def company_map_for_theme(self, theme_id: str) -> tuple[ThemeCompanyMapEntry, ...]:
        return theme_store.company_map_for_theme_ids(self.cache_dir, [theme_id]).get(theme_id, ())

    def insert_research_note(self, note: ThemeResearchNote) -> bool:
        return theme_store.append_theme_research_note(self.cache_dir, note)

    def research_notes_for_theme(self, theme_id: str) -> tuple[ThemeResearchNote, ...]:
        return theme_store.research_notes_for_theme_ids(self.cache_dir, [theme_id]).get(theme_id, ())

    def set_visibility(self, theme_id: str, new_visibility: ThemeVisibility, updated_at: str) -> ResearchTheme | None:
        return theme_store.set_theme_visibility(self.cache_dir, theme_id, new_visibility, updated_at)


@dataclass(frozen=True)
class SqliteThemeCuratorRepository:
    conn: sqlite3.Connection

    def get_theme(self, theme_id: str) -> ResearchTheme | None:
        return sqlite_themes.get_theme(self.conn, theme_id)

    def list_themes(self) -> tuple[ResearchTheme, ...]:
        return sqlite_themes.list_themes(self.conn)

    def insert_theme(self, theme: ResearchTheme) -> bool:
        return sqlite_themes.insert_theme(self.conn, theme)

    def insert_evidence_item(self, item: ThemeEvidenceItem) -> bool:
        return sqlite_themes.insert_theme_evidence_item(self.conn, item)

    def evidence_for_theme(self, theme_id: str) -> tuple[ThemeEvidenceItem, ...]:
        return sqlite_themes.evidence_for_theme_ids(self.conn, [theme_id]).get(theme_id, ())

    def insert_company_map_entry(self, entry: ThemeCompanyMapEntry) -> bool:
        return sqlite_themes.insert_theme_company_map_entry(self.conn, entry)

    def company_map_for_theme(self, theme_id: str) -> tuple[ThemeCompanyMapEntry, ...]:
        return sqlite_themes.company_map_for_theme_ids(self.conn, [theme_id]).get(theme_id, ())

    def insert_research_note(self, note: ThemeResearchNote) -> bool:
        return sqlite_themes.insert_theme_research_note(self.conn, note)

    def research_notes_for_theme(self, theme_id: str) -> tuple[ThemeResearchNote, ...]:
        return sqlite_themes.research_notes_for_theme_ids(self.conn, [theme_id]).get(theme_id, ())

    def set_visibility(self, theme_id: str, new_visibility: ThemeVisibility, updated_at: str) -> ResearchTheme | None:
        return sqlite_themes.set_theme_visibility(self.conn, theme_id, new_visibility, updated_at)


@dataclass(frozen=True)
class PostgresThemeCuratorRepository:
    conn: psycopg.Connection

    def get_theme(self, theme_id: str) -> ResearchTheme | None:
        return postgres_themes.get_theme(self.conn, theme_id)

    def list_themes(self) -> tuple[ResearchTheme, ...]:
        return postgres_themes.list_themes(self.conn)

    def insert_theme(self, theme: ResearchTheme) -> bool:
        return postgres_themes.insert_theme(self.conn, theme)

    def insert_evidence_item(self, item: ThemeEvidenceItem) -> bool:
        return postgres_themes.insert_theme_evidence_item(self.conn, item)

    def evidence_for_theme(self, theme_id: str) -> tuple[ThemeEvidenceItem, ...]:
        return postgres_themes.evidence_for_theme_ids(self.conn, [theme_id]).get(theme_id, ())

    def insert_company_map_entry(self, entry: ThemeCompanyMapEntry) -> bool:
        return postgres_themes.insert_theme_company_map_entry(self.conn, entry)

    def company_map_for_theme(self, theme_id: str) -> tuple[ThemeCompanyMapEntry, ...]:
        return postgres_themes.company_map_for_theme_ids(self.conn, [theme_id]).get(theme_id, ())

    def insert_research_note(self, note: ThemeResearchNote) -> bool:
        return postgres_themes.insert_theme_research_note(self.conn, note)

    def research_notes_for_theme(self, theme_id: str) -> tuple[ThemeResearchNote, ...]:
        return postgres_themes.research_notes_for_theme_ids(self.conn, [theme_id]).get(theme_id, ())

    def set_visibility(self, theme_id: str, new_visibility: ThemeVisibility, updated_at: str) -> ResearchTheme | None:
        return postgres_themes.set_theme_visibility(self.conn, theme_id, new_visibility, updated_at)


def get_theme_curator_repository(settings: Settings) -> ThemeCuratorRepositoryProtocol:
    """Private/curator seam — only scripts/create_theme.py is expected
    to call this. Supports all three backends, matching that script's
    own --backend json|sqlite|postgres option."""
    backend = _normalized_backend(settings)
    if backend == "sqlite":
        return SqliteThemeCuratorRepository(conn=_require_sqlite_connection(settings))
    if backend == "postgres":
        return PostgresThemeCuratorRepository(conn=_require_postgres_connection(settings))
    return JsonThemeCuratorRepository(cache_dir=settings.cache_dir)


# --- Theme-matching repository — Phase A1 (design/DECISIONS.md).
# Wholly internal: unlike ThemeRepositoryProtocol/ThemeCuratorRepositoryProtocol
# above, there is no public counterpart to this seam at all — matching
# data is never shown to any user under any Theme visibility state, so
# no split between a public and a private protocol applies here. Never
# imported by src/ui/pages/themes_research.py, any other public UI
# page, ThemeRepositoryProtocol, Radar, Daily News, Watchlists, or any
# public route. Supports all three backends (like
# ThemeCuratorRepositoryProtocol, unlike the worker-only
# ResearchCaseBundleWriterProtocol) since a future review-decision
# recorder is not necessarily worker-constrained. Not called by any
# runtime entry point yet — no worker/UI code references this factory
# or its Protocol as of this step. ---

class ThemeMatchingRepositoryProtocol(Protocol):
    def insert_scope(self, scope: ThemeMatchingScope) -> bool: ...
    def get_scope(self, theme_id: str) -> ThemeMatchingScope | None: ...
    def list_active_scopes(self) -> tuple[ThemeMatchingScope, ...]: ...
    def insert_match(self, match: ResearchCaseThemeMatch) -> bool: ...
    def get_match(self, match_id: str) -> ResearchCaseThemeMatch | None: ...
    def existing_match_ids_for_case_ids(self, case_ids: Sequence[str]) -> frozenset[str]: ...
    def list_pending_matches(self) -> tuple[ResearchCaseThemeMatch, ...]: ...
    def insert_review_decision(self, decision: ThemeMatchReviewDecision) -> bool: ...
    def list_review_decisions_for_match(self, match_id: str) -> tuple[ThemeMatchReviewDecision, ...]: ...


@dataclass(frozen=True)
class JsonThemeMatchingRepository:
    cache_dir: Path

    def insert_scope(self, scope: ThemeMatchingScope) -> bool:
        return theme_matching_store.insert_scope(self.cache_dir, scope)

    def get_scope(self, theme_id: str) -> ThemeMatchingScope | None:
        return theme_matching_store.get_scope(self.cache_dir, theme_id)

    def list_active_scopes(self) -> tuple[ThemeMatchingScope, ...]:
        return theme_matching_store.list_active_scopes(self.cache_dir)

    def insert_match(self, match: ResearchCaseThemeMatch) -> bool:
        return theme_matching_store.insert_match(self.cache_dir, match)

    def get_match(self, match_id: str) -> ResearchCaseThemeMatch | None:
        return theme_matching_store.get_match(self.cache_dir, match_id)

    def existing_match_ids_for_case_ids(self, case_ids: Sequence[str]) -> frozenset[str]:
        return theme_matching_store.existing_match_ids_for_case_ids(self.cache_dir, case_ids)

    def list_pending_matches(self) -> tuple[ResearchCaseThemeMatch, ...]:
        return theme_matching_store.list_pending_matches(self.cache_dir)

    def insert_review_decision(self, decision: ThemeMatchReviewDecision) -> bool:
        return theme_matching_store.insert_review_decision(self.cache_dir, decision)

    def list_review_decisions_for_match(self, match_id: str) -> tuple[ThemeMatchReviewDecision, ...]:
        return theme_matching_store.list_review_decisions_for_match(self.cache_dir, match_id)


@dataclass(frozen=True)
class SqliteThemeMatchingRepository:
    conn: sqlite3.Connection

    def insert_scope(self, scope: ThemeMatchingScope) -> bool:
        return sqlite_theme_matching.insert_scope(self.conn, scope)

    def get_scope(self, theme_id: str) -> ThemeMatchingScope | None:
        return sqlite_theme_matching.get_scope(self.conn, theme_id)

    def list_active_scopes(self) -> tuple[ThemeMatchingScope, ...]:
        return sqlite_theme_matching.list_active_scopes(self.conn)

    def insert_match(self, match: ResearchCaseThemeMatch) -> bool:
        return sqlite_theme_matching.insert_match(self.conn, match)

    def get_match(self, match_id: str) -> ResearchCaseThemeMatch | None:
        return sqlite_theme_matching.get_match(self.conn, match_id)

    def existing_match_ids_for_case_ids(self, case_ids: Sequence[str]) -> frozenset[str]:
        return sqlite_theme_matching.existing_match_ids_for_case_ids(self.conn, case_ids)

    def list_pending_matches(self) -> tuple[ResearchCaseThemeMatch, ...]:
        return sqlite_theme_matching.list_pending_matches(self.conn)

    def insert_review_decision(self, decision: ThemeMatchReviewDecision) -> bool:
        return sqlite_theme_matching.insert_review_decision(self.conn, decision)

    def list_review_decisions_for_match(self, match_id: str) -> tuple[ThemeMatchReviewDecision, ...]:
        return sqlite_theme_matching.list_review_decisions_for_match(self.conn, match_id)


@dataclass(frozen=True)
class PostgresThemeMatchingRepository:
    conn: psycopg.Connection

    def insert_scope(self, scope: ThemeMatchingScope) -> bool:
        return postgres_theme_matching.insert_scope(self.conn, scope)

    def get_scope(self, theme_id: str) -> ThemeMatchingScope | None:
        return postgres_theme_matching.get_scope(self.conn, theme_id)

    def list_active_scopes(self) -> tuple[ThemeMatchingScope, ...]:
        return postgres_theme_matching.list_active_scopes(self.conn)

    def insert_match(self, match: ResearchCaseThemeMatch) -> bool:
        return postgres_theme_matching.insert_match(self.conn, match)

    def get_match(self, match_id: str) -> ResearchCaseThemeMatch | None:
        return postgres_theme_matching.get_match(self.conn, match_id)

    def existing_match_ids_for_case_ids(self, case_ids: Sequence[str]) -> frozenset[str]:
        return postgres_theme_matching.existing_match_ids_for_case_ids(self.conn, case_ids)

    def list_pending_matches(self) -> tuple[ResearchCaseThemeMatch, ...]:
        return postgres_theme_matching.list_pending_matches(self.conn)

    def insert_review_decision(self, decision: ThemeMatchReviewDecision) -> bool:
        return postgres_theme_matching.insert_review_decision(self.conn, decision)

    def list_review_decisions_for_match(self, match_id: str) -> tuple[ThemeMatchReviewDecision, ...]:
        return postgres_theme_matching.list_review_decisions_for_match(self.conn, match_id)


def get_theme_matching_repository(settings: Settings) -> ThemeMatchingRepositoryProtocol:
    """Same `settings.db_backend` selection convention as every other
    factory function above. No runtime caller exists yet — a future,
    separately approved worker-wiring step (Phase A2) and/or review-
    decision recorder are the only intended callers."""
    backend = _normalized_backend(settings)
    if backend == "sqlite":
        return SqliteThemeMatchingRepository(conn=_require_sqlite_connection(settings))
    if backend == "postgres":
        return PostgresThemeMatchingRepository(conn=_require_postgres_connection(settings))
    return JsonThemeMatchingRepository(cache_dir=settings.cache_dir)


# --- User account repository — Admin Users v1 (design/DECISIONS.md).
# app.py's own mandatory sign-in gate is the only write caller
# (record_sign_in, at most once per authenticated browser session);
# src/ui/pages/admin_users.py is the only read caller (get_user/
# list_users), and only after its own is_admin() check passes. Supports
# all three backends — unlike ScanStatusRepositoryProtocol (worker-only,
# no JSON branch), this is reached through the ordinary ambient
# EDGE_DB_BACKEND/EDGE_STATE_DB_URL/EDGE_STATE_DB_PATH pair every other
# main-app-facing repository above uses, so local dev (db_backend
# defaulting to "json") must keep working with zero configuration —
# the same reason ThemeRepositoryProtocol/ResearchCaseRepositoryProtocol
# above both have a JSON branch. The JSON store is a single
# `user_accounts.json` file under `settings.cache_dir`, a dict keyed by
# normalized email — deliberately inline here rather than a separate
# `user_account_store.py` module: unlike theme_store.py/research_store.py
# (shared by several distinct repository classes with a much larger
# read/write surface), exactly one repository class uses this store, so
# a dedicated module would be pure indirection for three functions worth
# of logic.

class UserAccountRepositoryProtocol(Protocol):
    def get_user(self, email: str) -> UserAccount | None: ...
    def list_users(self, search: str | None = None) -> list[UserAccount]: ...
    def record_sign_in(self, email: str, display_name: str | None, now: str) -> None: ...


def _user_accounts_json_path(cache_dir: Path) -> Path:
    return cache_dir / "user_accounts.json"


def _load_json_user_accounts(cache_dir: Path) -> dict[str, UserAccount]:
    path = _user_accounts_json_path(cache_dir)
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {
        email: UserAccount(
            email=email,
            display_name=record.get("display_name"),
            first_seen_at=record["first_seen_at"],
            last_seen_at=record["last_seen_at"],
            sign_in_count=record["sign_in_count"],
        )
        for email, record in raw.items()
    }


def _save_json_user_accounts(cache_dir: Path, accounts: dict[str, UserAccount]) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        email: {
            "display_name": account.display_name,
            "first_seen_at": account.first_seen_at,
            "last_seen_at": account.last_seen_at,
            "sign_in_count": account.sign_in_count,
        }
        for email, account in accounts.items()
    }
    _user_accounts_json_path(cache_dir).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _list_user_accounts(accounts: dict[str, UserAccount], search: str | None) -> list[UserAccount]:
    values = list(accounts.values())
    normalized_search = (search or "").strip().lower()
    if normalized_search:
        values = [
            account for account in values
            if normalized_search in account.email or normalized_search in (account.display_name or "").lower()
        ]
    return sorted(values, key=lambda account: account.last_seen_at, reverse=True)


@dataclass(frozen=True)
class JsonUserAccountRepository:
    cache_dir: Path

    def get_user(self, email: str) -> UserAccount | None:
        return _load_json_user_accounts(self.cache_dir).get(email.strip().lower())

    def list_users(self, search: str | None = None) -> list[UserAccount]:
        return _list_user_accounts(_load_json_user_accounts(self.cache_dir), search)

    def record_sign_in(self, email: str, display_name: str | None, now: str) -> None:
        normalized_email = email.strip().lower()
        accounts = _load_json_user_accounts(self.cache_dir)
        existing = accounts.get(normalized_email)
        if existing is None:
            accounts[normalized_email] = UserAccount(
                email=normalized_email, display_name=display_name,
                first_seen_at=now, last_seen_at=now, sign_in_count=1,
            )
        else:
            accounts[normalized_email] = UserAccount(
                email=normalized_email, display_name=existing.display_name or display_name,
                first_seen_at=existing.first_seen_at, last_seen_at=now,
                sign_in_count=existing.sign_in_count + 1,
            )
        _save_json_user_accounts(self.cache_dir, accounts)


@dataclass(frozen=True)
class SqliteUserAccountRepository:
    conn: sqlite3.Connection

    def get_user(self, email: str) -> UserAccount | None:
        return sqlite_user_accounts.get_user(self.conn, email)

    def list_users(self, search: str | None = None) -> list[UserAccount]:
        return sqlite_user_accounts.list_users(self.conn, search)

    def record_sign_in(self, email: str, display_name: str | None, now: str) -> None:
        sqlite_user_accounts.record_sign_in(self.conn, email, display_name, now)


@dataclass(frozen=True)
class PostgresUserAccountRepository:
    conn: psycopg.Connection

    def get_user(self, email: str) -> UserAccount | None:
        return postgres_user_accounts.get_user(self.conn, email)

    def list_users(self, search: str | None = None) -> list[UserAccount]:
        return postgres_user_accounts.list_users(self.conn, search)

    def record_sign_in(self, email: str, display_name: str | None, now: str) -> None:
        postgres_user_accounts.record_sign_in(self.conn, email, display_name, now)


def get_user_account_repository(settings: Settings) -> UserAccountRepositoryProtocol:
    """Same `settings.db_backend` selection convention as every other
    main-app-facing factory function above — reads the ordinary ambient
    EDGE_DB_BACKEND/EDGE_STATE_DB_URL/EDGE_STATE_DB_PATH, never a
    dedicated worker-style pair (there is no worker for this table)."""
    backend = _normalized_backend(settings)
    if backend == "sqlite":
        return SqliteUserAccountRepository(conn=_require_sqlite_connection(settings))
    if backend == "postgres":
        return PostgresUserAccountRepository(conn=_require_postgres_connection(settings))
    return JsonUserAccountRepository(cache_dir=settings.cache_dir)


# --- Account entitlement repository — paid professional access, phase 1.
# Who may use EevaResearch and on what basis. Same three-backend shape
# and ambient backend selection as UserAccountRepository above.
#
# ABSENCE MEANS NO ACCESS, in all three backends. get_entitlement
# returns None for an unknown account and no read path ever creates a
# row, so an empty store denies everyone rather than admitting everyone
# — the opposite of the open beta's empty-allowlist behaviour, and the
# reason this is a separate mechanism rather than a new allowlist.
#
# The JSON backend exists for local development, same as every
# repository above, and is NOT a supported production store for this
# table: it has no transactions, so the "entitlement and event commit
# together" guarantee the two database backends enforce is
# best-effort there. src/logic/account_access.py's decision does not
# depend on that guarantee, but an audit trail does, which is why
# enforcement in production runs on Postgres.

class AccountEntitlementRepositoryProtocol(Protocol):
    def get_entitlement(self, email: str) -> AccountEntitlement | None: ...
    def list_entitlements(self, statuses: tuple[AccessStatus, ...] | None = None) -> list[AccountEntitlement]: ...
    def list_events(self, email: str) -> list[AccessEvent]: ...
    def request_access(self, email: str, request: AccessRequest, now: str) -> AccountEntitlement: ...
    def set_status(
        self, email: str, status: AccessStatus, *, tier: AccessTier | None, actor: str, now: str,
        expires_at: str | None = None, detail: str = "", expected_status: AccessStatus | None = None,
    ) -> AccountEntitlement: ...


def _entitlements_json_path(cache_dir: Path) -> Path:
    return cache_dir / "account_entitlements.json"


def _load_json_entitlements(cache_dir: Path) -> tuple[dict[str, AccountEntitlement], list[AccessEvent]]:
    path = _entitlements_json_path(cache_dir)
    if not path.exists():
        return {}, []
    raw = json.loads(path.read_text(encoding="utf-8"))
    entitlements = {}
    for email, record in raw.get("entitlements", {}).items():
        reason = record.get("request_reason")
        entitlements[email] = AccountEntitlement(
            email=email,
            # Unrecognized values raise here exactly as they do in the
            # database backends — access is never granted because a
            # stored value failed to parse.
            status=AccessStatus(record["status"]),
            tier=AccessTier(record["tier"]) if record.get("tier") else None,
            requested_at=record.get("requested_at"),
            decided_at=record.get("decided_at"),
            decided_by=record.get("decided_by"),
            expires_at=record.get("expires_at"),
            updated_at=record["updated_at"],
            request=AccessRequest(
                reason=reason,
                organisation=record.get("request_organisation"),
                role=record.get("request_role"),
            ) if reason else None,
        )
    events = [
        AccessEvent(
            email=record["email"],
            from_status=AccessStatus(record["from_status"]) if record.get("from_status") else None,
            to_status=AccessStatus(record["to_status"]),
            tier=AccessTier(record["tier"]) if record.get("tier") else None,
            at=record["at"], actor=record["actor"], detail=record.get("detail", ""),
        )
        for record in raw.get("events", [])
    ]
    return entitlements, events


def _save_json_entitlements(
    cache_dir: Path, entitlements: dict[str, AccountEntitlement], events: list[AccessEvent]
) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "entitlements": {
            email: {
                "status": e.status.value,
                "tier": e.tier.value if e.tier else None,
                "requested_at": e.requested_at,
                "decided_at": e.decided_at,
                "decided_by": e.decided_by,
                "expires_at": e.expires_at,
                "request_reason": e.request.reason if e.request else None,
                "request_organisation": e.request.organisation if e.request else None,
                "request_role": e.request.role if e.request else None,
                "updated_at": e.updated_at,
            }
            for email, e in entitlements.items()
        },
        "events": [
            {
                "email": ev.email,
                "from_status": ev.from_status.value if ev.from_status else None,
                "to_status": ev.to_status.value,
                "tier": ev.tier.value if ev.tier else None,
                "at": ev.at, "actor": ev.actor, "detail": ev.detail,
            }
            for ev in events
        ],
    }
    _entitlements_json_path(cache_dir).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


@dataclass(frozen=True)
class JsonAccountEntitlementRepository:
    cache_dir: Path

    def get_entitlement(self, email: str) -> AccountEntitlement | None:
        entitlements, _ = _load_json_entitlements(self.cache_dir)
        return entitlements.get(email.strip().lower())

    def list_entitlements(self, statuses: tuple[AccessStatus, ...] | None = None) -> list[AccountEntitlement]:
        entitlements, _ = _load_json_entitlements(self.cache_dir)
        values = list(entitlements.values())
        if statuses is not None:
            # An empty filter returns nothing, never everything — same
            # contract as both database backends.
            values = [e for e in values if e.status in statuses] if statuses else []
        return sorted(values, key=lambda e: e.updated_at, reverse=True)

    def list_events(self, email: str) -> list[AccessEvent]:
        normalized = email.strip().lower()
        _, events = _load_json_entitlements(self.cache_dir)
        return sorted([ev for ev in events if ev.email == normalized], key=lambda ev: ev.at)

    def request_access(self, email: str, request: AccessRequest, now: str) -> AccountEntitlement:
        normalized = email.strip().lower()
        entitlements, events = _load_json_entitlements(self.cache_dir)
        existing = entitlements.get(normalized)
        if existing is not None and existing.status not in (AccessStatus.REQUESTED, AccessStatus.DENIED):
            raise EntitlementConflictError(
                f"access request refused: account already has status {existing.status.value!r}"
            )
        entitlements[normalized] = AccountEntitlement(
            email=normalized, status=AccessStatus.REQUESTED, tier=None, requested_at=now,
            decided_at=None, decided_by=None, expires_at=None, updated_at=now, request=request,
        )
        events.append(AccessEvent(
            email=normalized, from_status=existing.status if existing else None,
            to_status=AccessStatus.REQUESTED, tier=None, at=now, actor=normalized,
            detail="access requested",
        ))
        _save_json_entitlements(self.cache_dir, entitlements, events)
        return entitlements[normalized]

    def set_status(
        self, email: str, status: AccessStatus, *, tier: AccessTier | None, actor: str, now: str,
        expires_at: str | None = None, detail: str = "", expected_status: AccessStatus | None = None,
    ) -> AccountEntitlement:
        normalized = email.strip().lower()
        entitlements, events = _load_json_entitlements(self.cache_dir)
        existing = entitlements.get(normalized)
        if expected_status is not None and (existing.status if existing else None) is not expected_status:
            raise EntitlementConflictError(
                f"expected status {expected_status.value!r}, found "
                f"{existing.status.value if existing else 'no entitlement'!r}"
            )
        entitlements[normalized] = AccountEntitlement(
            email=normalized, status=status, tier=tier,
            requested_at=existing.requested_at if existing else None,
            decided_at=now, decided_by=actor, expires_at=expires_at, updated_at=now,
            request=existing.request if existing else None,
        )
        events.append(AccessEvent(
            email=normalized, from_status=existing.status if existing else None, to_status=status,
            tier=tier, at=now, actor=actor, detail=detail,
        ))
        _save_json_entitlements(self.cache_dir, entitlements, events)
        return entitlements[normalized]


@dataclass(frozen=True)
class SqliteAccountEntitlementRepository:
    conn: sqlite3.Connection

    def get_entitlement(self, email: str) -> AccountEntitlement | None:
        return sqlite_entitlements.get_entitlement(self.conn, email)

    def list_entitlements(self, statuses: tuple[AccessStatus, ...] | None = None) -> list[AccountEntitlement]:
        return sqlite_entitlements.list_entitlements(self.conn, statuses)

    def list_events(self, email: str) -> list[AccessEvent]:
        return sqlite_entitlements.list_events(self.conn, email)

    def request_access(self, email: str, request: AccessRequest, now: str) -> AccountEntitlement:
        return sqlite_entitlements.request_access(self.conn, email, request, now)

    def set_status(
        self, email: str, status: AccessStatus, *, tier: AccessTier | None, actor: str, now: str,
        expires_at: str | None = None, detail: str = "", expected_status: AccessStatus | None = None,
    ) -> AccountEntitlement:
        return sqlite_entitlements.set_status(
            self.conn, email, status, tier=tier, actor=actor, now=now,
            expires_at=expires_at, detail=detail, expected_status=expected_status,
        )


@dataclass(frozen=True)
class PostgresAccountEntitlementRepository:
    conn: psycopg.Connection

    def get_entitlement(self, email: str) -> AccountEntitlement | None:
        return postgres_entitlements.get_entitlement(self.conn, email)

    def list_entitlements(self, statuses: tuple[AccessStatus, ...] | None = None) -> list[AccountEntitlement]:
        return postgres_entitlements.list_entitlements(self.conn, statuses)

    def list_events(self, email: str) -> list[AccessEvent]:
        return postgres_entitlements.list_events(self.conn, email)

    def request_access(self, email: str, request: AccessRequest, now: str) -> AccountEntitlement:
        return postgres_entitlements.request_access(self.conn, email, request, now)

    def set_status(
        self, email: str, status: AccessStatus, *, tier: AccessTier | None, actor: str, now: str,
        expires_at: str | None = None, detail: str = "", expected_status: AccessStatus | None = None,
    ) -> AccountEntitlement:
        return postgres_entitlements.set_status(
            self.conn, email, status, tier=tier, actor=actor, now=now,
            expires_at=expires_at, detail=detail, expected_status=expected_status,
        )


def get_account_entitlement_repository(settings: Settings) -> AccountEntitlementRepositoryProtocol:
    """Same `settings.db_backend` selection convention as
    get_user_account_repository above."""
    backend = _normalized_backend(settings)
    if backend == "sqlite":
        return SqliteAccountEntitlementRepository(conn=_require_sqlite_connection(settings))
    if backend == "postgres":
        return PostgresAccountEntitlementRepository(conn=_require_postgres_connection(settings))
    return JsonAccountEntitlementRepository(cache_dir=settings.cache_dir)


# --- User preferences repository — Theming + Typography release. The
# signed-in account's saved theme (System / Dark / Light). Same three-
# backend shape and ambient backend selection as UserAccountRepository
# above, including a zero-configuration JSON store for local dev (one
# `user_preferences.json` file under settings.cache_dir, keyed by
# normalized email). Readers call it once per browser session, never per
# rerun, and close() it when done: each factory call opens its own
# database connection.

class UserPreferencesRepositoryProtocol(Protocol):
    def get_preferences(self, email: str) -> UserPreferences | None: ...
    def set_theme_preference(self, email: str, theme_preference: str, now: str) -> None: ...
    def close(self) -> None: ...


def _user_preferences_json_path(cache_dir: Path) -> Path:
    return cache_dir / "user_preferences.json"


@dataclass(frozen=True)
class JsonUserPreferencesRepository:
    cache_dir: Path

    def _load(self) -> dict[str, dict]:
        path = _user_preferences_json_path(self.cache_dir)
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def get_preferences(self, email: str) -> UserPreferences | None:
        normalized_email = email.strip().lower()
        record = self._load().get(normalized_email)
        if record is None or not is_theme_preference(record.get("theme_preference")):
            return None
        return UserPreferences(email=normalized_email, theme_preference=record["theme_preference"], updated_at=record["updated_at"])

    def set_theme_preference(self, email: str, theme_preference: str, now: str) -> None:
        if not is_theme_preference(theme_preference):
            raise ValueError(f"unknown theme preference: {theme_preference!r}")
        records = self._load()
        records[email.strip().lower()] = {"theme_preference": theme_preference, "updated_at": now}
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        _user_preferences_json_path(self.cache_dir).write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")

    def close(self) -> None:
        return None


@dataclass(frozen=True)
class SqliteUserPreferencesRepository:
    conn: sqlite3.Connection

    def get_preferences(self, email: str) -> UserPreferences | None:
        return sqlite_user_preferences.get_preferences(self.conn, email)

    def set_theme_preference(self, email: str, theme_preference: str, now: str) -> None:
        sqlite_user_preferences.set_theme_preference(self.conn, email, theme_preference, now)

    def close(self) -> None:
        self.conn.close()


@dataclass(frozen=True)
class PostgresUserPreferencesRepository:
    conn: psycopg.Connection

    def get_preferences(self, email: str) -> UserPreferences | None:
        return postgres_user_preferences.get_preferences(self.conn, email)

    def set_theme_preference(self, email: str, theme_preference: str, now: str) -> None:
        postgres_user_preferences.set_theme_preference(self.conn, email, theme_preference, now)

    def close(self) -> None:
        self.conn.close()


def get_user_preferences_repository(settings: Settings) -> UserPreferencesRepositoryProtocol:
    backend = _normalized_backend(settings)
    if backend == "sqlite":
        return SqliteUserPreferencesRepository(conn=_require_sqlite_connection(settings))
    if backend == "postgres":
        return PostgresUserPreferencesRepository(conn=_require_postgres_connection(settings))
    return JsonUserPreferencesRepository(cache_dir=settings.cache_dir)


# --- Agent store repository — Agent Observability and Shadow Mode. The
# seven agent tables (Postgres V24 / SQLite V22) that replace the agent's
# ephemeral local JSON files (blocker E5). Unlike every other repository
# here there is deliberately NO JSON implementation: an agent run must be
# durable and shared with the dashboard, so JSON persistence is refused
# outright. SQLite serves local development and the test suites; a live
# or shadow run additionally requires Postgres, enforced in
# scripts/research_agent_worker.py's own startup check.

class AgentStoreRepositoryProtocol(Protocol):
    def start_run(self, run: AgentRun) -> None: ...
    def complete_run(self, run_id: str, *, status: str, completed_at: str, considered: int = 0, sessions: int = 0,
                     decisions: int = 0, errors: int = 0, cost_usd: str | None = None) -> None: ...
    def latest_run(self) -> AgentRun | None: ...
    def active_runs(self) -> tuple[AgentRun, ...]: ...
    def latest_heartbeat_at(self, run_id: str) -> str | None: ...
    def enqueue_job(self, job: AgentJob) -> bool: ...
    def claim_job(self, *, mode: str, now: str, lease_expires_at: str, worker_instance: str) -> AgentJob | None: ...
    def finish_job(self, job_id: str, *, state: str, now: str, last_error_code: str | None = None,
                   next_attempt_at: str | None = None, expected_worker: str | None = None) -> bool: ...
    def reclaim_expired_leases(self, *, now: str) -> int: ...
    def get_job(self, job_id: str) -> AgentJob | None: ...
    def count_jobs_by_state(self, *, since: str | None = None) -> dict[str, int]: ...
    def count_packets_since(self, *, since: str) -> int: ...
    def save_packet(self, packet: AgentPacket) -> None: ...
    def record_decision(self, decision: AgentDecisionRow) -> None: ...
    def append_audit_events(self, events: Sequence[AgentAuditRow]) -> None: ...
    def list_decisions(self, **filters) -> tuple[DecisionListRow, ...]: ...
    def count_matching_decisions(self, **filters) -> int: ...
    def distinct_issuers(self) -> tuple[str, ...]: ...
    def distinct_event_types(self) -> tuple[str, ...]: ...
    def count_decisions(self, *, since: str | None = None) -> dict[str, int]: ...
    def get_packet(self, packet_id: str) -> AgentPacket | None: ...
    def get_decision(self, packet_id: str) -> AgentDecisionRow | None: ...
    def audit_events_for_packet(self, packet_id: str) -> tuple[AgentAuditRow, ...]: ...
    def describe_database(self) -> tuple[int | None, tuple[str, ...]]: ...
    def get_control(self) -> AgentControl | None: ...
    def set_mode_override(self, *, mode: str | None, reason: str | None, updated_by: str | None,
                          now: str) -> None: ...
    def close(self) -> None: ...


@dataclass(frozen=True)
class _AgentStoreRepository:
    """Thin delegation to whichever module this backend selected. Both
    modules expose the same function names, so the body is identical —
    the modules themselves stay independent implementations."""
    conn: Any
    module: Any

    def start_run(self, run: AgentRun) -> None:
        self.module.start_run(self.conn, run)

    def complete_run(self, run_id: str, **kwargs) -> None:
        self.module.complete_run(self.conn, run_id, **kwargs)

    def latest_run(self) -> AgentRun | None:
        return self.module.latest_run(self.conn)

    def active_runs(self) -> tuple[AgentRun, ...]:
        return self.module.active_runs(self.conn)

    def latest_heartbeat_at(self, run_id: str) -> str | None:
        return self.module.latest_heartbeat_at(self.conn, run_id)

    def enqueue_job(self, job: AgentJob) -> bool:
        return self.module.enqueue_job(self.conn, job)

    def claim_job(self, **kwargs) -> AgentJob | None:
        return self.module.claim_job(self.conn, **kwargs)

    def finish_job(self, job_id: str, **kwargs) -> bool:
        return self.module.finish_job(self.conn, job_id, **kwargs)

    def reclaim_expired_leases(self, **kwargs) -> int:
        return self.module.reclaim_expired_leases(self.conn, **kwargs)

    def get_job(self, job_id: str) -> AgentJob | None:
        return self.module.get_job(self.conn, job_id)

    def count_jobs_by_state(self, **kwargs) -> dict[str, int]:
        return self.module.count_jobs_by_state(self.conn, **kwargs)

    def count_packets_since(self, **kwargs) -> int:
        return self.module.count_packets_since(self.conn, **kwargs)

    def save_packet(self, packet: AgentPacket) -> None:
        self.module.save_packet(self.conn, packet)

    def record_decision(self, decision: AgentDecisionRow) -> None:
        self.module.record_decision(self.conn, decision)

    def append_audit_events(self, events: Sequence[AgentAuditRow]) -> None:
        self.module.append_audit_events(self.conn, events)

    def list_decisions(self, **filters) -> tuple[DecisionListRow, ...]:
        return self.module.list_decisions(self.conn, **filters)

    def count_matching_decisions(self, **filters) -> int:
        return self.module.count_matching_decisions(self.conn, **filters)

    def distinct_issuers(self) -> tuple[str, ...]:
        return self.module.distinct_issuers(self.conn)

    def distinct_event_types(self) -> tuple[str, ...]:
        return self.module.distinct_event_types(self.conn)

    def count_decisions(self, **kwargs) -> dict[str, int]:
        return self.module.count_decisions(self.conn, **kwargs)

    def get_packet(self, packet_id: str) -> AgentPacket | None:
        return self.module.get_packet(self.conn, packet_id)

    def get_decision(self, packet_id: str) -> AgentDecisionRow | None:
        return self.module.get_decision(self.conn, packet_id)

    def audit_events_for_packet(self, packet_id: str) -> tuple[AgentAuditRow, ...]:
        return self.module.audit_events_for_packet(self.conn, packet_id)

    def describe_database(self) -> tuple[int | None, tuple[str, ...]]:
        return self.module.describe_database(self.conn)

    def get_control(self) -> AgentControl | None:
        return self.module.get_control(self.conn)

    def set_mode_override(self, **kwargs) -> None:
        self.module.set_mode_override(self.conn, **kwargs)

    def close(self) -> None:
        self.conn.close()


def get_agent_store_repository(settings: Settings) -> AgentStoreRepositoryProtocol:
    """SQLite for local development and tests, Postgres for anything live.
    The JSON backend is refused: agent records must be durable and visible
    to the dashboard, which a per-process file can never be."""
    backend = _normalized_backend(settings)
    if backend == "sqlite":
        return _AgentStoreRepository(conn=_require_sqlite_connection(settings), module=sqlite_agent_store)
    if backend == "postgres":
        return _AgentStoreRepository(conn=_require_postgres_connection(settings), module=postgres_agent_store)
    raise BackendConfigurationError(
        "The agent store requires EDGE_DB_BACKEND=sqlite (local development) or =postgres (live). "
        "JSON agent persistence is refused: agent runs must be durable and shared with the dashboard."
    )


# Open-beta feedback (design/DECISIONS.md) — same JSON-fallback shape as
# UserAccountRepositoryProtocol above: a single `feedback_submissions.json`
# file under `settings.cache_dir`, a dict keyed by normalized email.
# Exactly one repository class uses this store, so (matching the
# user-account precedent immediately above) a dedicated module would be
# pure indirection.

class FeedbackRepositoryProtocol(Protocol):
    def get_submission(self, email: str) -> FeedbackSubmission | None: ...
    def list_submissions(self) -> list[FeedbackSubmission]: ...
    def submit_feedback(
        self,
        email: str,
        display_name: str | None,
        role: FeedbackRole,
        tracking_workflow: FeedbackTrackingWorkflow,
        tracking_workflow_other: str | None,
        primary_interest: FeedbackPrimaryInterest,
        weekly_value_feedback: str | None,
        now: str,
    ) -> None: ...


def _feedback_submissions_json_path(cache_dir: Path) -> Path:
    return cache_dir / "feedback_submissions.json"


def _load_json_feedback_submissions(cache_dir: Path) -> dict[str, FeedbackSubmission]:
    path = _feedback_submissions_json_path(cache_dir)
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {
        email: FeedbackSubmission(
            email=email,
            display_name=record.get("display_name"),
            submitted_at=record["submitted_at"],
            role=FeedbackRole(record["role"]),
            tracking_workflow=FeedbackTrackingWorkflow(record["tracking_workflow"]),
            tracking_workflow_other=record.get("tracking_workflow_other"),
            primary_interest=FeedbackPrimaryInterest(record["primary_interest"]),
            weekly_value_feedback=record.get("weekly_value_feedback"),
        )
        for email, record in raw.items()
    }


def _save_json_feedback_submissions(cache_dir: Path, submissions: dict[str, FeedbackSubmission]) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        email: {
            "display_name": submission.display_name,
            "submitted_at": submission.submitted_at,
            "role": submission.role.value,
            "tracking_workflow": submission.tracking_workflow.value,
            "tracking_workflow_other": submission.tracking_workflow_other,
            "primary_interest": submission.primary_interest.value,
            "weekly_value_feedback": submission.weekly_value_feedback,
        }
        for email, submission in submissions.items()
    }
    _feedback_submissions_json_path(cache_dir).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8",
    )


@dataclass(frozen=True)
class JsonFeedbackRepository:
    cache_dir: Path

    def get_submission(self, email: str) -> FeedbackSubmission | None:
        return _load_json_feedback_submissions(self.cache_dir).get(email.strip().lower())

    def list_submissions(self) -> list[FeedbackSubmission]:
        submissions = _load_json_feedback_submissions(self.cache_dir)
        return sorted(submissions.values(), key=lambda submission: submission.submitted_at, reverse=True)

    def submit_feedback(
        self,
        email: str,
        display_name: str | None,
        role: FeedbackRole,
        tracking_workflow: FeedbackTrackingWorkflow,
        tracking_workflow_other: str | None,
        primary_interest: FeedbackPrimaryInterest,
        weekly_value_feedback: str | None,
        now: str,
    ) -> None:
        normalized_email = email.strip().lower()
        submissions = _load_json_feedback_submissions(self.cache_dir)
        submissions[normalized_email] = FeedbackSubmission(
            email=normalized_email, display_name=display_name, submitted_at=now, role=role,
            tracking_workflow=tracking_workflow, tracking_workflow_other=tracking_workflow_other,
            primary_interest=primary_interest, weekly_value_feedback=weekly_value_feedback,
        )
        _save_json_feedback_submissions(self.cache_dir, submissions)


@dataclass(frozen=True)
class SqliteFeedbackRepository:
    conn: sqlite3.Connection

    def get_submission(self, email: str) -> FeedbackSubmission | None:
        return sqlite_feedback.get_submission(self.conn, email)

    def list_submissions(self) -> list[FeedbackSubmission]:
        return sqlite_feedback.list_submissions(self.conn)

    def submit_feedback(
        self,
        email: str,
        display_name: str | None,
        role: FeedbackRole,
        tracking_workflow: FeedbackTrackingWorkflow,
        tracking_workflow_other: str | None,
        primary_interest: FeedbackPrimaryInterest,
        weekly_value_feedback: str | None,
        now: str,
    ) -> None:
        sqlite_feedback.submit_feedback(
            self.conn, email, display_name, role, tracking_workflow,
            tracking_workflow_other, primary_interest, weekly_value_feedback, now,
        )


@dataclass(frozen=True)
class PostgresFeedbackRepository:
    conn: psycopg.Connection

    def get_submission(self, email: str) -> FeedbackSubmission | None:
        return postgres_feedback.get_submission(self.conn, email)

    def list_submissions(self) -> list[FeedbackSubmission]:
        return postgres_feedback.list_submissions(self.conn)

    def submit_feedback(
        self,
        email: str,
        display_name: str | None,
        role: FeedbackRole,
        tracking_workflow: FeedbackTrackingWorkflow,
        tracking_workflow_other: str | None,
        primary_interest: FeedbackPrimaryInterest,
        weekly_value_feedback: str | None,
        now: str,
    ) -> None:
        postgres_feedback.submit_feedback(
            self.conn, email, display_name, role, tracking_workflow,
            tracking_workflow_other, primary_interest, weekly_value_feedback, now,
        )


def get_feedback_repository(settings: Settings) -> FeedbackRepositoryProtocol:
    """Same `settings.db_backend` selection convention as
    get_user_account_repository above."""
    backend = _normalized_backend(settings)
    if backend == "sqlite":
        return SqliteFeedbackRepository(conn=_require_sqlite_connection(settings))
    if backend == "postgres":
        return PostgresFeedbackRepository(conn=_require_postgres_connection(settings))
    return JsonFeedbackRepository(cache_dir=settings.cache_dir)

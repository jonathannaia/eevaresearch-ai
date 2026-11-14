"""The filing API's repository adapter over Eeva's existing persistence.

Reuse, not a parallel store. This adds no table, no schema, no second
source of truth and no ORM: it implements `FilingReadRepository` by
calling `src.data_access.state_db.candidate_repository.
query_candidates_page()` and `get_candidate()` — the modules that
already own the `candidates` / `filing_events` schema.

--- Which backend, and why only this one ---

`Settings.db_backend` selects between three backends, and they are not
interchangeable for this API:

  * **sqlite** — supported. Filters, ordering and the limit all
    execute in SQL.
  * **postgres** — supported, by a SEPARATE adapter over the separate
    `src.data_access.postgres_state_db` package: the paramstyle differs
    (`%s` rather than `?`) and `psycopg` rows are not `sqlite3.Row`.
    Verified against a real server — PostgreSQL 16.16 in a disposable
    loopback-only local container — by
    tests/test_filing_read_api_postgres_adapter.py and
    tests/test_filing_read_api_postgres_read_role.py. Those tests SKIP
    when no such server is reachable, so a green run that reports them
    skipped is not evidence; read the skip count.
  * **json** — NOT implementable to requirement 3, and this is a
    property of the backend rather than a gap in this module. The JSON
    store is a file of records with no query engine, so filtering and
    ordering can only happen in Python after loading the file. An
    adapter over it would satisfy the API's behaviour and violate its
    performance contract, so it is deliberately absent rather than
    quietly provided.

A caller that reaches `build_repository` with an unsupported backend
gets a typed error naming the backend, not a silent fallback.

--- Source-name matching ---

What is established: for the source names this project currently uses
— "SEC EDGAR", "OpenDART / DART", "EDINET", all pure ASCII — matching
is case-insensitive, and that is VERIFIED on both backends against a
real database rather than inferred. A test asserts the registry's
values really are ASCII, so the verified range covers every value a
caller can supply today.

What is NOT established: behaviour for a source name containing
non-ASCII letters. There, matching is BACKEND- AND
COLLATION-DEPENDENT and this code specifies nothing about it — not
case-insensitivity, and not exact matching either. The three
implementations fold different amounts of Unicode: Python
`str.casefold()` (the in-memory repository) folds the full range;
SQLite `COLLATE NOCASE` folds ASCII A-Z only; Postgres `lower()`
follows the database's collation, which is a property of the server.
Tests record the observed divergence; none of it is promised to a
caller, and it is not portable between servers. If a non-ASCII source
name is ever introduced, the behaviour has to be defined and tested
then — it is not covered by anything here.

--- Tables the two endpoints read ---

Measured, not assumed: the list path reads `candidates` and
`filing_events`; the detail path reads those two AND
`state_transitions`, because the single-record read loads transition
history. Three tables out of the schema's 43. A role granted SELECT on
only the first two serves `/v1/filings` and makes
`/v1/filings/{id}` fail — which surfaces as a 500, not a 403 — and
tests/test_filing_read_api_postgres_read_role.py asserts exactly that
rather than trusting a reading of the code.

--- Ordering cost, and why no index is added here ---

Filters and the limit execute in SQL: the database applies every
`WHERE` clause and returns at most `limit + 1` rows. The ORDER BY does
NOT currently use an index. `EXPLAIN QUERY PLAN` reports
`USE TEMP B-TREE FOR ORDER BY` for every shape measured — unfiltered,
filtered on an indexed column, filtered on an unindexed one, and the
keyset continuation — so each page sorts the matching set.

An index would not straightforwardly fix this, and it is worth being
precise about why: the order is `(filing_events.rcept_dt,
candidates.id)`, which spans two tables. **An index on `filing_events`
alone cannot satisfy it**, because the second sort key lives on the
other side of the join; SQLite can at best use such an index to scan
`filing_events` in date order and would still need to resolve and order
the candidate side. The Postgres plan was NOT measured — the verification
run exercised correctness, not cost — so no statement here, favourable
or otherwise, applies to it. Any real fix is a design decision — a composite
index plus a chosen join order, or carrying the date onto `candidates`
— with write-path consequences.

So: no index is created, no column is denormalized, and no migration is
performed by this module or its tests. The candidates listed in the
branch report are UNVERIFIED — none has been built or measured, and the
only measurements taken are on a 12-47 record synthetic fixture, which
supports no performance claim whatsoever.

--- What this module does not do ---

No writes. `FilingReadRepository` has two methods, both reads, and this
adapter implements exactly those. Nothing here migrates a schema,
creates a database, or opens a connection of its own: a connection is
passed in, and its lifetime belongs to the caller.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import TYPE_CHECKING

from src.api.contracts import FilingListQuery, FilingSortOrder
from src.api.repository import FilingReadRepository
from src.data_access.postgres_state_db import (
    candidate_repository as postgres_candidate_repository,
)
from src.data_access.state_db import candidate_repository
from src.models.models import CandidateSignal

if TYPE_CHECKING:  # pragma: no cover - typing only
    import psycopg

SUPPORTED_BACKENDS: tuple[str, ...] = ("sqlite", "postgres")


class UnsupportedBackendError(Exception):
    """Raised for a backend this adapter does not implement. Names the
    backend and the supported set, in the same fail-closed style as the
    repository's other configuration errors."""


@dataclass(frozen=True)
class StateDbFilingRepository(FilingReadRepository):
    """Reads filings from an existing SQLite state database.

    `connection` is borrowed, never closed here. The adapter holds no
    state of its own, so it is safe to construct per request."""

    connection: sqlite3.Connection

    def list_filings(self, query: FilingListQuery, fetch: int) -> list[CandidateSignal]:
        """One page, with every filter and the ordering done in SQL.

        `fetch` is the service's `limit + 1`, passed straight through as
        the SQL LIMIT so the database never returns more rows than the
        service can use."""
        cursor = query.cursor
        return candidate_repository.query_candidates_page(
            self.connection,
            descending=query.order is FilingSortOrder.FILED_AT_DESC,
            limit=fetch,
            cursor_rcept_dt=cursor.filed_at if cursor else None,
            cursor_candidate_id=cursor.filing_id if cursor else None,
            source=query.source_name or None,
            status=query.status.value if query.status else None,
            extraction_state=query.extraction_state.value if query.extraction_state else None,
            translation_state=query.translation_state.value if query.translation_state else None,
            theme_slug=query.theme_slug or None,
            stock_code=query.stock_code or None,
            filed_from=query.filed_from or None,
            filed_to=query.filed_to or None,
        )

    def get_filing(self, filing_id: str) -> CandidateSignal | None:
        """One filing by its stable id, straight from the existing
        single-record read path — which does populate `state_history`,
        though the projection does not expose it."""
        return candidate_repository.get_candidate(self.connection, filing_id)


@dataclass(frozen=True)
class PostgresFilingRepository(FilingReadRepository):
    """Reads filings from an existing Postgres state database.

    The twin of `StateDbFilingRepository`, over the separate
    `postgres_state_db` package. Same borrowed-connection rule: the
    connection's lifetime belongs to the caller, and nothing here
    commits, migrates or writes.

    The argument mapping below is deliberately identical to the SQLite
    adapter's, so list/detail projection parity is a property of one
    shared service path rather than of two hand-matched translations:
    both adapters return `CandidateSignal` objects to the same service,
    which applies the projection.

    **Unverified against a real server** — see the module docstring."""

    connection: "psycopg.Connection"

    def list_filings(self, query: FilingListQuery, fetch: int) -> list[CandidateSignal]:
        """One page, with every filter and the ordering done in SQL.

        `fetch` is the service's `limit + 1`, passed through as the SQL
        LIMIT."""
        cursor = query.cursor
        return postgres_candidate_repository.query_candidates_page(
            self.connection,
            descending=query.order is FilingSortOrder.FILED_AT_DESC,
            limit=fetch,
            cursor_rcept_dt=cursor.filed_at if cursor else None,
            cursor_candidate_id=cursor.filing_id if cursor else None,
            source=query.source_name or None,
            status=query.status.value if query.status else None,
            extraction_state=query.extraction_state.value if query.extraction_state else None,
            translation_state=query.translation_state.value if query.translation_state else None,
            theme_slug=query.theme_slug or None,
            stock_code=query.stock_code or None,
            filed_from=query.filed_from or None,
            filed_to=query.filed_to or None,
        )

    def get_filing(self, filing_id: str) -> CandidateSignal | None:
        """One filing by its stable id, from the existing single-record
        read path — which populates `state_history`, though the
        projection does not expose it."""
        return postgres_candidate_repository.get_candidate(self.connection, filing_id)


_ADAPTERS: dict[str, type[FilingReadRepository]] = {
    "sqlite": StateDbFilingRepository,
    "postgres": PostgresFilingRepository,
}


def build_repository(
    backend: str,
    connection: "sqlite3.Connection | psycopg.Connection",
) -> FilingReadRepository:
    """The one construction path, so an unsupported backend fails here
    rather than at the first query.

    The connection must already match the backend named; this function
    does not open one, and deliberately does not sniff the object's
    type to guess. Opening the Postgres connection is the caller's job,
    and WHICH call it uses matters — see the read-only boundary note in
    the branch report: `postgres_state_db.connection.connect()` runs no
    schema, while the shared `backend_factory` runs `migrate()`, a DDL
    write that a read-only API must not perform."""
    normalized = (backend or "").strip().lower()
    adapter = _ADAPTERS.get(normalized)
    if adapter is None:
        raise UnsupportedBackendError(
            f"the filing read API has no repository adapter for backend {normalized!r}; "
            f"supported: {', '.join(SUPPORTED_BACKENDS)}"
        )
    return adapter(connection=connection)

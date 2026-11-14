"""The filing API's repository adapter over Eeva's existing persistence.

Reuse, not a parallel store. This adds no table, no schema, no second
source of truth and no ORM: it implements `FilingReadRepository` by
calling `src.data_access.state_db.candidate_repository.
query_candidates_page()` and `get_candidate()` — the modules that
already own the `candidates` / `filing_events` schema.

--- Which backend, and why only this one ---

`Settings.db_backend` selects between three backends, and they are not
interchangeable for this API:

  * **sqlite** — supported here. Filters, ordering and the limit all
    execute in SQL, which is what requirement 3 asks for.
  * **postgres** — NOT implemented. The SQL is nearly identical but the
    paramstyle differs (`%s` rather than `?`) and `psycopg` rows are
    not `sqlite3.Row`, so it needs its own adapter plus a reachable
    database process. Starting one is outside the current
    authorization.
  * **json** — NOT implementable to requirement 3, and this is a
    property of the backend rather than a gap in this module. The JSON
    store is a file of records with no query engine, so filtering and
    ordering can only happen in Python after loading the file. An
    adapter over it would satisfy the API's behaviour and violate its
    performance contract, so it is deliberately absent rather than
    quietly provided.

A caller that reaches `build_repository` with a non-sqlite backend gets
a typed error naming the backend, not a silent fallback.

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
the candidate side. Any real fix is a design decision — a composite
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

from src.api.contracts import FilingListQuery, FilingSortOrder
from src.api.repository import FilingReadRepository
from src.data_access.state_db import candidate_repository
from src.models.models import CandidateSignal

SUPPORTED_BACKENDS: tuple[str, ...] = ("sqlite",)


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


def build_repository(backend: str, connection: sqlite3.Connection) -> StateDbFilingRepository:
    """The one construction path, so an unsupported backend fails here
    rather than at the first query."""
    normalized = (backend or "").strip().lower()
    if normalized not in SUPPORTED_BACKENDS:
        raise UnsupportedBackendError(
            f"the filing read API has no repository adapter for backend {normalized!r}; "
            f"supported: {', '.join(SUPPORTED_BACKENDS)}"
        )
    return StateDbFilingRepository(connection=connection)

"""Postgres-backed CandidateSignal storage — the isolated Postgres
counterpart to src/data_access/state_db/candidate_repository.py,
mirrored symbol-for-symbol. See that module's own docstring for the
full read-modify-write and optimistic-concurrency rationale; only
genuine Postgres differences are noted here: `%s` placeholders,
dict-row access (via connection.py's row_factory), and this module's
own independent reproduction — never an assumed inheritance — of
Durable-State Phase 3B-0's single-outer-transaction candidate-batch
contract.

Deliberate divergence preserved from the SQLite module: functions here
never catch psycopg errors — a database failure propagates as a real
exception rather than becoming an empty result."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

import psycopg

from src.data_access.postgres_state_db import filing_event_repository
from src.data_access.postgres_state_db.connection import transaction
from src.models.models import (
    CandidateSignal,
    CandidateStatus,
    EvidenceLocation,
    ExcerptQuality,
    ExtractionState,
    FilingEvent,
    FlagReason,
    LocationKind,
    StateTransition,
    Translation,
    TranslationState,
)


@dataclass(frozen=True)
class UpdateOutcome:
    """Result of an optimistic-locking update attempt — always returned,
    never raised, matching state_db/candidate_repository.py's own
    UpdateOutcome contract exactly.

    status is one of:
      "updated"   — the write succeeded; `current` is the new record.
      "conflict"  — `expected_version` didn't match the stored version;
                    the newer stored record is returned UNCHANGED in
                    `current` — the caller's update was never applied.
      "not_found" — no candidate with this id exists; `current` is None.
    """

    status: str
    current: CandidateSignal | None


def _translation_to_json(translation: Translation | None) -> str | None:
    return json.dumps(asdict(translation)) if translation is not None else None


def _translation_from_json(raw: str | None) -> Translation | None:
    return Translation(**json.loads(raw)) if raw else None


def _flag_reason_to_json(reason: FlagReason | None) -> str | None:
    return json.dumps(asdict(reason)) if reason is not None else None


def _flag_reason_from_json(raw: str | None) -> FlagReason | None:
    if not raw:
        return None
    d = json.loads(raw)
    return FlagReason(
        category=d.get("category", ""), matched_terms=tuple(d.get("matched_terms", ())),
        score_inputs=tuple(d.get("score_inputs", ())), human_readable_reason=d.get("human_readable_reason", ""),
        source_detail=d.get("source_detail", ""),
    )


def _evidence_location_to_json(location: EvidenceLocation | None) -> str | None:
    return json.dumps(asdict(location)) if location is not None else None


def _evidence_location_from_json(raw: str | None) -> EvidenceLocation | None:
    if not raw:
        return None
    d = json.loads(raw)
    return EvidenceLocation(
        kind=LocationKind(d.get("kind", LocationKind.UNAVAILABLE.value)),
        page=d.get("page"), section=d.get("section"), table=d.get("table"), paragraph_index=d.get("paragraph_index"),
    )


def _row_to_candidate(conn: psycopg.Connection, row) -> CandidateSignal:
    filing = filing_event_repository.get_filing_event(
        conn, row["source"], row["filing_corp_code"], row["filing_rcept_no"]
    )
    if filing is None:
        raise LookupError(
            f"candidate {row['id']!r} references a missing filing_events row "
            f"({row['source']!r}, {row['filing_corp_code']!r}, {row['filing_rcept_no']!r}) — "
            "this indicates a foreign-key/data-integrity problem, not an absent candidate."
        )
    history_rows = conn.execute(
        "SELECT status, at, detail FROM state_transitions WHERE candidate_id = %s ORDER BY id ASC",
        (row["id"],),
    ).fetchall()
    state_history = [
        StateTransition(status=CandidateStatus(h["status"]), at=h["at"], detail=h["detail"])
        for h in history_rows
    ]
    return CandidateSignal(
        id=row["id"],
        filing=filing,
        matched_rules=json.loads(row["matched_rules_json"]),
        confidence=row["confidence"],
        status=CandidateStatus(row["status"]),
        extraction_state=ExtractionState(row["extraction_state"]),
        translation_state=TranslationState(row["translation_state"]),
        excerpt_quality=ExcerptQuality(row["excerpt_quality"]),
        excerpt_original=row["excerpt_original"],
        title_translation=_translation_from_json(row["title_translation_json"]),
        excerpt_translation=_translation_from_json(row["excerpt_translation_json"]),
        reviewed_at=row["reviewed_at"],
        reviewed_note=row["reviewed_note"],
        state_history=state_history,
        materiality_assessment=row["materiality_assessment"],
        excerpt_supplemental=row["excerpt_supplemental"],
        excerpt_retrieved_at=row["excerpt_retrieved_at"],
        flag_reason=_flag_reason_from_json(row["flag_reason_json"]),
        evidence_location=_evidence_location_from_json(row["evidence_location_json"]),
        evidence_source_member=row["evidence_source_member"],
        translation_failure_category=row["translation_failure_category"],
        translation_failure_reason=row["translation_failure_reason"],
        translation_failure_at=row["translation_failure_at"],
        translation_retry_count=row["translation_retry_count"],
        translation_next_retry_at=row["translation_next_retry_at"],
        published_by=row["published_by"],
    )


def get_candidate(conn: psycopg.Connection, candidate_id: str) -> CandidateSignal | None:
    row = conn.execute("SELECT * FROM candidates WHERE id = %s", (candidate_id,)).fetchone()
    return _row_to_candidate(conn, row) if row is not None else None


def get_candidate_version(conn: psycopg.Connection, candidate_id: str) -> int | None:
    row = conn.execute("SELECT version FROM candidates WHERE id = %s", (candidate_id,)).fetchone()
    return row["version"] if row is not None else None


def load_candidate_created_at(conn: psycopg.Connection, source: str) -> dict[str, str]:
    """candidate_id -> the row's own `created_at`, for one source.

    CandidateSignal deliberately does not carry this column (it is row
    bookkeeping, not part of the signal), but the agent scheduler orders
    its backlog by it, so it is exposed here as a cheap bulk read rather
    than by widening the model."""
    rows = conn.execute("SELECT id, created_at FROM candidates WHERE source = %s", (source,)).fetchall()
    return {row["id"]: row["created_at"] for row in rows}


def _row_to_candidate_from_lookups(
    row, filing: FilingEvent, state_history: list[StateTransition],
) -> CandidateSignal:
    """Same field mapping as `_row_to_candidate` above, but takes the
    filing and state-history it needs as already-fetched arguments
    instead of querying for them itself — the batched-read counterpart
    `load_candidates()` uses below. `_row_to_candidate` itself is left
    unchanged and still used by `get_candidate()` (a genuine single-row
    lookup has no N+1 to avoid)."""
    return CandidateSignal(
        id=row["id"],
        filing=filing,
        matched_rules=json.loads(row["matched_rules_json"]),
        confidence=row["confidence"],
        status=CandidateStatus(row["status"]),
        extraction_state=ExtractionState(row["extraction_state"]),
        translation_state=TranslationState(row["translation_state"]),
        excerpt_quality=ExcerptQuality(row["excerpt_quality"]),
        excerpt_original=row["excerpt_original"],
        title_translation=_translation_from_json(row["title_translation_json"]),
        excerpt_translation=_translation_from_json(row["excerpt_translation_json"]),
        reviewed_at=row["reviewed_at"],
        reviewed_note=row["reviewed_note"],
        state_history=state_history,
        materiality_assessment=row["materiality_assessment"],
        excerpt_supplemental=row["excerpt_supplemental"],
        excerpt_retrieved_at=row["excerpt_retrieved_at"],
        flag_reason=_flag_reason_from_json(row["flag_reason_json"]),
        evidence_location=_evidence_location_from_json(row["evidence_location_json"]),
        evidence_source_member=row["evidence_source_member"],
        translation_failure_category=row["translation_failure_category"],
        translation_failure_reason=row["translation_failure_reason"],
        translation_failure_at=row["translation_failure_at"],
        translation_retry_count=row["translation_retry_count"],
        translation_next_retry_at=row["translation_next_retry_at"],
        published_by=row["published_by"],
    )


def load_candidates(conn: psycopg.Connection, source: str) -> dict[str, CandidateSignal]:
    """Durable-State Phase 4M-3 — batched, bounded-query hydration:
    exactly 3 queries total regardless of candidate count (one for every
    candidate row, one for every filing_events row for this source, one
    for every state_transitions row across every candidate id in this
    source), replacing the previous 1 + 3*N per-candidate query pattern
    (`get_candidate()` called once per row, each doing its own
    filing_events + state_transitions lookup — see
    design/DECISIONS.md's Phase 4M-3 entry for the full performance
    rationale this responds to). Returns the identical `CandidateSignal`
    shape as before — a query-count change only, never a domain-model
    change. The filing lookup reuses `filing_event_repository.load_filing_events()`
    directly rather than a new query: every candidate's own
    `filing.source_name` already equals this function's own `source`
    argument by construction (the same invariant `upsert_new_candidates()`
    already relies on when it inserts a candidate's parent filing_events
    row first)."""
    candidate_rows = conn.execute("SELECT * FROM candidates WHERE source = %s", (source,)).fetchall()
    if not candidate_rows:
        return {}

    filings_by_key = {
        (f.corp_code, f.rcept_no): f for f in filing_event_repository.load_filing_events(conn, source)
    }

    candidate_ids = [row["id"] for row in candidate_rows]
    history_rows = conn.execute(
        "SELECT candidate_id, status, at, detail FROM state_transitions "
        "WHERE candidate_id = ANY(%s) ORDER BY candidate_id, id ASC",
        (candidate_ids,),
    ).fetchall()
    history_by_candidate_id: dict[str, list[StateTransition]] = {cid: [] for cid in candidate_ids}
    for h in history_rows:
        history_by_candidate_id[h["candidate_id"]].append(
            StateTransition(status=CandidateStatus(h["status"]), at=h["at"], detail=h["detail"])
        )

    result: dict[str, CandidateSignal] = {}
    for row in candidate_rows:
        filing = filings_by_key.get((row["filing_corp_code"], row["filing_rcept_no"]))
        if filing is None:
            raise LookupError(
                f"candidate {row['id']!r} references a missing filing_events row "
                f"({row['source']!r}, {row['filing_corp_code']!r}, {row['filing_rcept_no']!r}) — "
                "this indicates a foreign-key/data-integrity problem, not an absent candidate."
            )
        result[row["id"]] = _row_to_candidate_from_lookups(row, filing, history_by_candidate_id[row["id"]])
    return result


# --- bounded page query, for the read-only filing API ----------------------
#
# The Postgres twin of state_db/candidate_repository.query_candidates_page().
# Independently written, not generated from the SQLite version: the
# paramstyle is `%s`, and the source-name comparison is NOT a mechanical
# translation of SQLite's `COLLATE NOCASE` — see below.
#
# Ordering is over (rcept_dt, id). `rcept_dt` is the authoritative filing
# date on every source; `filing_events.filed_at` is set only for EDINET
# and NULL elsewhere. Including `id` makes the order total, so a page
# boundary inside a block of filings sharing one date is unambiguous.
#
# `state_history` is deliberately NOT populated here, exactly as in the
# SQLite twin: the read-only API projection does not expose it, and
# loading it would cost a query per row. A caller needing transition
# history uses get_candidate().

# --- Source-name matching: what is verified, and what is not ---------------
#
# VERIFIED: for every source name this project currently uses — all
# pure ASCII ("SEC EDGAR", "OpenDART / DART", "EDINET") — `source`
# matching is case-insensitive. Measured on a real Postgres server and
# on SQLite, not inferred, and a test asserts the registry's values
# really are ASCII.
#
# NOT SPECIFIED: a source name containing non-ASCII letters. Matching
# is then BACKEND- AND COLLATION-DEPENDENT, and this code promises
# nothing about it in either direction — not case-insensitive matching,
# and not exact matching. The implementations fold different amounts of
# Unicode:
#
#   * the API's in-memory repository uses Python `str.casefold()`, which
#     folds the full Unicode range ('CAFÉ' == 'café');
#   * SQLite's `COLLATE NOCASE` folds **ASCII A-Z only** ('CAFÉ' !=
#     'café');
#   * Postgres `lower()` follows the DATABASE'S COLLATION — a property
#     of the server, so not portable even between Postgres instances.
#
# Tests record that divergence rather than hiding it or asserting a
# parity that does not hold. It is unreachable with today's source
# names; introducing a non-ASCII one means defining and testing the
# behaviour at that point.
_PAGE_SELECT = """
    SELECT
        c.id AS candidate_id,
        c.matched_rules_json, c.confidence, c.status,
        c.extraction_state, c.translation_state, c.excerpt_quality,
        c.excerpt_original, c.title_translation_json, c.excerpt_translation_json,
        f.*
    FROM candidates AS c
    JOIN filing_events AS f
      ON f.source_name = c.source
     AND f.corp_code   = c.filing_corp_code
     AND f.rcept_no    = c.filing_rcept_no
"""


def query_candidates_page(
    conn: psycopg.Connection,
    *,
    descending: bool = True,
    limit: int = 25,
    cursor_rcept_dt: str | None = None,
    cursor_candidate_id: str | None = None,
    source: str | None = None,
    status: str | None = None,
    extraction_state: str | None = None,
    translation_state: str | None = None,
    theme_slug: str | None = None,
    stock_code: str | None = None,
    filed_from: str | None = None,
    filed_to: str | None = None,
) -> list[CandidateSignal]:
    """One bounded page of candidates, filtered and ordered in SQL.

    Every caller-supplied value is bound as a `%s` parameter. The only
    interpolated fragments are column names from a literal tuple and the
    direction/comparator, each chosen from two fixed alternatives by a
    boolean — never from input.

    `limit` becomes a SQL LIMIT. Pass it already incremented when the
    caller wants the extra row that distinguishes "there is another
    page" from "this page is exactly full"; this function adds none of
    its own.

    The keyset comparison is written longhand rather than as a row-value
    comparison, matching the SQLite twin so the two read the same."""
    clauses: list[str] = []
    params: list[object] = []

    # `source` uses lower() per the semantics note above; the rest are
    # case-sensitive in both backends.
    if source:
        clauses.append("lower(c.source) = lower(%s)")
        params.append(source)
    for column, value in (
        ("c.status", status),
        ("c.extraction_state", extraction_state),
        ("c.translation_state", translation_state),
        ("f.theme_slug", theme_slug),
        ("f.stock_code", stock_code),
    ):
        if value:
            clauses.append(f"{column} = %s")
            params.append(value)
    if filed_from:
        clauses.append("f.rcept_dt >= %s")
        params.append(filed_from)
    if filed_to:
        clauses.append("f.rcept_dt <= %s")
        params.append(filed_to)

    if cursor_rcept_dt is not None and cursor_candidate_id is not None:
        comparator = "<" if descending else ">"
        clauses.append(
            f"(f.rcept_dt {comparator} %s OR (f.rcept_dt = %s AND c.id {comparator} %s))"
        )
        params.extend([cursor_rcept_dt, cursor_rcept_dt, cursor_candidate_id])

    direction = "DESC" if descending else "ASC"
    sql = _PAGE_SELECT
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += f" ORDER BY f.rcept_dt {direction}, c.id {direction} LIMIT %s"
    params.append(int(limit))

    rows = conn.execute(sql, tuple(params)).fetchall()
    return [
        CandidateSignal(
            id=row["candidate_id"],
            filing=filing_event_repository._row_to_filing_event(row),
            matched_rules=json.loads(row["matched_rules_json"]),
            confidence=row["confidence"],
            status=CandidateStatus(row["status"]),
            extraction_state=ExtractionState(row["extraction_state"]),
            translation_state=TranslationState(row["translation_state"]),
            excerpt_quality=ExcerptQuality(row["excerpt_quality"]),
            excerpt_original=row["excerpt_original"],
            title_translation=_translation_from_json(row["title_translation_json"]),
            excerpt_translation=_translation_from_json(row["excerpt_translation_json"]),
            # state_history intentionally empty — see the note above.
        )
        for row in rows
    ]


def _insert_candidate(conn: psycopg.Connection, candidate: CandidateSignal, now: str) -> None:
    filing = candidate.filing
    conn.execute(
        """
        INSERT INTO candidates (
            id, source, filing_corp_code, filing_rcept_no, matched_rules_json, confidence, status,
            extraction_state, translation_state, excerpt_quality, excerpt_original,
            title_translation_json, excerpt_translation_json, reviewed_at, reviewed_note,
            materiality_assessment, excerpt_supplemental, excerpt_retrieved_at, flag_reason_json,
            evidence_location_json, evidence_source_member, translation_failure_category,
            translation_failure_reason, translation_failure_at, translation_retry_count,
            translation_next_retry_at, published_by, version, created_at, updated_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1, %s, %s)
        """,
        (
            candidate.id, filing.source_name, filing.corp_code, filing.rcept_no,
            json.dumps(list(candidate.matched_rules)), candidate.confidence, candidate.status.value,
            candidate.extraction_state.value, candidate.translation_state.value, candidate.excerpt_quality.value,
            candidate.excerpt_original, _translation_to_json(candidate.title_translation),
            _translation_to_json(candidate.excerpt_translation), candidate.reviewed_at, candidate.reviewed_note,
            candidate.materiality_assessment, candidate.excerpt_supplemental, candidate.excerpt_retrieved_at,
            _flag_reason_to_json(candidate.flag_reason), _evidence_location_to_json(candidate.evidence_location),
            candidate.evidence_source_member, candidate.translation_failure_category,
            candidate.translation_failure_reason, candidate.translation_failure_at, candidate.translation_retry_count,
            candidate.translation_next_retry_at, candidate.published_by,
            now, now,
        ),
    )
    for transition in candidate.state_history:
        conn.execute(
            "INSERT INTO state_transitions (candidate_id, status, at, detail) VALUES (%s, %s, %s, %s)",
            (candidate.id, transition.status.value, transition.at, transition.detail),
        )


def upsert_new_candidates(
    conn: psycopg.Connection, source: str, new_candidates: list[CandidateSignal],
) -> dict[str, CandidateSignal]:
    """Adds any candidate ID not already present (inserting its parent
    filing_events row first, idempotently, via
    filing_event_repository._upsert_filing_event_no_transaction — the
    transaction-free variant, so the whole batch stays inside this
    function's own single outer transaction rather than opening a nested
    one per candidate); leaves an existing entry's processing state
    untouched — same semantics as state_db/candidate_repository.py's own
    upsert_new_candidates. True batch atomicity: if any candidate in the
    batch fails, the whole transaction rolls back — every candidate/
    filing-event/state-transition row this call would have inserted,
    including for candidates processed earlier in the same batch, is
    undone; rows from before this call are untouched. Returns the full,
    current store for `source` after the operation."""
    now = datetime.now(timezone.utc).isoformat()
    with transaction(conn):
        for candidate in new_candidates:
            exists = conn.execute("SELECT 1 FROM candidates WHERE id = %s", (candidate.id,)).fetchone()
            if exists is not None:
                continue
            filing_event_repository._upsert_filing_event_no_transaction(conn, candidate.filing)
            _insert_candidate(conn, candidate, now)
    return load_candidates(conn, source)


def update_candidate(
    conn: psycopg.Connection, candidate: CandidateSignal, expected_version: int,
) -> UpdateOutcome:
    """Optimistic-locking update of one candidate's processing/review
    state. Succeeds only if `expected_version` matches the version
    currently stored — the caller must have read that version from a
    prior get_candidate()/get_candidate_version() call. A stale
    `expected_version` (someone else updated the candidate since this
    caller last read it) returns status="conflict" with the CURRENT,
    newer record — this caller's change is never applied and never
    silently overwrites the newer one. Appends any new StateTransition
    entries (state_history entries not already in the stored history, by
    (status, at, detail)) as new rows rather than rewriting history."""
    now = datetime.now(timezone.utc).isoformat()
    with transaction(conn):
        current_row = conn.execute("SELECT version FROM candidates WHERE id = %s", (candidate.id,)).fetchone()
        if current_row is None:
            return UpdateOutcome(status="not_found", current=None)

        cursor = conn.execute(
            """
            UPDATE candidates SET
                matched_rules_json = %s, confidence = %s, status = %s, extraction_state = %s,
                translation_state = %s, excerpt_quality = %s, excerpt_original = %s,
                title_translation_json = %s, excerpt_translation_json = %s, reviewed_at = %s,
                reviewed_note = %s, materiality_assessment = %s, excerpt_supplemental = %s,
                excerpt_retrieved_at = %s, flag_reason_json = %s, evidence_location_json = %s,
                evidence_source_member = %s, translation_failure_category = %s, translation_failure_reason = %s,
                translation_failure_at = %s, translation_retry_count = %s, translation_next_retry_at = %s,
                published_by = %s,
                version = version + 1, updated_at = %s
            WHERE id = %s AND version = %s
            """,
            (
                json.dumps(list(candidate.matched_rules)), candidate.confidence, candidate.status.value,
                candidate.extraction_state.value, candidate.translation_state.value,
                candidate.excerpt_quality.value, candidate.excerpt_original,
                _translation_to_json(candidate.title_translation),
                _translation_to_json(candidate.excerpt_translation), candidate.reviewed_at,
                candidate.reviewed_note, candidate.materiality_assessment,
                candidate.excerpt_supplemental, candidate.excerpt_retrieved_at,
                _flag_reason_to_json(candidate.flag_reason), _evidence_location_to_json(candidate.evidence_location),
                candidate.evidence_source_member, candidate.translation_failure_category,
                candidate.translation_failure_reason, candidate.translation_failure_at,
                candidate.translation_retry_count, candidate.translation_next_retry_at,
                candidate.published_by,
                now, candidate.id, expected_version,
            ),
        )
        if cursor.rowcount == 0:
            # id existed (checked above) but the version didn't match —
            # a genuine conflict, not a missing row. No row was touched;
            # return the current record without applying this write.
            conflict_current = get_candidate(conn, candidate.id)
            return UpdateOutcome(status="conflict", current=conflict_current)

        existing_history = conn.execute(
            "SELECT status, at, detail FROM state_transitions WHERE candidate_id = %s", (candidate.id,)
        ).fetchall()
        existing_keys = {(h["status"], h["at"], h["detail"]) for h in existing_history}
        for transition in candidate.state_history:
            key = (transition.status.value, transition.at, transition.detail)
            if key not in existing_keys:
                conn.execute(
                    "INSERT INTO state_transitions (candidate_id, status, at, detail) VALUES (%s, %s, %s, %s)",
                    (candidate.id, transition.status.value, transition.at, transition.detail),
                )

        return UpdateOutcome(status="updated", current=get_candidate(conn, candidate.id))

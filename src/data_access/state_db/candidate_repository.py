"""SQLite-backed CandidateSignal storage — the transactional replacement
target for src/data_access/dart/candidate_store.py's whole-file JSON
read-modify-write. Narrow and source-agnostic, same shared-module
convention as the JSON store it mirrors.

Deliberate divergence from the JSON store's read behavior: functions
here never catch sqlite3 errors — a database failure propagates as a
real exception rather than becoming an empty result (see this package's
own __init__.py docstring for why)."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

from src.data_access.state_db import filing_event_repository
from src.data_access.state_db.connection import transaction
from src.models.models import (
    CandidateSignal,
    CandidateStatus,
    EvidenceLocation,
    ExcerptQuality,
    ExtractionState,
    FlagReason,
    LocationKind,
    StateTransition,
    Translation,
    TranslationState,
)


@dataclass(frozen=True)
class UpdateOutcome:
    """Result of an optimistic-locking update attempt — always returned,
    never raised, matching this codebase's existing "always return a
    result, never make the caller catch an exception for an expected
    outcome" convention (CikResolutionResult, DiscoveryScanResult, etc.).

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


def _row_to_candidate(conn: sqlite3.Connection, row: sqlite3.Row) -> CandidateSignal:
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
        "SELECT status, at, detail FROM state_transitions WHERE candidate_id = ? ORDER BY id ASC",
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


def get_candidate(conn: sqlite3.Connection, candidate_id: str) -> CandidateSignal | None:
    row = conn.execute("SELECT * FROM candidates WHERE id = ?", (candidate_id,)).fetchone()
    return _row_to_candidate(conn, row) if row is not None else None


def get_candidate_version(conn: sqlite3.Connection, candidate_id: str) -> int | None:
    row = conn.execute("SELECT version FROM candidates WHERE id = ?", (candidate_id,)).fetchone()
    return row["version"] if row is not None else None


def load_candidate_created_at(conn: sqlite3.Connection, source: str) -> dict[str, str]:
    """candidate_id -> the row's own `created_at`, for one source.

    CandidateSignal deliberately does not carry this column (it is row
    bookkeeping, not part of the signal), but the agent scheduler orders
    its backlog by it, so it is exposed here as a cheap bulk read rather
    than by widening the model."""
    rows = conn.execute("SELECT id, created_at FROM candidates WHERE source = ?", (source,)).fetchall()
    return {row["id"]: row["created_at"] for row in rows}


def load_candidates(conn: sqlite3.Connection, source: str) -> dict[str, CandidateSignal]:
    rows = conn.execute("SELECT id FROM candidates WHERE source = ?", (source,)).fetchall()
    return {row["id"]: get_candidate(conn, row["id"]) for row in rows}


# --- bounded page query, for the read-only filing API ----------------------
#
# `load_candidates()` above reads every candidate for a source and then
# issues `get_candidate()` per row (two further queries each, for the
# filing event and the state transitions). That is correct for the
# callers that need whole-source dictionaries, and wrong for a paged
# API: a 25-record page would cost one scan plus 75 queries, and the
# filtering would happen in Python after loading everything.
#
# `query_candidates_page()` instead pushes the filters, the ordering and
# the limit into ONE statement, joined to filing_events so a filter or
# an ORDER BY can reference the filing's own columns.
#
# `state_history` is deliberately NOT populated by this path. The
# read-only API projection does not expose it (see src/api/service.py's
# `project`), and loading it would reintroduce a query per row. A caller
# that needs transition history must use `get_candidate()`.

# Ordering is over (rcept_dt, id). `rcept_dt` is the authoritative
# filing date on every source; `filing_events.filed_at` is a full
# timestamp set only for EDINET and NULL elsewhere, so ordering on it
# would sort most of the corpus by NULL. Including `id` makes the order
# total, so a page boundary inside a block of filings sharing one date
# is unambiguous — which is the common case, since `rcept_dt` is a date.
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
    conn: sqlite3.Connection,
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

    Every filter is applied in the WHERE clause, the order is
    `(rcept_dt, id)` in a single direction, and `limit` becomes a SQL
    LIMIT — so the database returns at most `limit` rows and the caller
    never loads a whole source to discard most of it.

    Pass `limit` already incremented by the caller when it wants the
    extra row that distinguishes "there is another page" from "this page
    is exactly full"; this function does not add one of its own.

    The keyset comparison is written out longhand rather than as a row
    value, so it does not depend on a SQLite version that supports
    `(a, b) < (?, ?)`."""
    clauses: list[str] = []
    params: list[object] = []

    # `source` is matched case-INSENSITIVELY, because that is the
    # contract the API's own in-memory repository already implements
    # (`_matches` casefolds it). Without COLLATE NOCASE the same request
    # returns a record from one repository and nothing from the other —
    # verified before this was added. The other equality filters are
    # case-sensitive in both, so they are left alone.
    #
    # Cost, recorded rather than hidden: a NOCASE comparison cannot use
    # `idx_candidates_source`, which is a BINARY-collation index. See the
    # branch report's index candidates.
    for column, value, collate in (
        ("c.source", source, " COLLATE NOCASE"),
        ("c.status", status, ""),
        ("c.extraction_state", extraction_state, ""),
        ("c.translation_state", translation_state, ""),
        ("f.theme_slug", theme_slug, ""),
        ("f.stock_code", stock_code, ""),
    ):
        if value:
            clauses.append(f"{column} = ?{collate}")
            params.append(value)
    if filed_from:
        clauses.append("f.rcept_dt >= ?")
        params.append(filed_from)
    if filed_to:
        clauses.append("f.rcept_dt <= ?")
        params.append(filed_to)

    if cursor_rcept_dt is not None and cursor_candidate_id is not None:
        comparator = "<" if descending else ">"
        clauses.append(
            f"(f.rcept_dt {comparator} ? OR (f.rcept_dt = ? AND c.id {comparator} ?))"
        )
        params.extend([cursor_rcept_dt, cursor_rcept_dt, cursor_candidate_id])

    direction = "DESC" if descending else "ASC"
    sql = _PAGE_SELECT
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += f" ORDER BY f.rcept_dt {direction}, c.id {direction} LIMIT ?"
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


def _insert_candidate(conn: sqlite3.Connection, candidate: CandidateSignal, now: str) -> None:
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
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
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
            "INSERT INTO state_transitions (candidate_id, status, at, detail) VALUES (?, ?, ?, ?)",
            (candidate.id, transition.status.value, transition.at, transition.detail),
        )


def upsert_new_candidates(
    conn: sqlite3.Connection, source: str, new_candidates: list[CandidateSignal],
) -> dict[str, CandidateSignal]:
    """Adds any candidate ID not already present (inserting its parent
    filing_events row first, idempotently, via
    filing_event_repository._upsert_filing_event_no_transaction — the
    transaction-free variant, so the whole batch stays inside this
    function's own single outer transaction rather than opening a nested
    one per candidate; see that function's own docstring); leaves an
    existing entry's processing state untouched — same semantics as
    candidate_store.upsert_new_candidates. True batch atomicity: if any
    candidate in the batch fails, the whole transaction rolls back —
    every candidate/filing-event/state-transition row this call would
    have inserted, including for candidates processed earlier in the
    same batch, is undone; rows from before this call are untouched.
    Returns the full, current store for `source` after the operation."""
    now = datetime.now(timezone.utc).isoformat()
    with transaction(conn):
        for candidate in new_candidates:
            exists = conn.execute("SELECT 1 FROM candidates WHERE id = ?", (candidate.id,)).fetchone()
            if exists is not None:
                continue
            filing_event_repository._upsert_filing_event_no_transaction(conn, candidate.filing)
            _insert_candidate(conn, candidate, now)
    return load_candidates(conn, source)


def update_candidate(
    conn: sqlite3.Connection, candidate: CandidateSignal, expected_version: int,
) -> UpdateOutcome:
    """Optimistic-locking update of one candidate's processing/review
    state. Succeeds only if `expected_version` matches the version
    currently stored — the caller must have read that version from a
    prior get_candidate()/get_candidate_version() call. A stale
    `expected_version` (someone else updated the candidate since this
    caller last read it) returns status="conflict" with the CURRENT,
    newer record — this caller's change is never applied and never
    silently overwrites the newer one. Appends any new StateTransition
    entries (state_history entries not already in the stored history,
    by (status, at, detail) — matching this codebase's "transitions are
    appended, never overwritten or replaced" rule) as new rows rather
    than rewriting history."""
    now = datetime.now(timezone.utc).isoformat()
    with transaction(conn):
        current_row = conn.execute("SELECT version FROM candidates WHERE id = ?", (candidate.id,)).fetchone()
        if current_row is None:
            return UpdateOutcome(status="not_found", current=None)

        cursor = conn.execute(
            """
            UPDATE candidates SET
                matched_rules_json = ?, confidence = ?, status = ?, extraction_state = ?,
                translation_state = ?, excerpt_quality = ?, excerpt_original = ?,
                title_translation_json = ?, excerpt_translation_json = ?, reviewed_at = ?,
                reviewed_note = ?, materiality_assessment = ?, excerpt_supplemental = ?,
                excerpt_retrieved_at = ?, flag_reason_json = ?, evidence_location_json = ?,
                evidence_source_member = ?, translation_failure_category = ?, translation_failure_reason = ?,
                translation_failure_at = ?, translation_retry_count = ?, translation_next_retry_at = ?,
                published_by = ?,
                version = version + 1, updated_at = ?
            WHERE id = ? AND version = ?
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
            # a genuine conflict, not a missing row. Roll back to undo
            # nothing (no row was touched) and return the current record.
            conflict_current = get_candidate(conn, candidate.id)
            return UpdateOutcome(status="conflict", current=conflict_current)

        existing_history = conn.execute(
            "SELECT status, at, detail FROM state_transitions WHERE candidate_id = ?", (candidate.id,)
        ).fetchall()
        existing_keys = {(h["status"], h["at"], h["detail"]) for h in existing_history}
        for transition in candidate.state_history:
            key = (transition.status.value, transition.at, transition.detail)
            if key not in existing_keys:
                conn.execute(
                    "INSERT INTO state_transitions (candidate_id, status, at, detail) VALUES (?, ?, ?, ?)",
                    (candidate.id, transition.status.value, transition.at, transition.detail),
                )

        return UpdateOutcome(status="updated", current=get_candidate(conn, candidate.id))

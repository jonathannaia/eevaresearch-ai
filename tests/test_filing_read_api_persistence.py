"""The filing read API over the REAL persistence layer.

Every response here comes from rows actually written to an isolated
SQLite state database — not from a mocked repository. The fixtures are
synthetic throughout: invented issuers, invented identifiers, invented
figures. No production data, no `data/cache/`, no network, no model
call, no listening server.

Companion to tests/test_filing_read_api.py, which exercises the same
contract over `InMemoryFilingRepository`. That file pins the API's
behaviour; this one pins that the behaviour survives a database.
"""
from __future__ import annotations

import json
import sqlite3

import pytest

from src.api import contracts as C
from src.api.auth import Principal, Scope, StaticTokenVerifier
from src.api.http import build_app
from src.api.persistence import (
    SUPPORTED_BACKENDS,
    StateDbFilingRepository,
    UnsupportedBackendError,
    build_repository,
)
from src.data_access.state_db import candidate_repository, connection, schema
from src.models.models import (
    CandidateSignal,
    CandidateStatus,
    ExcerptQuality,
    ExtractionState,
    FilingEvent,
    Translation,
    TranslationState,
)

_TOKEN = "test-token-not-a-credential"
_READER = Principal(subject="test-reader", scopes=frozenset({Scope.READ_FILINGS}))
_NOW = "2026-11-13T12:00:00+00:00"


# --- isolated synthetic database -----------------------------------------


@pytest.fixture
def db() -> sqlite3.Connection:
    """An isolated, in-memory state database at the current schema.

    In-memory, so nothing touches the developer's real state file and no
    database process is required."""
    conn = connection.connect_in_memory()
    schema.migrate(conn)
    return conn


def _filing(
    rcept_no: str,
    *,
    rcept_dt: str = "2026-08-17",
    source_name: str = "SEC EDGAR",
    corp_name: str = "Example Semiconductor",
    stock_code: str = "EXSC",
    report_nm: str = "8-K",
    theme_slug: str = "ai-buildout",
    original_language: str = "English",
) -> FilingEvent:
    """SYNTHETIC. Invented issuer, invented accession number."""
    return FilingEvent(
        rcept_no=rcept_no,
        # Deliberately not embedded in `source_url` below: the EDGAR URL
        # shape normally contains the CIK, which would make "the join
        # key must not appear in the response" untestable by value.
        corp_code="INTERNAL-JOIN-KEY-0001",
        corp_name=corp_name,
        stock_code=stock_code,
        report_nm=report_nm,
        rcept_dt=rcept_dt,
        flr_nm=corp_name,
        pblntf_ty="8-K",
        theme_slug=theme_slug,
        subtheme_slug="compute",
        source_url=f"https://www.sec.gov/Archives/edgar/data/EXAMPLE/{rcept_no}/",
        retrieved_at=_NOW,
        source_name=source_name,
        original_language=original_language,
    )


def _candidate(
    candidate_id: str,
    filing: FilingEvent,
    *,
    status: CandidateStatus = CandidateStatus.NEW_FILING_EVENT,
    extraction_state: ExtractionState = ExtractionState.EXTRACTED,
    translation_state: TranslationState = TranslationState.NOT_REQUESTED,
    excerpt_quality: ExcerptQuality = ExcerptQuality.USABLE_TEXT,
    excerpt: str | None = "Synthetic excerpt text for the persistence tests.",
    title_translation: Translation | None = None,
    excerpt_translation: Translation | None = None,
) -> CandidateSignal:
    return CandidateSignal(
        id=candidate_id,
        filing=filing,
        matched_rules=["financing:capital_raise:notes"],
        confidence="High",
        status=status,
        extraction_state=extraction_state,
        translation_state=translation_state,
        excerpt_quality=excerpt_quality,
        excerpt_original=excerpt,
        title_translation=title_translation,
        excerpt_translation=excerpt_translation,
    )


def _persist(db: sqlite3.Connection, *candidates: CandidateSignal) -> None:
    """Writes through the EXISTING write path, so the rows are exactly
    what a pipeline would have written.

    `upsert_new_candidates` inserts each candidate's parent
    `filing_events` row itself, idempotently, inside its own
    transaction — so this does not touch `filing_event_repository`
    directly."""
    by_source: dict[str, list[CandidateSignal]] = {}
    for candidate in candidates:
        by_source.setdefault(candidate.filing.source_name, []).append(candidate)
    for source, group in by_source.items():
        candidate_repository.upsert_new_candidates(db, source, group)


def _client(db: sqlite3.Connection):
    """The real WSGI callable over the real repository."""
    app = build_app(
        build_repository("sqlite", db),
        StaticTokenVerifier({_TOKEN: _READER}),
    )

    def get(path: str, query: str = "", token: str | None = _TOKEN):
        environ = {"REQUEST_METHOD": "GET", "PATH_INFO": path, "QUERY_STRING": query}
        if token is not None:
            environ["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        captured: dict = {}
        body = b"".join(app(environ, lambda s, h: captured.update(status=s, headers=dict(h))))
        return int(captured["status"].split()[0]), captured["headers"], (json.loads(body) if body else None)

    return get


# ============================================================
# Backend selection.
# ============================================================


def test_sqlite_and_postgres_have_adapters_and_json_does_not(db):
    """`postgres` joined the supported set when its adapter was added.

    Supported here means "an adapter exists and is selected", which is
    NOT a claim that the Postgres adapter has been exercised against a
    real server — see test_filing_read_api_postgres_adapter.py, whose
    real-database tests skip when no local Postgres is reachable."""
    assert SUPPORTED_BACKENDS == ("sqlite", "postgres")
    assert "json" not in SUPPORTED_BACKENDS
    assert isinstance(build_repository("sqlite", db), StateDbFilingRepository)
    assert isinstance(build_repository("SQLite", db), StateDbFilingRepository)


@pytest.mark.parametrize("backend", ["json", "", "mysql", "sqlite3", "postgresql"])
def test_an_unsupported_backend_fails_closed_rather_than_falling_back(backend, db):
    with pytest.raises(UnsupportedBackendError) as caught:
        build_repository(backend, db)

    assert backend.strip().lower() in str(caught.value) or backend == ""
    assert "sqlite" in str(caught.value)
    assert "postgres" in str(caught.value)


def test_the_adapter_exposes_only_the_two_read_methods():
    """No write method exists to call, so read-only is structural."""
    public = {n for n in dir(StateDbFilingRepository) if not n.startswith("_")}

    assert public == {"list_filings", "get_filing"}
    assert set(StateDbFilingRepository.__dataclass_fields__) == {"connection"}


# ============================================================
# Persistence-backed list and detail.
# ============================================================


def test_a_persisted_filing_is_listed_and_retrievable(db):
    _persist(db, _candidate("cand-001", _filing("0000000001-26-000001")))
    get = _client(db)

    list_status, _h, listed = get("/v1/filings")
    detail_status, _h2, detail = get("/v1/filings/cand-001")

    assert list_status == detail_status == 200
    assert [i["id"] for i in listed["items"]] == ["cand-001"]
    assert detail["filing"]["id"] == "cand-001"
    assert detail["filing"]["issuer"]["name"] == "Example Semiconductor"
    assert detail["filing"]["source_link"]["url"].startswith("https://www.sec.gov/")


def test_list_and_detail_project_the_same_record_identically(db):
    _persist(db, _candidate("cand-001", _filing("0000000001-26-000001")))
    get = _client(db)

    _s, _h, listed = get("/v1/filings")
    _s2, _h2, detail = get("/v1/filings/cand-001")

    assert listed["items"][0] == detail["filing"]


def test_a_missing_record_is_a_plain_404_from_the_database(db):
    _persist(db, _candidate("cand-001", _filing("0000000001-26-000001")))
    get = _client(db)

    status, _h, body = get("/v1/filings/cand-does-not-exist")

    assert status == 404
    assert body["error"]["code"] == "not_found"
    assert "cand-does-not-exist" not in json.dumps(body)


def test_an_empty_database_is_an_empty_page_not_an_error(db):
    get = _client(db)

    status, _h, body = get("/v1/filings")

    assert status == 200
    assert body["items"] == []
    assert body["page"]["next_cursor"] is None


def test_the_projection_allowlist_survives_the_database(db):
    """Columns the database holds but the projection does not expose
    must not appear — `reviewed_note`, `materiality_assessment`,
    `version`, `created_at`, the corp_code join key, state history."""
    candidate = _candidate("cand-001", _filing("0000000001-26-000001"))
    _persist(db, candidate)
    get = _client(db)

    _s, _h, body = get("/v1/filings/cand-001")

    def keys(node):
        """Every JSON KEY at every depth. Keys, not a substring scan:
        "version" occurs inside this API's own `api_version` and
        `contract_version` fields, so a text search reports a leak that
        is not there."""
        found: set[str] = set()
        if isinstance(node, dict):
            found |= set(node)
            for value in node.values():
                found |= keys(value)
        elif isinstance(node, list):
            for value in node:
                found |= keys(value)
        return found

    present = keys(body)
    for column in ("reviewed_note", "reviewed_at", "materiality_assessment",
                   "version", "created_at", "updated_at", "state_history",
                   "corp_code", "flr_nm", "primary_document",
                   "ordinance_code", "is_demo", "pblntf_ty", "subtheme_slug"):
        assert column not in present, column

    # The internal join key must not appear as a VALUE either, and the
    # fixture's corp_code is chosen so it is not part of the public URL.
    assert "INTERNAL-JOIN-KEY-0001" not in json.dumps(body)


def test_excerpt_and_translation_controls_still_apply_over_the_database(db):
    translation = Translation(
        translated_text="Translated title", provider="DeepL",
        source_lang="ko", target_lang="en", translated_at=_NOW,
    )
    _persist(
        db,
        _candidate("cand-full", _filing("0000000001-26-000001"),
                   title_translation=translation, excerpt_translation=translation),
    )
    from src.api.contracts import FilingListQuery
    from src.api.service import METADATA_ONLY, list_filings

    repository = build_repository("sqlite", db)

    full = list_filings(FilingListQuery(limit=5), repository, _READER)
    bare = list_filings(FilingListQuery(limit=5), repository, _READER, METADATA_ONLY)

    assert full.items[0].excerpt is not None
    assert full.items[0].title_translation is not None
    assert bare.items[0].excerpt is None
    assert bare.items[0].title_translation is None
    assert bare.items[0].id == "cand-full"


def test_truthful_provenance_survives_the_database(db):
    """The limitations are attached per record, computed from the stored
    values rather than asserted statically."""
    at_cap = _candidate("cand-cap", _filing("0000000001-26-000001"),
                        excerpt="x" * C.EXCERPT_CAP_CHARS)
    short = _candidate("cand-short", _filing("0000000001-26-000002", rcept_dt="2026-08-16"),
                       excerpt="brief")
    _persist(db, at_cap, short)
    get = _client(db)

    capped = get("/v1/filings/cand-cap")[2]["filing"]
    small = get("/v1/filings/cand-short")[2]["filing"]

    assert capped["excerpt"]["at_configured_cap"] is True
    assert small["excerpt"]["at_configured_cap"] is False
    assert C.LIMITATION_EXCERPT_AT_CONFIGURED_CAP in capped["limitations"]
    assert C.LIMITATION_EXCERPT_AT_CONFIGURED_CAP not in small["limitations"]
    # Unrecorded completeness on BOTH, so the short one is not implied complete.
    for filing in (capped, small):
        assert filing["excerpt"]["completeness"] == "unrecorded"
        assert C.LIMITATION_EXCERPT_COMPLETENESS_UNRECORDED in filing["limitations"]


def test_a_null_excerpt_in_the_database_projects_to_null(db):
    _persist(db, _candidate("cand-none", _filing("0000000001-26-000001"),
                            excerpt=None, extraction_state=ExtractionState.NOT_FETCHED,
                            excerpt_quality=ExcerptQuality.UNKNOWN))
    get = _client(db)

    _s, _h, body = get("/v1/filings/cand-none")

    assert body["filing"]["excerpt"] is None


# ============================================================
# Filtering, ordering and pagination — in SQL.
# ============================================================


def _persist_many(db: sqlite3.Connection, count: int, *, start_day: int = 1) -> list[str]:
    """`count` candidates across a handful of dates, so ties are common."""
    ids = []
    for index in range(count):
        day = start_day + (index % 7)
        rcept_no = f"0000000001-26-{index:06d}"
        candidate = _candidate(f"cand-{index:03d}", _filing(rcept_no, rcept_dt=f"2026-08-{day:02d}"))
        _persist(db, candidate)
        ids.append(candidate.id)
    return ids


def test_filtering_happens_in_sql_not_in_python(db):
    """Asserted on the database, not on the adapter: the statement the
    repository issues returns only matching rows, so a filtered page
    cannot have been produced by loading everything."""
    _persist(
        db,
        _candidate("cand-kr", _filing("0000000001-26-000001", source_name="OpenDART / DART",
                                      stock_code="005930", original_language="Korean")),
        _candidate("cand-us", _filing("0000000001-26-000002", source_name="SEC EDGAR",
                                      stock_code="EXSC")),
    )

    rows = candidate_repository.query_candidates_page(db, limit=10, stock_code="005930")

    assert [c.id for c in rows] == ["cand-kr"]
    # And the same filter through the HTTP surface.
    get = _client(db)
    _s, _h, body = get("/v1/filings", "stock_code=005930")
    assert [i["id"] for i in body["items"]] == ["cand-kr"]


def test_the_sql_limit_bounds_what_the_database_returns(db):
    _persist_many(db, 40)

    rows = candidate_repository.query_candidates_page(db, limit=6)

    assert len(rows) == 6


def test_the_service_asks_the_database_for_limit_plus_one(db):
    """The extra row answers "is there more?" without a count query, and
    the SQL LIMIT is what bounds the read."""
    _persist_many(db, 40)
    repository = build_repository("sqlite", db)
    seen: list[int] = []
    original = candidate_repository.query_candidates_page

    def spy(conn, **kwargs):
        seen.append(kwargs["limit"])
        return original(conn, **kwargs)

    candidate_repository.query_candidates_page = spy
    try:
        get = _client(db)
        get("/v1/filings", "limit=10")
    finally:
        candidate_repository.query_candidates_page = original

    assert seen == [11]


@pytest.mark.parametrize("order", ["filed_at_desc", "filed_at_asc"])
def test_ordering_is_deterministic_on_filed_at_then_id(db, order):
    _persist_many(db, 30)
    get = _client(db)

    _s, _h, body = get("/v1/filings", f"order={order}&limit=30")
    keys = [(i["filed_at"], i["id"]) for i in body["items"]]

    assert keys == sorted(keys, reverse=order.endswith("desc"))
    assert len(keys) == 30


def test_tied_filing_dates_page_without_duplicates_or_gaps(db):
    """Every record shares one date, so the id is the only tiebreak —
    the common case, since `rcept_dt` is a date."""
    for index in range(14):
        candidate = _candidate(
            f"cand-tie-{index:02d}",
            _filing(f"0000000001-26-{index:06d}", rcept_dt="2026-08-17"),
        )
        _persist(db, candidate)
    get = _client(db)

    seen: list[str] = []
    cursor = ""
    for _ in range(12):
        _s, _h, body = get("/v1/filings", "limit=4" + (f"&cursor={cursor}" if cursor else ""))
        seen.extend(i["id"] for i in body["items"])
        cursor = body["page"]["next_cursor"]
        if not cursor:
            break

    assert len(seen) == 14
    assert len(set(seen)) == 14


def test_a_full_cursor_walk_covers_every_persisted_record_once(db):
    ids = _persist_many(db, 47)
    get = _client(db)

    seen: list[str] = []
    cursor = ""
    for _ in range(20):
        _s, _h, body = get("/v1/filings", "limit=10" + (f"&cursor={cursor}" if cursor else ""))
        seen.extend(i["id"] for i in body["items"])
        cursor = body["page"]["next_cursor"]
        if not cursor:
            break

    assert sorted(seen) == sorted(ids)
    assert len(seen) == len(set(seen)) == 47


def test_a_cursor_is_rejected_under_a_changed_filter_set(db):
    _persist_many(db, 30)
    get = _client(db)
    _s, _h, first = get("/v1/filings", "limit=5&theme_slug=ai-buildout")
    cursor = first["page"]["next_cursor"]
    assert cursor

    status, _h2, body = get("/v1/filings", f"limit=5&cursor={cursor}")

    assert status == 400
    assert "different filter set" in body["error"]["detail"]


def test_a_filter_bound_cursor_continues_the_same_filtered_scan(db):
    _persist_many(db, 30)
    get = _client(db)

    _s, _h, first = get("/v1/filings", "limit=5&theme_slug=ai-buildout")
    _s2, _h2, second = get(
        "/v1/filings", f"limit=5&theme_slug=ai-buildout&cursor={first['page']['next_cursor']}",
    )

    assert len(second["items"]) == 5
    assert set(i["id"] for i in first["items"]).isdisjoint(i["id"] for i in second["items"])


def test_every_supported_filter_reaches_the_database(db):
    _persist(
        db,
        _candidate("cand-target",
                   _filing("0000000001-26-000001", rcept_dt="2026-09-02",
                           source_name="OpenDART / DART", stock_code="005930",
                           theme_slug="memory"),
                   status=CandidateStatus.CANDIDATE_DETECTED,
                   extraction_state=ExtractionState.EXTRACTED,
                   translation_state=TranslationState.NOT_REQUESTED),
        _candidate("cand-other", _filing("0000000001-26-000002", rcept_dt="2026-07-01")),
    )
    get = _client(db)

    _s, _h, body = get(
        "/v1/filings",
        "source_name=OpenDART+%2F+DART&stock_code=005930&theme_slug=memory"
        "&status=candidate_detected&extraction_state=Extracted"
        "&filed_from=2026-09-01&filed_to=2026-09-30",
    )

    assert [i["id"] for i in body["items"]] == ["cand-target"]
    assert body["applied_filters"]["stock_code"] == "005930"


def test_a_date_range_filter_is_applied_by_the_database(db):
    _persist(
        db,
        _candidate("cand-in", _filing("0000000001-26-000001", rcept_dt="2026-08-15")),
        _candidate("cand-early", _filing("0000000001-26-000002", rcept_dt="2026-07-01")),
        _candidate("cand-late", _filing("0000000001-26-000003", rcept_dt="2026-09-30")),
    )

    rows = candidate_repository.query_candidates_page(
        db, limit=10, filed_from="2026-08-01", filed_to="2026-08-31",
    )

    assert [c.id for c in rows] == ["cand-in"]


# ============================================================
# Documented behaviour under record changes.
# ============================================================


def test_a_record_inserted_between_pages_does_not_duplicate_earlier_ones(db):
    _persist_many(db, 10, start_day=10)
    get = _client(db)

    _s, _h, first = get("/v1/filings", "limit=5")
    first_ids = {i["id"] for i in first["items"]}
    # A new record sorting into the remaining range.
    _persist(db, _candidate("cand-new", _filing("0000000001-26-009999", rcept_dt="2026-08-11")))

    _s2, _h2, second = get("/v1/filings", f"limit=5&cursor={first['page']['next_cursor']}")

    assert first_ids.isdisjoint(i["id"] for i in second["items"])
    assert C.LIMITATION_CURSOR_IS_NOT_A_SNAPSHOT in first["limitations"]


def test_a_record_deleted_between_pages_is_simply_absent(db):
    _persist_many(db, 10, start_day=10)
    get = _client(db)

    _s, _h, first = get("/v1/filings", "limit=5")
    cursor = first["page"]["next_cursor"]
    served = {i["id"] for i in first["items"]}
    remaining = [i for i in (f"cand-{n:03d}" for n in range(10)) if i not in served]
    doomed = remaining[0]
    db.execute("DELETE FROM candidates WHERE id = ?", (doomed,))
    db.commit()

    _s2, _h2, second = get("/v1/filings", f"limit=5&cursor={cursor}")

    assert doomed not in {i["id"] for i in second["items"]}


def test_a_record_whose_filing_date_changes_may_be_missed(db):
    """Documented, not prevented: keyset paging is not a snapshot."""
    _persist_many(db, 10, start_day=10)
    get = _client(db)

    _s, _h, first = get("/v1/filings", "limit=5")
    cursor = first["page"]["next_cursor"]
    served = {i["id"] for i in first["items"]}
    pending = next(i for i in (f"cand-{n:03d}" for n in range(10)) if i not in served)
    # Its date moves above the cursor, which the walk has already passed.
    db.execute(
        "UPDATE filing_events SET rcept_dt = '2026-12-31' "
        "WHERE rcept_no = (SELECT filing_rcept_no FROM candidates WHERE id = ?)",
        (pending,),
    )
    db.commit()

    _s2, _h2, second = get("/v1/filings", f"limit=5&cursor={cursor}")

    assert pending not in {i["id"] for i in second["items"]}
    assert "can be seen twice or not at all" in C.LIMITATION_CURSOR_IS_NOT_A_SNAPSHOT


def test_an_updated_excerpt_is_reflected_on_the_next_read(db):
    """Read-only means this API does not write — not that it caches."""
    _persist(db, _candidate("cand-001", _filing("0000000001-26-000001"), excerpt="before"))
    get = _client(db)
    assert get("/v1/filings/cand-001")[2]["filing"]["excerpt"]["text"] == "before"

    db.execute("UPDATE candidates SET excerpt_original = 'after' WHERE id = 'cand-001'")
    db.commit()

    assert get("/v1/filings/cand-001")[2]["filing"]["excerpt"]["text"] == "after"


# ============================================================
# Auth boundary over the real repository.
# ============================================================


def test_the_default_verifier_still_denies_everything_over_the_database(db):
    _persist(db, _candidate("cand-001", _filing("0000000001-26-000001")))
    app = build_app(build_repository("sqlite", db))  # no verifier
    captured: dict = {}
    body = b"".join(app(
        {"REQUEST_METHOD": "GET", "PATH_INFO": "/v1/filings", "QUERY_STRING": "",
         "HTTP_AUTHORIZATION": f"Bearer {_TOKEN}"},
        lambda s, h: captured.update(status=s),
    ))

    assert captured["status"].startswith("401")
    assert b"unauthenticated" in body


def test_an_unauthenticated_request_never_reaches_the_database(db):
    """Authentication precedes routing and the repository, so a failed
    auth cannot even be used to probe for records."""
    _persist(db, _candidate("cand-001", _filing("0000000001-26-000001")))
    calls: list[int] = []
    original = candidate_repository.query_candidates_page
    candidate_repository.query_candidates_page = lambda conn, **kw: (calls.append(1) or original(conn, **kw))
    try:
        get = _client(db)
        status, _h, _b = get("/v1/filings", token=None)
    finally:
        candidate_repository.query_candidates_page = original

    assert status == 401
    assert calls == []


def test_a_database_failure_becomes_a_sanitized_internal_error(db):
    """A closed connection is the realistic failure. Nothing from the
    sqlite3 exception reaches the client."""
    _persist(db, _candidate("cand-001", _filing("0000000001-26-000001")))
    get = _client(db)
    db.close()

    status, _h, body = get("/v1/filings")

    assert status == 500
    assert body["error"]["detail"] == C.INTERNAL_ERROR_DETAIL
    rendered = json.dumps(body)
    for leak in ("sqlite3", "ProgrammingError", "Cannot operate", "SELECT", "candidates"):
        assert leak not in rendered, leak


# ============================================================
# Query safety and parity — the bounded review's findings.
# ============================================================


def test_the_source_filter_matches_the_in_memory_contract_case_insensitively(db):
    """Parity, found by comparing the two repositories rather than
    assuming them equivalent.

    `_matches` in the in-memory repository casefolds `source_name`. Until
    `COLLATE NOCASE` was added, the same request returned a record from
    one repository and nothing from the other."""
    from src.api.repository import InMemoryFilingRepository

    candidate = _candidate("cand-001", _filing("0000000001-26-000001", source_name="SEC EDGAR"))
    _persist(db, candidate)
    in_memory = InMemoryFilingRepository(signals=[candidate])
    persisted = build_repository("sqlite", db)

    for spelling in ("SEC EDGAR", "sec edgar", "Sec Edgar", "sEc eDgAr"):
        query = C.FilingListQuery(limit=5, source_name=spelling)
        assert len(in_memory.list_filings(query, 6)) == 1, spelling
        assert len(persisted.list_filings(query, 6)) == 1, spelling

    missing = C.FilingListQuery(limit=5, source_name="OpenDART / DART")
    assert persisted.list_filings(missing, 6) == []


def test_every_real_source_name_is_ascii_so_the_verified_range_covers_them(db):
    """Case-insensitive matching is verified for ASCII source names.

    That only covers real traffic if real source names are ASCII, so
    this asserts it of the registry's own values rather than of a list
    retyped here. If a non-ASCII source name is ever introduced, this
    fails — and the backend/collation-dependent behaviour recorded in
    test_filing_read_api_postgres_adapter.py becomes reachable, at
    which point it has to be defined rather than assumed."""
    from src.config.tracked_companies import TRACKED_COMPANIES

    names = sorted({company.source for company in TRACKED_COMPANIES})
    assert names, "no tracked companies — the assertion below would be vacuous"
    for name in names:
        assert name.isascii(), name


def test_sqlite_case_folding_is_ascii_only_which_bounds_what_is_verified(db):
    """The measured reason nothing is claimed outside ASCII.

    SQLite's `COLLATE NOCASE` folds A-Z and nothing else, while the
    in-memory repository's `str.casefold()` folds the full Unicode
    range. So for a non-ASCII source name the two repositories DISAGREE.
    This test records that rather than asserting a parity that does not
    hold; neither behaviour below is promised to a caller. It is
    unreachable with real source names — see the test above."""
    from src.api.repository import InMemoryFilingRepository

    candidate = _candidate("cand-001", _filing("0000000001-26-000001", source_name="CAFÉ"))
    _persist(db, candidate)
    in_memory = InMemoryFilingRepository(signals=[candidate])
    persisted = build_repository("sqlite", db)
    lowered = C.FilingListQuery(limit=5, source_name="café")

    # Python folds it; SQLite does not. Divergence, stated as fact.
    assert len(in_memory.list_filings(lowered, 6)) == 1
    assert persisted.list_filings(lowered, 6) == []
    # Observed on this build: the identical spelling matches in both.
    # Recorded, not promised — exact matching outside ASCII is not a
    # guarantee this code makes.
    exact = C.FilingListQuery(limit=5, source_name="CAFÉ")
    assert len(in_memory.list_filings(exact, 6)) == 1
    assert len(persisted.list_filings(exact, 6)) == 1


def test_the_other_equality_filters_stay_case_sensitive_in_both(db):
    """Parity in the other direction: only `source_name` is
    case-insensitive, so the rest must not quietly become so."""
    from src.api.repository import InMemoryFilingRepository

    candidate = _candidate("cand-001", _filing("0000000001-26-000001", theme_slug="ai-buildout",
                                               stock_code="EXSC"))
    _persist(db, candidate)
    in_memory = InMemoryFilingRepository(signals=[candidate])
    persisted = build_repository("sqlite", db)

    for query in (
        C.FilingListQuery(limit=5, theme_slug="AI-BUILDOUT"),
        C.FilingListQuery(limit=5, stock_code="exsc"),
    ):
        assert in_memory.list_filings(query, 6) == []
        assert persisted.list_filings(query, 6) == []


def test_every_caller_supplied_value_is_bound_as_a_parameter():
    """No caller value is interpolated into SQL. The only interpolated
    fragments are column names from a literal tuple and the direction /
    comparator, each chosen from two fixed alternatives."""
    import inspect

    source = inspect.getsource(candidate_repository.query_candidates_page)

    # Everything appended to `params` is bound; the f-strings must contain
    # only the fixed fragments.
    assert 'f"{column} = ?{collate}"' in source
    assert 'params.append(value)' in source
    assert 'params.append(int(limit))' in source
    # The direction and comparator come from a boolean, not from input.
    assert '"<" if descending else ">"' in source
    assert '"DESC" if descending else "ASC"' in source
    # No f-string interpolates a value.
    for forbidden in ("{value}", "{source}", "{status}", "{filed_from}", "{cursor"):
        assert forbidden not in source, forbidden


def test_a_hostile_filter_value_is_data_not_sql(db):
    """Belt and braces on the binding: a value that looks like SQL is
    matched as a literal and matches nothing, and the table survives."""
    _persist(db, _candidate("cand-001", _filing("0000000001-26-000001")))

    hostile = "' OR 1=1 --"
    rows = candidate_repository.query_candidates_page(db, limit=10, stock_code=hostile)

    assert rows == []
    assert db.execute("SELECT COUNT(*) FROM candidates").fetchone()[0] == 1


@pytest.mark.parametrize("descending", [True, False])
def test_the_order_by_direction_comes_from_a_fixed_pair(db, descending):
    _persist_many(db, 12)

    rows = candidate_repository.query_candidates_page(db, limit=12, descending=descending)
    keys = [(r.filing.rcept_dt, r.id) for r in rows]

    assert keys == sorted(keys, reverse=descending)


# --- JOIN behaviour under the schema's real constraints ------------------


def test_the_join_cannot_duplicate_a_candidate(db):
    """`filing_events`' primary key is exactly the join key, so the join
    is 1:1 and cannot fan out."""
    pk = [r["name"] for r in db.execute("PRAGMA index_info(sqlite_autoindex_filing_events_1)")]
    assert pk == ["source_name", "corp_code", "rcept_no"]

    _persist_many(db, 9)

    rows = candidate_repository.query_candidates_page(db, limit=50)
    ids = [r.id for r in rows]

    assert len(ids) == len(set(ids)) == 9


def test_an_orphan_candidate_cannot_exist_so_the_join_omits_nothing(db):
    """The inner join would omit a candidate whose `filing_events` parent
    were missing. The foreign key makes that state unreachable — asserted
    rather than assumed, and foreign-key enforcement is on for every
    connection this codebase hands out."""
    assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1

    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO candidates (id, source, filing_corp_code, filing_rcept_no, confidence,"
            " status, extraction_state, translation_state, excerpt_quality, created_at, updated_at)"
            " VALUES ('orphan','SEC EDGAR','MISSING','MISSING','High','New filing event',"
            "'Extracted','Not requested','Usable text','t','t')"
        )


def test_every_persisted_candidate_appears_in_an_unfiltered_walk(db):
    """The complement of the omission check, end to end."""
    ids = _persist_many(db, 23)
    get = _client(db)

    seen: list[str] = []
    cursor = ""
    for _ in range(12):
        _s, _h, body = get("/v1/filings", "limit=5" + (f"&cursor={cursor}" if cursor else ""))
        seen.extend(i["id"] for i in body["items"])
        cursor = body["page"]["next_cursor"]
        if not cursor:
            break

    assert sorted(seen) == sorted(ids)


# --- list/detail parity where reconstruction differs --------------------


def test_list_and_detail_agree_even_when_the_record_has_state_history(db):
    """The list path does not load `state_transitions`; the detail path
    does. The projection exposes neither, so the two must still render
    identically — which is the only reason the list path is allowed to
    skip that read."""
    _persist(db, _candidate("cand-001", _filing("0000000001-26-000001")))
    db.execute(
        "INSERT INTO state_transitions (candidate_id, status, at, detail)"
        " VALUES ('cand-001', 'Candidate detected', '2026-08-18T00:00:00+00:00', 'detected')"
    )
    db.commit()

    listed = candidate_repository.query_candidates_page(db, limit=5)[0]
    detail = candidate_repository.get_candidate(db, "cand-001")

    # The reconstructions genuinely differ...
    assert listed.state_history == []
    assert len(detail.state_history) == 1
    # ...and the projections do not.
    from src.api.service import project

    assert project(listed).to_dict() == project(detail).to_dict()

    get = _client(db)
    assert get("/v1/filings")[2]["items"][0] == get("/v1/filings/cand-001")[2]["filing"]


def test_detail_retrieval_is_predicate_bounded(db):
    """Three statements, each with a WHERE clause, regardless of corpus
    size — no `load_candidates`-style bulk read is introduced."""
    _persist_many(db, 30)
    captured: list[str] = []
    db.set_trace_callback(captured.append)
    try:
        candidate_repository.get_candidate(db, "cand-005")
    finally:
        db.set_trace_callback(None)

    statements = [" ".join(s.split()) for s in captured]
    assert len(statements) == 3
    for statement in statements:
        assert " WHERE " in statement.upper(), statement
    assert not any("FROM candidates" in s and " WHERE " not in s.upper() for s in statements)


# ============================================================
# The demonstration script's safety properties.
# ============================================================


def test_the_demo_refuses_an_existing_database_file(tmp_path):
    """It must never open or modify a database it did not create — that
    file could be the project's own state."""
    import subprocess
    import sys as _sys

    existing = tmp_path / "already-here.sqlite"
    existing.write_bytes(b"")
    script = str(_sys.path[0]) if False else "scripts/demo_filing_read_api.py"

    result = subprocess.run(
        [_sys.executable, script, "--db", str(existing)],
        capture_output=True, text=True, cwd=str(__import__("pathlib").Path(__file__).parent.parent),
    )

    assert result.returncode == 2
    assert "REFUSING" in result.stderr
    assert existing.read_bytes() == b""  # untouched


def test_the_demo_creates_a_new_isolated_database(tmp_path):
    import subprocess
    import sys as _sys

    target = tmp_path / "fresh.sqlite"

    result = subprocess.run(
        [_sys.executable, "scripts/demo_filing_read_api.py", "--db", str(target)],
        capture_output=True, text=True, cwd=str(__import__("pathlib").Path(__file__).parent.parent),
    )

    assert result.returncode == 0
    assert target.exists() and target.stat().st_size > 0
    assert "persisted 12 SYNTHETIC filings" in result.stdout


def test_the_demo_reads_no_settings_and_no_environment_credential():
    """It cannot pick up a production credential even if one is
    configured, because it consults neither Settings nor os.environ."""
    import ast
    from pathlib import Path

    path = Path(__file__).parent.parent / "scripts" / "demo_filing_read_api.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
        elif isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}

    assert not any("settings" in m for m in imported)
    assert "os" not in imported

    # Checked over the AST, not the source text: the script's own
    # docstring contains the word "environment", and "environ" is a
    # substring of it.
    called = {
        node.func.attr for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    } | {
        node.func.id for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    attributes = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}

    assert "getenv" not in called
    assert "environ" not in attributes
    assert "load_dotenv" not in called
    # No string literal names a project environment variable.
    literals = {
        node.value for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }
    assert not any(value.startswith("EDGE_") for value in literals)


def test_the_demo_labels_its_verifier_as_test_only():
    from pathlib import Path

    text = (Path(__file__).parent.parent / "scripts" / "demo_filing_read_api.py").read_text(encoding="utf-8")

    assert "TEST-ONLY" in text
    assert "DenyAllVerifier" in text  # names the production default it is not changing

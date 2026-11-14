"""The filing read API over the Postgres backend.

Companion to tests/test_filing_read_api_persistence.py (the same
contract over SQLite) and tests/test_filing_read_api.py (over the
in-memory repository).

READ THIS BEFORE TRUSTING A GREEN RUN OF THIS FILE. Every test here
that touches a database requires the local disposable Postgres test
container described in tests/_postgres_test_support.py, and that
module's fixtures SKIP rather than fail when it is unreachable. A
skipped test proves nothing, and `pytest -q` prints "25 passed" only
when the container is up — otherwise it prints "6 passed, 19 skipped",
which is NOT a verification of this adapter. Check the skip count.

Verified run of record: PostgreSQL 16.16 (Debian 16.16-1.pgdg13+1) on
the `postgres:16` image, digest
sha256:63e83b5a3dc36a917dccb76fe1bd2ac51f1ec9c1deb47ff20d4f04233bf6eae9,
published on 127.0.0.1:55432 only. 25 passed.

The first real run of this file found one defect — in this file, not in
the adapter: the keyset-continuation test read `next_cursor` from the
top level of the response body instead of from `body["page"]`, so the
walk ended after one page and the test asserted its own truncation.
That is what a real database buys that SQL inspection does not.

Four tests at the bottom DO run offline. They are structural checks on
the code's shape, explicitly not evidence of Postgres behaviour.

Fixtures are synthetic throughout: invented issuers, invented
accession numbers, invented figures. No production data, no network,
no model call, no listening server.
"""
from __future__ import annotations

import ast
import inspect
import json
import textwrap

import pytest

from src.api import contracts as C
from src.api.auth import Principal, Scope, StaticTokenVerifier
from src.api.http import build_app
from src.api.persistence import (
    PostgresFilingRepository,
    StateDbFilingRepository,
    build_repository,
)
from src.data_access.postgres_state_db import candidate_repository as pg_candidates
from src.models.models import (
    CandidateSignal,
    CandidateStatus,
    ExcerptQuality,
    ExtractionState,
    FilingEvent,
    Translation,
    TranslationState,
)

from tests._postgres_test_support import (  # noqa: F401
    pg_conn,
    pg_isolated_connection,
)

_TOKEN = "test-token-not-a-credential"
_READER = Principal(subject="test-reader", scopes=frozenset({Scope.READ_FILINGS}))
_NOW = "2026-11-13T12:00:00+00:00"


# --- synthetic fixtures ---------------------------------------------------


def _filing(
    rcept_no: str,
    *,
    rcept_dt: str = "2026-08-17",
    source_name: str = "SEC EDGAR",
    corp_name: str = "Example Semiconductor",
    stock_code: str = "EXSC",
    theme_slug: str = "ai-buildout",
    original_language: str = "English",
) -> FilingEvent:
    """SYNTHETIC. Invented issuer, invented accession number."""
    return FilingEvent(
        rcept_no=rcept_no,
        corp_code="INTERNAL-JOIN-KEY-0001",
        corp_name=corp_name,
        stock_code=stock_code,
        report_nm="8-K",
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
    excerpt: str | None = "Synthetic excerpt text for the Postgres adapter tests.",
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
        excerpt_quality=ExcerptQuality.USABLE_TEXT,
        excerpt_original=excerpt,
        title_translation=title_translation,
        excerpt_translation=excerpt_translation,
    )


def _persist(conn, *candidates: CandidateSignal) -> None:
    """Writes through the EXISTING Postgres write path, so the rows are
    exactly what the pipeline would have written. `upsert_new_candidates`
    inserts each candidate's parent `filing_events` row itself."""
    by_source: dict[str, list[CandidateSignal]] = {}
    for candidate in candidates:
        by_source.setdefault(candidate.filing.source_name, []).append(candidate)
    for source, group in by_source.items():
        pg_candidates.upsert_new_candidates(conn, source, group)


def _client(conn):
    """The real WSGI callable over the real Postgres repository."""
    app = build_app(
        build_repository("postgres", conn),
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
# Adapter selection. Runs offline — no database involved.
# ============================================================


def test_the_postgres_backend_selects_the_postgres_adapter():
    repository = build_repository("postgres", None)

    assert isinstance(repository, PostgresFilingRepository)
    assert not isinstance(repository, StateDbFilingRepository)


def test_the_postgres_adapter_exposes_only_the_two_read_methods():
    """No write method exists to call, so read-only is structural here
    too — the same property asserted of the SQLite adapter."""
    public = {n for n in dir(PostgresFilingRepository) if not n.startswith("_")}

    assert public == {"list_filings", "get_filing"}
    assert set(PostgresFilingRepository.__dataclass_fields__) == {"connection"}


# ============================================================
# Against a real database. SKIPPED unless the local disposable
# container is reachable — see this module's docstring.
# ============================================================


def test_a_persisted_filing_is_listed_and_retrievable(pg_conn):
    _persist(pg_conn, _candidate("cand-001", _filing("0000000001-26-000001")))
    get = _client(pg_conn)

    list_status, _h, listed = get("/v1/filings")
    detail_status, _h2, detail = get("/v1/filings/cand-001")

    assert list_status == detail_status == 200
    assert [i["id"] for i in listed["items"]] == ["cand-001"]
    assert detail["filing"]["id"] == "cand-001"
    assert detail["filing"]["issuer"]["name"] == "Example Semiconductor"


def test_list_and_detail_project_the_same_record_identically(pg_conn):
    """Projection parity across the two endpoints, on this backend."""
    _persist(pg_conn, _candidate("cand-001", _filing("0000000001-26-000001")))
    get = _client(pg_conn)

    _s, _h, listed = get("/v1/filings")
    _s2, _h2, detail = get("/v1/filings/cand-001")

    assert listed["items"][0] == detail["filing"]


def test_a_missing_record_is_a_plain_404(pg_conn):
    _persist(pg_conn, _candidate("cand-001", _filing("0000000001-26-000001")))
    get = _client(pg_conn)

    status, _h, body = get("/v1/filings/cand-does-not-exist")

    assert status == 404
    assert body["error"]["code"]


def test_ordering_is_deterministic_in_both_directions(pg_conn):
    """Ties on `rcept_dt` are broken by `id`, so the order is total and
    a page boundary inside a tied block is unambiguous."""
    _persist(
        pg_conn,
        _candidate("cand-a", _filing("0000000001-26-000001", rcept_dt="2026-08-17")),
        _candidate("cand-b", _filing("0000000001-26-000002", rcept_dt="2026-08-17")),
        _candidate("cand-c", _filing("0000000001-26-000003", rcept_dt="2026-08-19")),
    )
    repository = build_repository("postgres", pg_conn)

    descending = repository.list_filings(
        C.FilingListQuery(limit=10, order=C.FilingSortOrder.FILED_AT_DESC), 11
    )
    ascending = repository.list_filings(
        C.FilingListQuery(limit=10, order=C.FilingSortOrder.FILED_AT_ASC), 11
    )

    assert [s.id for s in descending] == ["cand-c", "cand-b", "cand-a"]
    assert [s.id for s in ascending] == ["cand-a", "cand-b", "cand-c"]


def test_the_limit_is_applied_in_sql_and_returns_at_most_fetch_rows(pg_conn):
    """`fetch` is the service's limit+1; the database must not return
    more than that, which is what makes the "is there another page"
    probe bounded."""
    _persist(
        pg_conn,
        *[
            _candidate(f"cand-{i:03d}", _filing(f"0000000001-26-{i:06d}", rcept_dt=f"2026-08-{10 + i:02d}"))
            for i in range(1, 6)
        ],
    )
    repository = build_repository("postgres", pg_conn)

    page = repository.list_filings(C.FilingListQuery(limit=2), 3)

    assert len(page) == 3


def test_keyset_continuation_resumes_without_gap_or_repeat(pg_conn):
    """Walked over a tie, where an offset cursor or a date-only keyset
    would drop or duplicate a record."""
    _persist(
        pg_conn,
        _candidate("cand-a", _filing("0000000001-26-000001", rcept_dt="2026-08-17")),
        _candidate("cand-b", _filing("0000000001-26-000002", rcept_dt="2026-08-17")),
        _candidate("cand-c", _filing("0000000001-26-000003", rcept_dt="2026-08-17")),
    )
    get = _client(pg_conn)

    seen: list[str] = []
    query = "limit=2"
    for _ in range(5):
        status, _h, body = get("/v1/filings", query)
        assert status == 200
        seen.extend(i["id"] for i in body["items"])
        # The cursor is page metadata, nested under "page" — reading it
        # from the top level silently ends the walk after one page,
        # which is exactly how this test first (wrongly) passed its
        # own assertion as a truncation.
        cursor = body["page"]["next_cursor"]
        if not cursor:
            break
        query = f"limit=2&cursor={cursor}"

    assert seen == ["cand-c", "cand-b", "cand-a"]
    assert len(seen) == len(set(seen))
    # The walk must actually have paged, not fallen out early.
    assert "next_cursor" in body["page"] and body["page"]["next_cursor"] is None


@pytest.mark.parametrize(
    "query,expected",
    [
        (C.FilingListQuery(limit=5, theme_slug="ai-buildout"), ["cand-a"]),
        (C.FilingListQuery(limit=5, theme_slug="memory"), ["cand-b"]),
        (C.FilingListQuery(limit=5, stock_code="EXSC"), ["cand-a"]),
        (C.FilingListQuery(limit=5, filed_from="2026-08-18"), ["cand-b"]),
        (C.FilingListQuery(limit=5, filed_to="2026-08-17"), ["cand-a"]),
    ],
)
def test_each_filter_narrows_the_result_in_sql(pg_conn, query, expected):
    _persist(
        pg_conn,
        _candidate("cand-a", _filing("0000000001-26-000001", rcept_dt="2026-08-17",
                                     theme_slug="ai-buildout", stock_code="EXSC")),
        _candidate("cand-b", _filing("0000000001-26-000002", rcept_dt="2026-08-19",
                                     theme_slug="memory", stock_code="OTHR")),
    )
    repository = build_repository("postgres", pg_conn)

    assert [s.id for s in repository.list_filings(query, 6)] == expected


def test_the_state_filters_narrow_the_result_in_sql(pg_conn):
    """The three enum-valued filters, which the parametrized test above
    does not cover: `status`, `extraction_state`, `translation_state`.
    Together with it and the source test below, every supported filter
    is exercised against the real database."""
    _persist(
        pg_conn,
        _candidate(
            "cand-a",
            _filing("0000000001-26-000001", rcept_dt="2026-08-17"),
            status=CandidateStatus.NEW_FILING_EVENT,
            extraction_state=ExtractionState.EXTRACTED,
            translation_state=TranslationState.NOT_REQUESTED,
        ),
        _candidate(
            "cand-b",
            _filing("0000000001-26-000002", rcept_dt="2026-08-19"),
            status=CandidateStatus.CANDIDATE_DETECTED,
            extraction_state=ExtractionState.NOT_FETCHED,
            translation_state=TranslationState.TRANSLATED,
        ),
    )
    repository = build_repository("postgres", pg_conn)

    cases = [
        (C.FilingListQuery(limit=5, status=CandidateStatus.NEW_FILING_EVENT), ["cand-a"]),
        (C.FilingListQuery(limit=5, status=CandidateStatus.CANDIDATE_DETECTED), ["cand-b"]),
        (C.FilingListQuery(limit=5, extraction_state=ExtractionState.EXTRACTED), ["cand-a"]),
        (C.FilingListQuery(limit=5, extraction_state=ExtractionState.NOT_FETCHED), ["cand-b"]),
        (C.FilingListQuery(limit=5, translation_state=TranslationState.NOT_REQUESTED), ["cand-a"]),
        (C.FilingListQuery(limit=5, translation_state=TranslationState.TRANSLATED), ["cand-b"]),
    ]
    for query, expected in cases:
        assert [s.id for s in repository.list_filings(query, 6)] == expected, query


def test_two_filters_combine_as_a_conjunction(pg_conn):
    """Both clauses must bind — a shape where a dropped parameter would
    otherwise look like a working filter."""
    _persist(
        pg_conn,
        _candidate("cand-a", _filing("0000000001-26-000001", rcept_dt="2026-08-17",
                                     theme_slug="ai-buildout", stock_code="EXSC")),
        _candidate("cand-b", _filing("0000000001-26-000002", rcept_dt="2026-08-19",
                                     theme_slug="ai-buildout", stock_code="OTHR")),
    )
    repository = build_repository("postgres", pg_conn)

    both = C.FilingListQuery(limit=5, theme_slug="ai-buildout", stock_code="EXSC")
    neither = C.FilingListQuery(limit=5, theme_slug="memory", stock_code="EXSC")

    assert [s.id for s in repository.list_filings(both, 6)] == ["cand-a"]
    assert repository.list_filings(neither, 6) == []


def test_cursor_continuation_also_holds_in_ascending_order(pg_conn):
    """The keyset comparator flips with the order, so ascending needs
    its own walk rather than being assumed symmetric."""
    _persist(
        pg_conn,
        _candidate("cand-a", _filing("0000000001-26-000001", rcept_dt="2026-08-17")),
        _candidate("cand-b", _filing("0000000001-26-000002", rcept_dt="2026-08-17")),
        _candidate("cand-c", _filing("0000000001-26-000003", rcept_dt="2026-08-19")),
    )
    get = _client(pg_conn)

    seen: list[str] = []
    query = "limit=2&order=filed_at_asc"
    for _ in range(5):
        status, _h, body = get("/v1/filings", query)
        assert status == 200
        seen.extend(i["id"] for i in body["items"])
        cursor = body["page"]["next_cursor"]
        if not cursor:
            break
        query = f"limit=2&order=filed_at_asc&cursor={cursor}"

    assert seen == ["cand-a", "cand-b", "cand-c"]
    assert len(seen) == len(set(seen))


def test_the_source_filter_is_case_insensitive_for_ascii(pg_conn):
    """The verified behaviour: case-insensitive matching for ASCII
    source names, which is every source name the project uses."""
    _persist(pg_conn, _candidate("cand-001", _filing("0000000001-26-000001",
                                                     source_name="SEC EDGAR")))
    repository = build_repository("postgres", pg_conn)

    for spelling in ("SEC EDGAR", "sec edgar", "Sec Edgar", "sEc eDgAr"):
        query = C.FilingListQuery(limit=5, source_name=spelling)
        assert len(repository.list_filings(query, 6)) == 1, spelling

    missing = C.FilingListQuery(limit=5, source_name="OpenDART / DART")
    assert repository.list_filings(missing, 6) == []


def test_non_ascii_source_name_folding_is_collation_dependent_not_contractual(pg_conn):
    """RECORDS A DIVERGENCE. Asserts no cross-backend parity, and no
    portable guarantee about this server either.

    Outside ASCII the three implementations disagree:

      * Python `str.casefold()` (in-memory repository) folds 'CAFÉ';
      * SQLite `COLLATE NOCASE` folds ASCII A-Z only and does NOT —
        asserted as [] for this same input in
        test_filing_read_api_persistence.py;
      * Postgres `lower()` depends on the DATABASE'S COLLATION, which
        is a property of the server, not of this code.

    So the Postgres half of this test is an observation about the
    database it runs against, not a guarantee. The assertion below
    reports that collation in its failure message precisely because a
    differently-configured server may legitimately behave otherwise;
    such a failure would mean the environment changed, not that the
    adapter broke.

    What IS established is narrower: case-insensitive matching for the
    ASCII source names the project actually uses, verified on both
    backends. Outside ASCII nothing is established in either
    direction — neither case-insensitive nor exact matching is
    promised — and the two assertions below are observations of this
    server and this build, not guarantees. Every real source name is
    ASCII, asserted directly of the registry in the SQLite test
    file."""
    collation = pg_conn.execute(
        "SELECT datcollate, datctype, datlocprovider FROM pg_database "
        "WHERE datname = current_database()"
    ).fetchone()
    _persist(pg_conn, _candidate("cand-001", _filing("0000000001-26-000001",
                                                     source_name="CAFÉ")))
    repository = build_repository("postgres", pg_conn)

    folded = repository.list_filings(C.FilingListQuery(limit=5, source_name="café"), 6)
    exact = repository.list_filings(C.FilingListQuery(limit=5, source_name="CAFÉ"), 6)

    # Observed on this build: the identical spelling matches. Recorded,
    # not promised — non-ASCII matching is outside what this code
    # specifies, so exact matching is not a guarantee either.
    assert len(exact) == 1
    # Observed, collation-dependent: this server folds it, SQLite does
    # not. Neither behaviour is promised to a caller.
    assert len(folded) == 1, (
        "non-ASCII folding differs by collation; this database reports "
        f"{dict(collation)}"
    )


def test_ascii_case_insensitivity_holds_for_every_real_source_name(pg_conn):
    """The contract itself, exercised on the actual values rather than
    on a stand-in: every source name in the tracked-company registry,
    in four spellings each."""
    from src.config.tracked_companies import TRACKED_COMPANIES

    names = sorted({company.source for company in TRACKED_COMPANIES})
    assert names, "no tracked companies — this test would be vacuous"

    for index, name in enumerate(names):
        assert name.isascii(), name
        _persist(
            pg_conn,
            _candidate(
                f"cand-{index:03d}",
                _filing(f"0000000001-26-{index:06d}", source_name=name),
            ),
        )
    repository = build_repository("postgres", pg_conn)

    for index, name in enumerate(names):
        for spelling in (name, name.lower(), name.upper(), name.swapcase()):
            query = C.FilingListQuery(limit=5, source_name=spelling)
            found = [s.id for s in repository.list_filings(query, 6)]
            assert found == [f"cand-{index:03d}"], (name, spelling, found)


def test_the_other_equality_filters_stay_case_sensitive(pg_conn):
    """Only `source_name` is case-insensitive; the rest must not
    quietly become so on this backend either."""
    _persist(pg_conn, _candidate("cand-001", _filing("0000000001-26-000001",
                                                     theme_slug="ai-buildout",
                                                     stock_code="EXSC")))
    repository = build_repository("postgres", pg_conn)

    for query in (
        C.FilingListQuery(limit=5, theme_slug="AI-BUILDOUT"),
        C.FilingListQuery(limit=5, stock_code="exsc"),
    ):
        assert repository.list_filings(query, 6) == []


def test_reading_writes_nothing(pg_conn):
    """A read path must not mutate the rows it reads."""
    _persist(pg_conn, _candidate("cand-001", _filing("0000000001-26-000001")))
    before = pg_conn.execute(
        "SELECT id, version, updated_at FROM candidates ORDER BY id"
    ).fetchall()
    get = _client(pg_conn)

    get("/v1/filings")
    get("/v1/filings/cand-001")

    after = pg_conn.execute(
        "SELECT id, version, updated_at FROM candidates ORDER BY id"
    ).fetchall()
    assert after == before


# ============================================================
# Structural checks. These DO run offline, and they are checks on the
# code's shape, NOT evidence that the Postgres adapter works — only a
# real database can provide that.
# ============================================================


def _call_keywords(cls: type, method: str) -> set[str]:
    """The keyword arguments the method's single repository call passes,
    read off the AST rather than matched by eye."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(getattr(cls, method))))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    page_calls = [c for c in calls if isinstance(c.func, ast.Attribute)
                  and c.func.attr == "query_candidates_page"]
    assert len(page_calls) == 1, f"{cls.__name__}.{method}: expected one page query"
    return {kw.arg for kw in page_calls[0].keywords if kw.arg}


def test_both_adapters_pass_the_same_arguments_to_their_page_query():
    """Why this matters: list/detail projection parity holds because
    both adapters hand `CandidateSignal` objects to ONE service that
    applies the projection. This pins the other half — that the two
    adapters translate the query identically, so a filter cannot
    silently be dropped on one backend.

    It says nothing about whether the Postgres SQL then behaves
    correctly."""
    assert _call_keywords(PostgresFilingRepository, "list_filings") == _call_keywords(
        StateDbFilingRepository, "list_filings"
    )


def test_the_postgres_page_query_binds_every_value_as_a_parameter():
    """No caller value reaches the SQL text.

    Walks the AST of `query_candidates_page` and checks that every
    f-string interpolation in it fills in only a name bound to one of
    two fixed literals inside the function (the sort direction and the
    keyset comparator) or a column name from a literal tuple — never a
    parameter of the function. Reading the source as text would not
    distinguish those cases."""
    source = textwrap.dedent(inspect.getsource(pg_candidates.query_candidates_page))
    tree = ast.parse(source)
    function = tree.body[0]
    parameters = {
        a.arg
        for a in list(function.args.args) + list(function.args.kwonlyargs)
    }

    interpolated: set[str] = set()
    for node in ast.walk(function):
        if isinstance(node, ast.FormattedValue):
            for name in ast.walk(node.value):
                if isinstance(name, ast.Name):
                    interpolated.add(name.id)

    assert interpolated, "no interpolation found — the check would be vacuous"
    assert not (interpolated & parameters), sorted(interpolated & parameters)
    assert interpolated <= {"direction", "comparator", "column"}


def test_the_generated_sql_binds_one_parameter_per_placeholder_in_every_shape():
    """Catches a count mismatch — the defect class that turns a filter
    combination into a runtime error — across all 1024 shapes: every
    subset of the eight filters, with and without a keyset cursor, in
    both directions.

    A recorder stands in for the connection, so this checks the SQL the
    function BUILDS, not what a server does with it. It is not evidence
    of Postgres behaviour, and a mismatch here would be a bug on any
    backend."""
    import itertools

    class _Recorder:
        """Records one statement. Not a database."""

        def __init__(self) -> None:
            self.sql: str | None = None
            self.params: tuple | None = None

        def execute(self, sql, params):
            self.sql, self.params = sql, params
            return self

        def fetchall(self):
            return []

    filters = dict(
        source="SEC EDGAR",
        status="New filing event",
        extraction_state="Extracted",
        translation_state="Not requested",
        theme_slug="ai-buildout",
        stock_code="EXSC",
        filed_from="2026-01-01",
        filed_to="2026-12-31",
    )
    shapes = 0
    for count in range(len(filters) + 1):
        for combination in itertools.combinations(filters.items(), count):
            for cursor in (None, ("2026-05-05", "cand-1")):
                for descending in (True, False):
                    recorder = _Recorder()
                    pg_candidates.query_candidates_page(
                        recorder,
                        descending=descending,
                        limit=5,
                        cursor_rcept_dt=cursor[0] if cursor else None,
                        cursor_candidate_id=cursor[1] if cursor else None,
                        **dict(combination),
                    )
                    shapes += 1
                    assert recorder.sql.count("%s") == len(recorder.params), (
                        dict(combination),
                        cursor,
                        descending,
                    )
                    # The limit is always the last bound value, so a
                    # filter cannot displace it.
                    assert recorder.params[-1] == 5

    assert shapes == 1024


def test_the_two_backends_build_the_same_query_modulo_dialect():
    """The two page queries differ ONLY where the dialects differ.

    Normalizing the paramstyle and the one case-folding construct makes
    the remaining text comparable, so a clause added to one backend and
    forgotten on the other fails here. It is a check on the SQL text,
    not on either database's behaviour."""
    from src.data_access.state_db import candidate_repository as sqlite_candidates

    class _Recorder:
        def __init__(self) -> None:
            self.sql: str | None = None

        def execute(self, sql, params):
            self.sql = sql
            return self

        def fetchall(self):
            return []

    arguments = dict(
        descending=True,
        limit=4,
        cursor_rcept_dt="2026-05-05",
        cursor_candidate_id="cand-1",
        source="SEC EDGAR",
        status="New filing event",
        extraction_state="Extracted",
        translation_state="Not requested",
        theme_slug="ai-buildout",
        stock_code="EXSC",
        filed_from="2026-01-01",
        filed_to="2026-12-31",
    )
    postgres_recorder, sqlite_recorder = _Recorder(), _Recorder()
    pg_candidates.query_candidates_page(postgres_recorder, **arguments)
    sqlite_candidates.query_candidates_page(sqlite_recorder, **arguments)

    def _normalize(sql: str) -> str:
        sql = sql.replace("%s", "?")
        # The one deliberate dialect difference in a WHERE clause.
        sql = sql.replace("lower(c.source) = lower(?)", "c.source = ? COLLATE NOCASE")
        return " ".join(sql.split())

    assert _normalize(postgres_recorder.sql) == _normalize(sqlite_recorder.sql)

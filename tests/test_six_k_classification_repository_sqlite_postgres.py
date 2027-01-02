"""FPI F2: the 6-K classification tables (SQLite V27, Postgres V36) and
their two repositories, held to the same behaviour. The rows come from
classifying stored fixtures in tests/fixtures/edgar_6k/. The Postgres
half uses tests/_postgres_test_support.py and skips cleanly when no
local disposable container is listening."""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from src.data_access.edgar import six_k_classifier as classifier
from src.data_access.edgar import six_k_document_map as document_map
from src.data_access.state_db import connection as sqlite_connection
from src.data_access.state_db import schema as sqlite_schema
from src.data_access.state_db import six_k_classification_repository as sqlite_repository

from tests._postgres_test_support import pg_conn, pg_isolated_connection  # noqa: F401

from src.data_access.postgres_state_db import schema as postgres_schema
from src.data_access.postgres_state_db import six_k_classification_repository as postgres_repository

FIXTURES = Path(__file__).parent / "fixtures" / "edgar_6k"
MANIFEST = {e["accession"]: e for e in json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))}
UMC_BUNDLE, ASML, NOKIA = "0001193125-26-487665", "0001628280-26-065813", "0001104659-26-126794"
_TABLES = ("edgar_6k_filings", "edgar_6k_announcements")


def _bytes(accession: str, filename: str) -> bytes:
    return gzip.decompress((FIXTURES / accession / f"{filename}.gz").read_bytes())


def _classified(accession: str):
    entry = MANIFEST[accession]
    six_k_map = document_map.map_filing(
        _bytes(accession, f"{accession}-index.htm").decode("utf-8"), accession, entry["primary_document"],
        {name: _bytes(accession, name) for name in entry["documents"]},
    )
    announcements = classifier.classify_map(six_k_map, entry["form"])
    filing = classifier.FilingClassification(
        accession_no=accession, cik=entry["cik"], form=entry["form"], filing_date=entry["filing_date"],
        primary_document=entry["primary_document"], map_status=six_k_map.status, map_problem=six_k_map.problem,
        mapped_at="2027-01-02T00:00:00+00:00", announcement_count=len(announcements),
        classifier_version=classifier.CLASSIFIER_VERSION, classified_at="2027-01-02T01:00:00+00:00",
    )
    return filing, announcements


@pytest.fixture
def sqlite_conn():
    conn = sqlite_connection.connect_in_memory()
    sqlite_schema.migrate(conn)
    yield conn
    conn.close()


@pytest.fixture(params=["sqlite", "postgres"])
def backend(request):
    if request.param == "sqlite":
        return request.getfixturevalue("sqlite_conn"), sqlite_repository
    return request.getfixturevalue("pg_conn"), postgres_repository


# ---------------------------------------------------------------------------
# Schema


def test_sqlite_v27_creates_both_tables():
    assert sqlite_schema.CURRENT_SCHEMA_VERSION >= 27
    joined = " ".join(dict(sqlite_schema._MIGRATIONS)[27])
    for table in _TABLES:
        assert f"CREATE TABLE {table}" in joined
    assert "PRIMARY KEY (accession_no, announcement_index)" in joined


def test_postgres_v36_creates_the_same_tables():
    assert postgres_schema.CURRENT_SCHEMA_VERSION >= 36
    assert dict(postgres_schema._MIGRATIONS)[36] == tuple(
        statement for statement in dict(sqlite_schema._MIGRATIONS)[27]
    ), "the two migrations are plain DDL both dialects accept, kept identical"


def _sqlite_columns(conn, table):
    return [(row["name"], row["type"], bool(row["notnull"]) or bool(row["pk"])) for row in
            conn.execute(f"PRAGMA table_info({table})")]


def _postgres_columns(conn, table):
    rows = conn.execute(
        "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND table_name = %s ORDER BY ordinal_position",
        (table,),
    ).fetchall()
    types = {"text": "TEXT", "integer": "INTEGER"}
    return [(row["column_name"], types[row["data_type"]], row["is_nullable"] == "NO") for row in rows]


@pytest.mark.parametrize("table", _TABLES)
def test_both_backends_have_the_same_columns(sqlite_conn, pg_conn, table):  # noqa: F811
    assert _sqlite_columns(sqlite_conn, table) == _postgres_columns(pg_conn, table)


def test_the_columns_are_the_record_fields(sqlite_conn):
    assert [c[0] for c in _sqlite_columns(sqlite_conn, "edgar_6k_filings")] == list(classifier.FILING_FIELDS)
    assert [c[0] for c in _sqlite_columns(sqlite_conn, "edgar_6k_announcements")] == [
        "accession_no", *classifier.ANNOUNCEMENT_FIELDS,
    ]


def test_sqlite_migration_from_v26_is_idempotent(tmp_path):
    conn = sqlite_connection.connect(tmp_path / "state.db")
    try:
        assert sqlite_schema.migrate(conn) == sqlite_schema.CURRENT_SCHEMA_VERSION
        assert sqlite_schema.migrate(conn) == sqlite_schema.CURRENT_SCHEMA_VERSION
        names = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert set(_TABLES) <= names
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Repository behaviour, the same on both backends


def test_a_written_6k_reads_back_exactly(backend):
    conn, repository = backend
    filing, announcements = _classified(UMC_BUNDLE)
    repository.replace_filing(conn, filing, announcements)
    assert repository.get_filing(conn, UMC_BUNDLE) == filing
    assert repository.get_announcements(conn, UMC_BUNDLE) == announcements
    assert len(announcements) == 6


def test_replacing_a_6k_leaves_none_of_its_old_announcements(backend):
    conn, repository = backend
    filing, announcements = _classified(NOKIA)
    repository.replace_filing(conn, filing, announcements)
    fewer = announcements[:2]
    repository.replace_filing(conn, filing.__class__(**{**filing.__dict__, "announcement_count": 2}), fewer)
    assert repository.get_announcements(conn, NOKIA) == fewer
    assert repository.get_filing(conn, NOKIA).announcement_count == 2


def test_a_read_failed_6k_has_a_row_and_no_announcements(backend):
    conn, repository = backend
    filing, _ = _classified(ASML)
    failed = filing.__class__(**{**filing.__dict__, "map_status": "read_failed",
                                 "map_problem": "index:EdgarTimeoutError", "announcement_count": 0})
    repository.replace_filing(conn, failed, ())
    assert repository.get_filing(conn, ASML) == failed
    assert repository.get_announcements(conn, ASML) == ()


def test_filing_states_and_class_counts(backend):
    conn, repository = backend
    for accession in (UMC_BUNDLE, ASML, NOKIA):
        repository.replace_filing(conn, *_classified(accession))
    states = repository.load_filing_states(conn, [UMC_BUNDLE, ASML, "0000000000-00-000000"])
    assert states == {
        UMC_BUNDLE: ("2027-01-02T00:00:00+00:00", classifier.CLASSIFIER_VERSION),
        ASML: ("2027-01-02T00:00:00+00:00", classifier.CLASSIFIER_VERSION),
    }
    assert repository.count_announcements_by_class(conn) == {
        "insider_report": 1 + 7, "interim_report": 1, "monthly_revenue": 1, "results_release": 2,
        "routine_purchase": 4,
    }


def test_a_long_accession_list_is_read_in_chunks(backend):
    conn, repository = backend
    repository.replace_filing(conn, *_classified(ASML))
    many = [f"0000000000-26-{n:06d}" for n in range(1200)] + [ASML]
    assert set(repository.load_filing_states(conn, many)) == {ASML}


def test_the_sqlite_and_postgres_rows_are_the_same(sqlite_conn, pg_conn):  # noqa: F811
    for accession in (UMC_BUNDLE, ASML, NOKIA, "0001193125-26-413417"):
        filing, announcements = _classified(accession)
        sqlite_repository.replace_filing(sqlite_conn, filing, announcements)
        postgres_repository.replace_filing(pg_conn, filing, announcements)
    for accession in (UMC_BUNDLE, ASML, NOKIA, "0001193125-26-413417"):
        assert sqlite_repository.get_filing(sqlite_conn, accession) == postgres_repository.get_filing(pg_conn, accession)
        assert (sqlite_repository.get_announcements(sqlite_conn, accession)
                == postgres_repository.get_announcements(pg_conn, accession))

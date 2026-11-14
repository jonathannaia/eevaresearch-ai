"""The assembled pilot, end to end, against a real Postgres server.

Everything in this file requires the disposable local Postgres test
container described in tests/_postgres_test_support.py, whose fixtures
SKIP rather than fail when it is unreachable. A skipped run proves
nothing — check the skip count before reading a green bar as
verification.

What this file adds over tests/test_filing_read_api_pilot.py, which
runs offline: that file pins the connection LIFECYCLE with a recording
fake; this one serves real rows over a real connection held by a
LEAST-PRIVILEGE role, and checks the under-granted case against the
server rather than against a stand-in.

Credentials are obviously synthetic. The bearer token says so in its
own text, and the database role is created per test with a locally
generated password that is never printed or stored. No real pilot
token is created, read, displayed or stored anywhere.
"""
from __future__ import annotations

import hashlib
import json
import logging

import psycopg
import pytest

from src.api.pilot import (
    PILOT_SUBJECT,
    RATE_LIMITING_IS_A_PRE_EXPOSURE_REQUIREMENT,
    REQUIRED_SELECT_TABLES,
    PilotConfig,
    build_pilot_app,
    readiness,
)
from src.api.request_log import LOGGER_NAME

from tests._postgres_test_support import (  # noqa: F401
    PG_DBNAME,
    PG_HOST,
    PG_PORT,
    pg_conn,
    pg_isolated_connection,
)
from tests.test_filing_read_api_postgres_adapter import (
    _candidate,
    _filing,
    _persist,
)
from tests.test_filing_read_api_postgres_read_role import _ReadRole, read_role  # noqa: F401

_PILOT_TOKEN = "SYNTHETIC-PILOT-TOKEN-not-a-real-credential-0001"
_WRONG_TOKEN = "SYNTHETIC-WRONG-TOKEN-not-a-real-credential-9999"
_PILOT_DIGEST = hashlib.sha256(_PILOT_TOKEN.encode("utf-8")).hexdigest()

_LIST_TABLES = ("candidates", "filing_events")


def _dsn_for(role: _ReadRole) -> str:
    """The role's own DSN. Built from the test-support constants, so no
    DSN literal and no credential appears in this file."""
    return role.dsn()


def _config(role: _ReadRole) -> PilotConfig:
    return PilotConfig(enabled=True, token_sha256=_PILOT_DIGEST, dsn=_dsn_for(role))


def _request(app, method="GET", path="/v1/filings", query="", token=_PILOT_TOKEN):
    environ = {"REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": query}
    if token is not None:
        environ["HTTP_AUTHORIZATION"] = f"Bearer {token}"
    captured: dict = {}
    body = b"".join(app(environ, lambda s, h: captured.update(status=s, headers=dict(h))))
    return (
        int(captured["status"].split()[0]),
        captured["headers"],
        json.loads(body) if body else None,
    )


def _seed(pg_conn) -> None:
    _persist(pg_conn, _candidate("cand-001", _filing("0000000001-26-000001")))


def _granted(role: _ReadRole) -> None:
    role.grant_select(*_LIST_TABLES, "state_transitions")


# ============================================================
# The assembled pilot serves real rows.
# ============================================================


def test_the_pilot_serves_both_endpoints_through_the_least_privilege_role(
    pg_conn, read_role
):
    _seed(pg_conn)
    _granted(read_role)
    app = build_pilot_app(_config(read_role))

    list_status, _h, listed = _request(app)
    detail_status, _h2, detail = _request(app, path="/v1/filings/cand-001")

    assert list_status == detail_status == 200
    assert [i["id"] for i in listed["items"]] == ["cand-001"]
    assert detail["filing"]["id"] == "cand-001"
    # Projection parity across the endpoints, over a real database.
    assert listed["items"][0] == detail["filing"]


def test_the_pilot_projection_is_applied_to_real_rows(pg_conn, read_role):
    """The withheld classes are absent from responses built from rows
    that actually contain them."""
    _seed(pg_conn)
    _granted(read_role)
    stored = pg_conn.execute(
        "SELECT excerpt_original FROM candidates WHERE id = 'cand-001'"
    ).fetchone()
    app = build_pilot_app(_config(read_role))

    _s, _h, detail = _request(app, path="/v1/filings/cand-001")
    filing = detail["filing"]
    rendered = json.dumps(detail, ensure_ascii=False)

    assert stored["excerpt_original"], "the fixture must store an excerpt to withhold"
    assert stored["excerpt_original"] not in rendered
    assert filing["excerpt"] is None
    assert filing["excerpt_translation"] is None
    assert filing["title_translation"] is None
    assert "matched_rules" not in filing["detection"]
    assert filing["detection"]["matched_rules_withheld"] is True
    assert filing["projection"] == {
        "includes_original_excerpt": False,
        "includes_translations": False,
        "includes_matched_rules": False,
    }


def test_the_pilot_still_serves_title_issuer_and_source_link(pg_conn, read_role):
    """Provisional product scope, over a real database."""
    _seed(pg_conn)
    _granted(read_role)
    app = build_pilot_app(_config(read_role))

    _s, _h, detail = _request(app, path="/v1/filings/cand-001")
    filing = detail["filing"]

    assert filing["title"]["text"] == "8-K"
    assert filing["issuer"]["name"] == "Example Semiconductor"
    assert filing["source_link"]["url"].startswith("https://")


def test_filters_and_paging_work_through_the_assembled_app(pg_conn, read_role):
    _persist(
        pg_conn,
        _candidate("cand-a", _filing("0000000001-26-000001", rcept_dt="2026-08-17")),
        _candidate("cand-b", _filing("0000000001-26-000002", rcept_dt="2026-08-19")),
    )
    _granted(read_role)
    app = build_pilot_app(_config(read_role))

    _s, _h, page = _request(app, query="limit=1")
    cursor = page["page"]["next_cursor"]
    _s2, _h2, second = _request(app, query=f"limit=1&cursor={cursor}")
    _s3, _h3, filtered = _request(app, query="filed_from=2026-08-19")

    assert [i["id"] for i in page["items"]] == ["cand-b"]
    assert [i["id"] for i in second["items"]] == ["cand-a"]
    assert [i["id"] for i in filtered["items"]] == ["cand-b"]


def test_an_unauthenticated_request_is_401_and_opens_no_connection(pg_conn, read_role):
    """Observed on the server: no backend appears for the rejected
    request, so authentication really did precede connecting."""
    _seed(pg_conn)
    _granted(read_role)
    app = build_pilot_app(_config(read_role))

    def role_backends() -> int:
        return pg_conn.execute(
            "SELECT count(*) AS n FROM pg_stat_activity WHERE usename = %s",
            (read_role.name,),
        ).fetchone()["n"]

    before = role_backends()
    status, _h, body = _request(app, token=None)
    after = role_backends()

    assert status == 401
    assert body["error"]["code"] == "unauthenticated"
    assert before == after == 0


def test_a_wrong_token_is_401_against_the_real_database_too(pg_conn, read_role):
    _seed(pg_conn)
    _granted(read_role)
    app = build_pilot_app(_config(read_role))

    status, _h, body = _request(app, token=_WRONG_TOKEN)

    assert status == 401
    assert body["error"]["detail"] == "a valid bearer token is required"


def test_connections_are_closed_after_every_served_request(pg_conn, read_role):
    """Counted on the SERVER, not inferred from the client: the role has
    no backend left after the requests complete."""
    _seed(pg_conn)
    _granted(read_role)
    app = build_pilot_app(_config(read_role))

    for _ in range(5):
        assert _request(app)[0] == 200
    remaining = pg_conn.execute(
        "SELECT count(*) AS n FROM pg_stat_activity WHERE usename = %s",
        (read_role.name,),
    ).fetchone()["n"]

    assert remaining == 0


def test_the_request_is_served_in_a_read_only_transaction(pg_conn, read_role):
    """Observable from inside the request: the served connection reports
    `transaction_read_only = on`."""
    _seed(pg_conn)
    _granted(read_role)
    observed: list[str] = []
    real_connect = __import__(
        "src.data_access.postgres_state_db.connection", fromlist=["connect"]
    ).connect

    def connect_and_observe(dsn: str):
        conn = real_connect(dsn)
        return _Observer(conn, observed)

    app = build_pilot_app(_config(read_role), connect=connect_and_observe)

    assert _request(app)[0] == 200
    assert observed == ["on"]


class _Observer:
    """Wraps a REAL connection and records `transaction_read_only` once
    the pilot has set it. Not a fake: every call is delegated."""

    def __init__(self, conn, sink: list[str]) -> None:
        self._conn = conn
        self._sink = sink

    @property
    def read_only(self):
        return self._conn.read_only

    @read_only.setter
    def read_only(self, value):
        self._conn.read_only = value
        self._sink.append(
            self._conn.execute("SHOW transaction_read_only").fetchone()[
                "transaction_read_only"
            ]
        )

    def __getattr__(self, name):
        return getattr(self._conn, name)


def test_reading_through_the_pilot_writes_nothing(pg_conn, read_role):
    _seed(pg_conn)
    _granted(read_role)
    before = pg_conn.execute(
        "SELECT id, version, updated_at FROM candidates ORDER BY id"
    ).fetchall()
    app = build_pilot_app(_config(read_role))

    _request(app)
    _request(app, path="/v1/filings/cand-001")

    after = pg_conn.execute(
        "SELECT id, version, updated_at FROM candidates ORDER BY id"
    ).fetchall()
    assert after == before


# ============================================================
# Under-granted configuration.
# ============================================================


def test_an_under_granted_role_gives_clients_a_sanitized_500(pg_conn, read_role):
    """The detail path needs `state_transitions`. Without it the client
    gets the API's generic 500 — no SQL, no table name, no DSN, no
    credential — while the list path still works."""
    _seed(pg_conn)
    read_role.grant_select(*_LIST_TABLES)  # deliberately missing the third
    app = build_pilot_app(_config(read_role))

    list_status, _h, listed = _request(app)
    detail_status, _h2, detail = _request(app, path="/v1/filings/cand-001")
    rendered = json.dumps(detail)

    assert list_status == 200
    assert [i["id"] for i in listed["items"]] == ["cand-001"]
    assert detail_status == 500
    assert detail["error"]["code"] == "internal_error"
    for leak in ("state_transitions", "candidates", "filing_events", "SELECT",
                 "permission", "psycopg", PG_DBNAME, PG_HOST, read_role.name):
        assert leak not in rendered, leak


def test_an_under_granted_role_is_reported_to_the_operator(pg_conn, read_role):
    """Operator-facing: the report NAMES the missing table, because an
    operator who cannot see which grant is missing cannot fix it. This
    is the report, not a response body."""
    _seed(pg_conn)
    read_role.grant_select(*_LIST_TABLES)

    report = readiness(_config(read_role))
    summary = report.operator_summary()

    assert report.ok is False
    assert [c.name for c in report.failures()] == ["select_privileges"]
    assert "state_transitions" in summary


def test_the_operator_report_carries_no_dsn_or_credential(pg_conn, read_role):
    _seed(pg_conn)
    read_role.grant_select(*_LIST_TABLES)

    summary = readiness(_config(read_role)).operator_summary()

    assert _dsn_for(read_role) not in summary
    assert _PILOT_DIGEST not in summary
    assert _PILOT_TOKEN not in summary
    assert "password=" not in summary


def test_a_role_with_no_grants_at_all_fails_readiness(pg_conn, read_role):
    _seed(pg_conn)
    read_role.grant_select()  # USAGE on the schema only

    report = readiness(_config(read_role))

    assert report.ok is False
    failed = report.failures()[0]
    assert failed.name == "select_privileges"
    for table in REQUIRED_SELECT_TABLES:
        assert table in failed.detail


# ============================================================
# Readiness against a correctly granted role.
# ============================================================


def test_readiness_passes_for_a_correctly_granted_role(pg_conn, read_role):
    _seed(pg_conn)
    _granted(read_role)

    report = readiness(_config(read_role))

    assert report.ok is True, report.operator_summary()
    assert [c.name for c in report.checks] == [
        "configuration", "read_only_transaction", "select_privileges",
        "list_and_detail_queries",
    ]


def test_readiness_still_warns_about_rate_limiting_when_everything_passes(
    pg_conn, read_role
):
    """`ok is True` must not read as "safe to expose"."""
    _seed(pg_conn)
    _granted(read_role)

    report = readiness(_config(read_role))

    assert report.ok is True
    assert RATE_LIMITING_IS_A_PRE_EXPOSURE_REQUIREMENT in report.warnings
    assert "Rate limiting is NOT implemented" in report.operator_summary()


def test_readiness_passes_on_an_empty_database(pg_conn, read_role):
    """It checks that the queries RUN, not that rows exist — so it does
    not need, and must not create, any data."""
    _granted(read_role)

    report = readiness(_config(read_role))

    assert report.ok is True, report.operator_summary()
    assert pg_conn.execute("SELECT count(*) AS n FROM candidates").fetchone()["n"] == 0


def test_readiness_writes_nothing_and_leaves_no_object_behind(pg_conn, read_role):
    """Observed on the server: the schema's table list and row counts
    are identical before and after, and no new relation appeared."""
    _seed(pg_conn)
    _granted(read_role)

    def snapshot():
        tables = pg_conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = current_schema() "
            "ORDER BY tablename"
        ).fetchall()
        rows = pg_conn.execute(
            "SELECT id, version, updated_at FROM candidates ORDER BY id"
        ).fetchall()
        return tables, rows

    before = snapshot()
    report = readiness(_config(read_role))
    after = snapshot()

    assert report.ok is True
    assert before == after


def test_readiness_closes_its_connection(pg_conn, read_role):
    _granted(read_role)

    readiness(_config(read_role))
    remaining = pg_conn.execute(
        "SELECT count(*) AS n FROM pg_stat_activity WHERE usename = %s",
        (read_role.name,),
    ).fetchone()["n"]

    assert remaining == 0


def test_the_read_only_setting_is_reported_separately_from_privileges(
    pg_conn, read_role
):
    """Two distinct checks, so an operator cannot mistake the session
    setting for the permission boundary."""
    _granted(read_role)

    checks = {c.name: c for c in readiness(_config(read_role)).checks}

    assert "read_only_transaction" in checks
    assert "select_privileges" in checks
    assert "not the boundary" in checks["read_only_transaction"].detail
    assert "SELECT granted" in checks["select_privileges"].detail


# ============================================================
# Logging, over the real database.
# ============================================================


def test_a_real_served_request_logs_no_credential_or_dsn(pg_conn, read_role, caplog):
    _seed(pg_conn)
    _granted(read_role)
    app = build_pilot_app(_config(read_role))

    with caplog.at_level(logging.DEBUG):
        _request(app)
        _request(app, path="/v1/filings/cand-001")
        _request(app, token=None)
        _request(app, query="source_name=SEC+EDGAR&limit=2")

    emitted = "\n".join(r.getMessage() for r in caplog.records)

    for secret in (_PILOT_TOKEN, _WRONG_TOKEN, _PILOT_DIGEST, _dsn_for(read_role),
                   read_role.name, PG_DBNAME, str(PG_PORT), "password",
                   "Authorization", "Bearer", "source_name", "SEC+EDGAR"):
        assert secret not in emitted, secret
    assert f"principal={PILOT_SUBJECT}" in emitted


def test_an_under_granted_request_logs_a_server_error_without_the_cause(
    pg_conn, read_role, caplog
):
    _seed(pg_conn)
    read_role.grant_select(*_LIST_TABLES)
    app = build_pilot_app(_config(read_role))

    with caplog.at_level(logging.DEBUG):
        _request(app, path="/v1/filings/cand-001")

    emitted = "\n".join(r.getMessage() for r in caplog.records)

    assert "status=500 outcome=server_error" in emitted
    assert "state_transitions" not in emitted
    assert "permission denied" not in emitted
    assert "Traceback" not in emitted

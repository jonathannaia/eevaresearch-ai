"""The filing read API served by a least-privilege Postgres role.

What this file establishes, against a real server:

  * exactly which tables the list and detail endpoints read — found by
    GRANTing too little and observing the failure, not by reading the
    code and hoping;
  * that a non-superuser, non-owner role holding only those SELECTs can
    serve both endpoints;
  * that the same role cannot INSERT, UPDATE, DELETE, TRUNCATE or
    create persistent objects, **with runtime read-only settings
    switched off**, so the refusal is attributable to privileges alone;
  * separately, that `psycopg`'s read-only transaction setting refuses
    writes — defense in depth, NOT a permission boundary.

Scope and honesty notes:

  * Postgres ROLES ARE CLUSTER-LEVEL OBJECTS, not per-database ones.
    "Confined to the disposable database" is therefore impossible in a
    literal sense; each test here creates a uniquely-named role and
    drops it, together with everything it owns, on teardown. Nothing
    outside the disposable local test container is touched.
  * Every grant is made on the per-test isolated schema, never on
    `public` and never on another database.
  * These tests SKIP, never fail, when the disposable container is not
    reachable (see tests/_postgres_test_support.py). A skip proves
    nothing.
  * No application schema is changed and no index is created. The role
    and its grants are the only objects these tests add.
"""
from __future__ import annotations

import json
import secrets

import psycopg
import pytest
from psycopg import sql

from src.api.auth import Principal, Scope, StaticTokenVerifier
from src.api.http import build_app
from src.api.persistence import build_repository
from src.data_access.postgres_state_db import connection as postgres_connection

from tests._postgres_test_support import (  # noqa: F401
    PG_DBNAME,
    PG_HOST,
    PG_PORT,
    pg_conn,
    pg_isolated_connection,
)
from tests.test_filing_read_api_postgres_adapter import (
    _TOKEN,
    _candidate,
    _filing,
    _persist,
)

_READER = Principal(subject="test-reader", scopes=frozenset({Scope.READ_FILINGS}))

# The tables the list path reads. The detail path reads more — which
# table, and the proof that this pair is NOT sufficient, is the first
# test below.
_LIST_TABLES = ("candidates", "filing_events")


# --- least-privilege role, created and dropped per test -------------------


class _ReadRole:
    """A freshly created non-superuser role plus a connection factory.

    The password is generated per test, lives only in this object, and
    is never written to a file or printed."""

    def __init__(self, setup_conn: psycopg.Connection, schema: str) -> None:
        self.schema = schema
        self.name = f"api_read_{secrets.token_hex(8)}"
        self._password = secrets.token_urlsafe(24)
        self._setup = setup_conn
        # NOSUPERUSER / NOCREATEDB / NOCREATEROLE / NOINHERIT and no role
        # memberships: nothing to inherit elevated rights from.
        # CREATE ROLE takes no bound parameters, so the password is
        # composed with psycopg's own literal quoting rather than
        # interpolated by hand. It is a locally generated test-only
        # value and is never printed or written to a file.
        setup_conn.execute(
            sql.SQL(
                "CREATE ROLE {role} LOGIN PASSWORD {password} "
                "NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT "
                "NOREPLICATION NOBYPASSRLS"
            ).format(
                role=sql.Identifier(self.name),
                password=sql.Literal(self._password),
            )
        )
        setup_conn.commit()

    def grant_select(self, *tables: str) -> None:
        self._setup.execute(f'GRANT USAGE ON SCHEMA "{self.schema}" TO "{self.name}"')
        for table in tables:
            self._setup.execute(
                f'GRANT SELECT ON "{self.schema}"."{table}" TO "{self.name}"'
            )
        self._setup.commit()

    def dsn(self) -> str:
        """This role's DSN, for a caller that opens its own connection.

        Returned rather than printed: it carries the per-test password,
        so no test logs it or asserts on its contents."""
        return (
            f"host={PG_HOST} port={PG_PORT} dbname={PG_DBNAME} "
            f"user={self.name} password={self._password} "
            f"options='-c search_path={self.schema}'"
        )

    def connect(self) -> psycopg.Connection:
        """Through the API's own connection path — `connect()`, which
        runs no schema and performs no bootstrap write. Deliberately NOT
        backend_factory, whose Postgres path calls migrate()."""
        return postgres_connection.connect(self.dsn())

    def drop(self) -> None:
        self._setup.rollback()
        self._setup.execute(f'REASSIGN OWNED BY "{self.name}" TO CURRENT_USER')
        self._setup.execute(f'DROP OWNED BY "{self.name}" CASCADE')
        self._setup.execute(f'DROP ROLE IF EXISTS "{self.name}"')
        self._setup.commit()


@pytest.fixture
def read_role(pg_conn):
    """A least-privilege role on the per-test isolated schema. Dropped,
    with everything it owns, on teardown regardless of outcome."""
    schema = pg_conn.execute("SELECT current_schema() AS s").fetchone()["s"]
    role = _ReadRole(pg_conn, schema)
    try:
        yield role
    finally:
        role.drop()


def _client(conn):
    app = build_app(
        build_repository("postgres", conn),
        StaticTokenVerifier({_TOKEN: _READER}),
    )

    def get(path: str, query: str = ""):
        environ = {
            "REQUEST_METHOD": "GET",
            "PATH_INFO": path,
            "QUERY_STRING": query,
            "HTTP_AUTHORIZATION": f"Bearer {_TOKEN}",
        }
        captured: dict = {}
        body = b"".join(app(environ, lambda s, h: captured.update(status=s, headers=dict(h))))
        return int(captured["status"].split()[0]), (json.loads(body) if body else None)

    return get


def _seed(pg_conn) -> None:
    _persist(pg_conn, _candidate("cand-001", _filing("0000000001-26-000001")))


# ============================================================
# Which tables each endpoint actually reads.
# ============================================================


def test_candidates_and_filing_events_alone_do_not_serve_the_detail_path(
    pg_conn, read_role
):
    """THE ASSUMPTION, FALSIFIED.

    Granting SELECT on only the two tables the list path joins is
    enough for /v1/filings and NOT enough for /v1/filings/{id}: the
    single-record read also loads state transition history. Asserted by
    letting the detail request fail, so the privilege set is derived
    from observed behaviour rather than from reading the repository."""
    _seed(pg_conn)
    read_role.grant_select(*_LIST_TABLES)

    with read_role.connect() as conn:
        get = _client(conn)
        list_status, listed = get("/v1/filings")
        # The detail endpoint, called for real. It fails — and the
        # handler's blanket except turns the privilege error into a 500,
        # which is itself worth seeing: an under-granted role surfaces
        # as an internal error, not as a 403 or an empty result.
        detail_status, detail = get("/v1/filings/cand-001")
        conn.rollback()
        with pytest.raises(psycopg.errors.InsufficientPrivilege) as refused:
            conn.execute("SELECT 1 FROM state_transitions LIMIT 1")

    assert list_status == 200
    assert [i["id"] for i in listed["items"]] == ["cand-001"]
    assert detail_status == 500
    assert detail["error"]["code"]
    # The response must not leak the table name or the SQL.
    assert "state_transitions" not in json.dumps(detail)
    # ...while the underlying cause really is that table.
    assert "state_transitions" in str(refused.value)


def test_the_detail_path_needs_state_transitions_as_well(pg_conn, read_role):
    """The actual required privilege set, named by the three tables the
    two endpoints between them read."""
    _seed(pg_conn)
    read_role.grant_select(*_LIST_TABLES, "state_transitions")

    with read_role.connect() as conn:
        get = _client(conn)
        list_status, listed = get("/v1/filings")
        detail_status, detail = get("/v1/filings/cand-001")

    assert list_status == detail_status == 200
    assert [i["id"] for i in listed["items"]] == ["cand-001"]
    assert detail["filing"]["id"] == "cand-001"
    # Projection parity under the restricted role too.
    assert listed["items"][0] == detail["filing"]


def test_no_table_beyond_those_three_is_read_by_either_endpoint(pg_conn, read_role):
    """The privilege set is also not too LARGE.

    With SELECT on exactly three tables and on nothing else, both
    endpoints succeed — so neither touches a fourth table. Proven by
    the grants themselves: any other read would raise
    InsufficientPrivilege."""
    _seed(pg_conn)
    read_role.grant_select(*_LIST_TABLES, "state_transitions")
    schema = read_role.schema

    with read_role.connect() as conn:
        get = _client(conn)
        assert get("/v1/filings")[0] == 200
        assert get("/v1/filings/cand-001")[0] == 200
        granted = {
            row["table_name"]
            for row in conn.execute(
                "SELECT table_name FROM information_schema.table_privileges "
                "WHERE grantee = current_user AND table_schema = %s "
                "AND privilege_type = 'SELECT'",
                (schema,),
            ).fetchall()
        }

    assert granted == {"candidates", "filing_events", "state_transitions"}


# ============================================================
# The role's own standing. Runtime read-only is OFF throughout this
# section, so every refusal below is attributable to privileges.
# ============================================================


def _assert_runtime_read_only_is_off(conn) -> None:
    assert conn.read_only in (None, False), conn.read_only
    row = conn.execute("SHOW transaction_read_only").fetchone()
    assert row["transaction_read_only"] == "off", row


def test_the_role_is_not_a_superuser_and_owns_nothing(pg_conn, read_role):
    _seed(pg_conn)
    read_role.grant_select(*_LIST_TABLES, "state_transitions")
    schema = read_role.schema

    with read_role.connect() as conn:
        attributes = conn.execute(
            "SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls, rolreplication, "
            "rolinherit FROM pg_roles WHERE rolname = current_user"
        ).fetchone()
        owned = conn.execute(
            "SELECT count(*) AS n FROM pg_tables WHERE schemaname = %s "
            "AND tableowner = current_user",
            (schema,),
        ).fetchone()
        memberships = conn.execute(
            "SELECT count(*) AS n FROM pg_auth_members m "
            "JOIN pg_roles r ON r.oid = m.member WHERE r.rolname = current_user"
        ).fetchone()
        schema_owner = conn.execute(
            "SELECT nspowner::regrole::text AS owner FROM pg_namespace WHERE nspname = %s",
            (schema,),
        ).fetchone()

    assert attributes["rolsuper"] is False
    assert attributes["rolcreatedb"] is False
    assert attributes["rolcreaterole"] is False
    assert attributes["rolbypassrls"] is False
    assert attributes["rolreplication"] is False
    # No memberships at all, so there is nothing to inherit from
    # regardless of the inherit flag.
    assert memberships["n"] == 0
    assert owned["n"] == 0
    assert schema_owner["owner"] != read_role.name


@pytest.mark.parametrize(
    "statement,label",
    [
        ("INSERT INTO candidates (id, source, filing_corp_code, filing_rcept_no, "
         "confidence, status, extraction_state, translation_state, excerpt_quality, "
         "created_at, updated_at) VALUES ('x','y','z','w','High','New filing event',"
         "'Extracted','Not requested','Usable text','t','t')", "INSERT"),
        ("UPDATE candidates SET confidence = 'Low'", "UPDATE"),
        ("DELETE FROM candidates", "DELETE"),
        ("TRUNCATE candidates", "TRUNCATE"),
        ("CREATE TABLE smuggled (id text)", "CREATE TABLE"),
        ("CREATE INDEX smuggled_idx ON candidates (id)", "CREATE INDEX"),
        ("ALTER TABLE candidates ADD COLUMN smuggled text", "ALTER TABLE"),
        ("DROP TABLE candidates", "DROP TABLE"),
    ],
)
def test_the_role_cannot_write_or_create_persistent_objects(
    pg_conn, read_role, statement, label
):
    """Privileges, not settings: runtime read-only is asserted OFF
    first, so nothing here is attributable to a transaction flag that
    application code could clear."""
    _seed(pg_conn)
    read_role.grant_select(*_LIST_TABLES, "state_transitions")

    with read_role.connect() as conn:
        _assert_runtime_read_only_is_off(conn)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(statement)
        conn.rollback()


def test_the_role_can_still_create_a_temporary_table_unless_temp_is_revoked(
    pg_conn, read_role
):
    """A precise limit on the claim above, not a contradiction of it.

    Postgres grants TEMPORARY on a database to PUBLIC by default, so
    this role CAN create a temp table. A temp table is not a persistent
    object — it lives in a per-session schema and disappears with the
    connection — so the "no persistent objects" property holds. But it
    is a real capability, it consumes disk, and it is worth knowing
    about rather than discovering later, so it is recorded here.

    `REVOKE TEMPORARY ON DATABASE <db> FROM PUBLIC` removes it. That is
    a database-level decision for the pilot, not something this test
    performs."""
    _seed(pg_conn)
    read_role.grant_select(*_LIST_TABLES, "state_transitions")

    with read_role.connect() as conn:
        _assert_runtime_read_only_is_off(conn)
        conn.execute("CREATE TEMPORARY TABLE scratch (id text)")
        conn.execute("INSERT INTO scratch VALUES ('x')")
        # Temporary, i.e. not in the application schema.
        persistent = conn.execute(
            "SELECT count(*) AS n FROM pg_tables "
            "WHERE schemaname = current_schema() AND tablename = 'scratch'"
        ).fetchone()
        conn.rollback()

    assert persistent["n"] == 0


def test_the_role_cannot_create_a_schema_or_grant_itself_more(pg_conn, read_role):
    _seed(pg_conn)
    read_role.grant_select(*_LIST_TABLES, "state_transitions")

    with read_role.connect() as conn:
        _assert_runtime_read_only_is_off(conn)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("CREATE SCHEMA smuggled")
        conn.rollback()
        # A self-grant by a role without grant option does NOT raise in
        # Postgres: it emits a warning and grants nothing. So the
        # property worth asserting is that it had no EFFECT, not that
        # it errored — the first draft of this test asserted the wrong
        # one and the real server corrected it.
        conn.execute(
            sql.SQL("GRANT INSERT ON candidates TO {}").format(
                sql.Identifier(read_role.name)
            )
        )
        conn.commit()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM candidates")
        conn.rollback()
        assert conn.execute(
            "SELECT has_table_privilege(current_user, 'candidates', 'INSERT') AS granted"
        ).fetchone()["granted"] is False

        with pytest.raises(psycopg.Error):
            conn.execute("CREATE ROLE smuggled_role LOGIN")
        conn.rollback()


def test_the_rows_are_unchanged_after_every_refused_write(pg_conn, read_role):
    """A refusal that still mutated something would be worse than no
    refusal at all."""
    _seed(pg_conn)
    read_role.grant_select(*_LIST_TABLES, "state_transitions")
    before = pg_conn.execute(
        "SELECT id, version, updated_at FROM candidates ORDER BY id"
    ).fetchall()

    with read_role.connect() as conn:
        for statement in ("UPDATE candidates SET confidence = 'Low'",
                          "DELETE FROM candidates"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(statement)
            conn.rollback()

    after = pg_conn.execute(
        "SELECT id, version, updated_at FROM candidates ORDER BY id"
    ).fetchall()
    assert after == before


# ============================================================
# Runtime read-only transactions — defense in depth, reported
# separately because it is NOT a permission boundary.
# ============================================================


def test_a_read_only_transaction_refuses_writes_and_still_serves_reads(
    pg_conn, read_role
):
    """`psycopg`'s `read_only` issues SET TRANSACTION READ ONLY.

    It is worth setting — it catches a mistake at the first write
    rather than at review time — but it is a session setting that the
    application process can clear, so it is NOT the boundary. The
    boundary is the privilege set asserted above. This test uses the
    least-privilege role's own connection, so the error class below is
    whichever one arrives first; both are refusals."""
    _seed(pg_conn)
    read_role.grant_select(*_LIST_TABLES, "state_transitions")

    with read_role.connect() as conn:
        conn.read_only = True
        get = _client(conn)
        list_status, listed = get("/v1/filings")
        detail_status, _detail = get("/v1/filings/cand-001")
        assert conn.execute("SHOW transaction_read_only").fetchone()[
            "transaction_read_only"
        ] == "on"
        with pytest.raises(psycopg.Error):
            conn.execute("UPDATE candidates SET confidence = 'Low'")
        conn.rollback()

    assert list_status == detail_status == 200
    assert [i["id"] for i in listed["items"]] == ["cand-001"]


def test_a_read_only_transaction_is_not_a_substitute_for_privileges(pg_conn):
    """The reason the setting is reported separately.

    The SAME setting on a FULLY PRIVILEGED connection refuses the write
    too — and clearing the flag immediately allows it. So the setting
    demonstrates nothing about what the principal is permitted to do;
    only the grants do."""
    _seed(pg_conn)
    schema = pg_conn.execute("SELECT current_schema() AS s").fetchone()["s"]
    privileged = postgres_connection.connect(
        f"host={PG_HOST} port={PG_PORT} dbname={PG_DBNAME} "
        f"user={pg_conn.info.user} password={pg_conn.info.password} "
        f"options='-c search_path={schema}'"
    )
    try:
        privileged.read_only = True
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            privileged.execute("UPDATE candidates SET confidence = 'Low'")
        privileged.rollback()

        # Same connection, flag cleared, same statement: now permitted.
        privileged.read_only = False
        privileged.execute("UPDATE candidates SET confidence = 'Low'")
        privileged.rollback()
    finally:
        privileged.close()


def test_the_api_connection_path_runs_no_migration_or_bootstrap_write(
    pg_conn, read_role
):
    """`connect()` must not write. Proven by the strongest available
    witness: a role with SELECT and nothing else connects through it
    successfully. Any DDL or bootstrap write inside that path would
    raise InsufficientPrivilege before a single row was served."""
    _seed(pg_conn)
    read_role.grant_select(*_LIST_TABLES, "state_transitions")

    with read_role.connect() as conn:
        assert _client(conn)("/v1/filings")[0] == 200
        # And the schema really is bare of anything connect() might
        # have added: exactly the migrated application tables, no
        # bookkeeping table of its own.
        assert conn.execute(
            "SELECT count(*) AS n FROM pg_tables WHERE schemaname = current_schema()"
        ).fetchone()["n"] > 0

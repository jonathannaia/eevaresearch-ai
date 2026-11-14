"""Application assembly for a private pilot — local only, not deployed.

This is the module that puts the pieces together: one bearer token
identified by its SHA-256 digest, the `PILOT_PROJECTION`, the
Postgres repository, a read-only connection opened per request through
the non-migrating path, and a request log that cannot carry a
credential.

It starts nothing. Importing this module opens no connection, resolves
no hostname, reads no environment variable and touches no database;
`build_pilot_app` does not connect either. A connection is opened when
an AUTHENTICATED request arrives, and closed before the response
leaves. There is no `if __name__ == "__main__"`, no server, and no
module-level app instance.

--- Order of operations, and why ---

  1. method check, then authentication  (`http.preflight` — no database)
  2. open the connection                (only if 1 passed)
  3. set the transaction read-only
  4. serve through `http.handle`
  5. close the connection               (success, rejection, exception)

Step 1 precedes step 2 so an unauthenticated or wrong-method caller
cannot make this process open a database connection at all. That is
both a resource property — no connection per junk request — and a
small anti-probing one.

--- The permission boundary ---

The boundary is the DATABASE GRANTS on the role in the DSN: SELECT on
`candidates`, `filing_events` and `state_transitions`, and nothing
else. That is enforced by Postgres and cannot be undone by this code.

`connection.read_only = True` is applied as well, and it is NOT the
boundary: it is a session setting this very process could clear, and it
refuses writes identically on a fully privileged connection, so it
demonstrates nothing about what the caller is permitted to do. It is
here to turn a mistake into an immediate error. The two are kept
distinct in the readiness report for the same reason.

--- Not in this patch ---

RATE LIMITING IS ABSENT, and this is a PRE-EXPOSURE REQUIREMENT, not
an optional extra. Nothing here bounds requests per caller, per token
or per connection, so a single credential holder can open a connection
per request as fast as they can issue them — which is also a database
connection-exhaustion path, not merely a bandwidth one. A reachable
deployment needs request-rate limiting and a connection bound (a pool
or a cap) before it is exposed to anything. `readiness()` reports this
so an operator cannot read a green check as "ready to expose".

Also absent, deliberately: hosting and process management, TLS
termination, a connection pool, token rotation beyond reconfiguring a
digest, audit logging of served rows, and any Render configuration.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from src.api.auth import (
    DigestTokenVerifier,
    InvalidTokenDigestError,
    Principal,
    Scope,
    TokenVerifier,
    normalize_token_digest,
)
from src.api.contracts import API_VERSION
from src.api.http import Response, handle, preflight
from src.api.persistence import PostgresFilingRepository
from src.api.request_log import LOGGER_NAME, log_request
from src.api.service import PILOT_PROJECTION
from src.data_access.postgres_state_db import connection as postgres_connection

# The pilot principal is fixed, not derived from the credential: one
# token, one subject, one scope. A second caller means a second
# deployment, which is a decision rather than a configuration value.
PILOT_SUBJECT = "pilot-reader"
PILOT_SCOPES = frozenset({Scope.READ_FILINGS})

# The tables the two endpoints read, measured rather than assumed —
# the list path joins the first two, and the detail path also loads
# transition history. See tests/test_filing_read_api_postgres_read_role.py.
REQUIRED_SELECT_TABLES: tuple[str, ...] = (
    "candidates",
    "filing_events",
    "state_transitions",
)

# What an operator is told when readiness fails. Clients never see any
# of this; they get the API's ordinary sanitized 500.
RATE_LIMITING_IS_A_PRE_EXPOSURE_REQUIREMENT = (
    "Rate limiting is NOT implemented. This build opens one database connection per "
    "authenticated request with no per-caller request bound and no connection cap, so "
    "a single credential holder can exhaust connections. Request-rate limiting and a "
    "connection bound are required before this is exposed to any network."
)
READ_ONLY_SETTING_IS_NOT_THE_BOUNDARY = (
    "The permission boundary is the database grants on the configured role. The "
    "read-only transaction setting applied per request is defense in depth only: it is "
    "a session setting this process can clear, and it refuses writes identically on a "
    "fully privileged connection, so it evidences nothing about the caller's rights."
)
TOKEN_ENTROPY_IS_THE_OPERATORS_RESPONSIBILITY = (
    "Only a SHA-256 digest is configured, so this process cannot check how the token "
    "was generated. SHA-256 is fast by design: a low-entropy token is brute-forcible "
    "from its digest offline. Generate the token from a CSPRNG."
)


class PilotNotConfiguredError(RuntimeError):
    """Raised when the pilot cannot be assembled as configured.

    A construction-time failure on purpose: a disabled or incompletely
    configured pilot must not produce an app object that answers
    requests, because an app that exists is an app something can route
    traffic to. The message names the MISSING SETTING and never its
    value."""


@dataclass(frozen=True)
class PilotConfig:
    """Everything the pilot needs, passed in rather than read.

    Nothing here reads the environment, `Settings`, or a file: a caller
    supplies the values, so there is exactly one place that decides
    where they come from and this module cannot pick up a production
    DSN by accident.

    `dsn` and `token_sha256` are excluded from `repr` so that a
    traceback, a debugger, a log of a dataclass or an `assert` failure
    cannot print them. A DSN usually contains a database password; the
    digest is not a secret but is frequently confused with one, and
    neither has any business in a log line."""

    enabled: bool
    token_sha256: str = field(repr=False, default="")
    dsn: str = field(repr=False, default="")
    subject: str = PILOT_SUBJECT

    def require_complete(self) -> None:
        """Strict validation. Raises rather than returning a flag, so a
        caller cannot proceed past an invalid configuration by ignoring
        a return value."""
        if not self.enabled:
            raise PilotNotConfiguredError(
                "the pilot API is disabled; set enabled=True to assemble it"
            )
        if not isinstance(self.dsn, str) or not self.dsn.strip():
            raise PilotNotConfiguredError(
                "the pilot API has no database DSN configured"
            )
        if not isinstance(self.token_sha256, str) or not self.token_sha256.strip():
            raise PilotNotConfiguredError(
                "the pilot API has no bearer-token SHA-256 digest configured"
            )
        # Raises InvalidTokenDigestError, which is deliberately a
        # DIFFERENT exception from "not configured": a typo and an
        # unconfigured pilot are different operator problems.
        normalize_token_digest(self.token_sha256)

    def verifier(self) -> TokenVerifier:
        return DigestTokenVerifier.from_digest(
            self.token_sha256, subject=self.subject, scopes=PILOT_SCOPES,
        )

    def principal(self) -> Principal:
        return Principal(subject=self.subject, scopes=PILOT_SCOPES)


@dataclass(frozen=True)
class ReadinessCheck:
    """One named check and what it found. `detail` is OPERATOR-facing
    and may name a table; it never contains a DSN, a credential, or
    SQL."""

    name: str
    ok: bool
    detail: str


@dataclass(frozen=True)
class PilotReadiness:
    """The whole report. `ok` is true only when every check passed —
    and `ok` still does not mean "safe to expose", because rate
    limiting is absent; `warnings` says so every time."""

    ok: bool
    checks: tuple[ReadinessCheck, ...]
    warnings: tuple[str, ...]

    def failures(self) -> tuple[ReadinessCheck, ...]:
        return tuple(check for check in self.checks if not check.ok)

    def operator_summary(self) -> str:
        lines = [f"pilot readiness: {'OK' if self.ok else 'NOT READY'}"]
        for check in self.checks:
            lines.append(f"  [{'pass' if check.ok else 'FAIL'}] {check.name}: {check.detail}")
        for warning in self.warnings:
            lines.append(f"  [warn] {warning}")
        return "\n".join(lines)


def _privilege_check(conn) -> ReadinessCheck:
    """Reads `has_table_privilege` for each required table.

    A catalogue read, so it neither writes nor depends on the tables
    containing anything."""
    missing: list[str] = []
    for table in REQUIRED_SELECT_TABLES:
        row = conn.execute(
            "SELECT has_table_privilege(current_user, %s, 'SELECT') AS granted",
            (table,),
        ).fetchone()
        if not row["granted"]:
            missing.append(table)
    if missing:
        return ReadinessCheck(
            name="select_privileges",
            ok=False,
            detail=(
                "the configured role lacks SELECT on: "
                + ", ".join(missing)
                + ". The list endpoint needs candidates and filing_events; the detail "
                "endpoint also needs state_transitions."
            ),
        )
    return ReadinessCheck(
        name="select_privileges",
        ok=True,
        detail="SELECT granted on " + ", ".join(REQUIRED_SELECT_TABLES),
    )


def _query_check(conn) -> ReadinessCheck:
    """Runs the real queries, bounded, and writes nothing.

    The list query is the actual paged query with `limit=1`. The detail
    query is the actual single-record read for an id that cannot exist,
    so it exercises the three statements of that path and must return
    None. Neither inserts, updates, migrates or creates anything, and
    no row content is kept or reported."""
    repository = PostgresFilingRepository(connection=conn)
    from src.api.contracts import FilingListQuery

    try:
        repository.list_filings(FilingListQuery(limit=1), 2)
    except Exception:
        return ReadinessCheck(
            name="list_query",
            ok=False,
            detail="the list query could not be executed against the configured database",
        )
    try:
        found = repository.get_filing(
            "readiness-probe-id-that-cannot-exist-00000000"
        )
    except Exception:
        return ReadinessCheck(
            name="detail_query",
            ok=False,
            detail=(
                "the detail query could not be executed; it reads state_transitions in "
                "addition to candidates and filing_events"
            ),
        )
    if found is not None:  # pragma: no cover - would mean a colliding id exists
        return ReadinessCheck(
            name="detail_query",
            ok=False,
            detail="the readiness probe id unexpectedly matched a record",
        )
    return ReadinessCheck(
        name="list_and_detail_queries",
        ok=True,
        detail="both endpoints' queries executed; no row content inspected",
    )


def readiness(
    config: PilotConfig,
    *,
    connect=postgres_connection.connect,
) -> PilotReadiness:
    """Operator-facing readiness, read-only throughout.

    Checks configuration, then the role's SELECT privileges, then that
    both endpoints' real queries execute. It does NOT migrate, create,
    bootstrap, seed or write anything: the connection is opened through
    `postgres_state_db.connection.connect`, which runs no schema, and
    is set read-only before any statement. `backend_factory`'s Postgres
    path is deliberately not used, because it calls `migrate()`.

    Never raises for a database problem — an operator needs the report,
    not a traceback — and never puts a DSN, a credential or SQL into
    one."""
    warnings = (
        RATE_LIMITING_IS_A_PRE_EXPOSURE_REQUIREMENT,
        READ_ONLY_SETTING_IS_NOT_THE_BOUNDARY,
        TOKEN_ENTROPY_IS_THE_OPERATORS_RESPONSIBILITY,
    )
    try:
        config.require_complete()
    except (PilotNotConfiguredError, InvalidTokenDigestError) as problem:
        return PilotReadiness(
            ok=False,
            checks=(ReadinessCheck("configuration", False, str(problem)),),
            warnings=warnings,
        )
    checks: list[ReadinessCheck] = [
        ReadinessCheck("configuration", True, "enabled, with a DSN and a valid token digest")
    ]

    try:
        conn = connect(config.dsn)
    except Exception:
        # The exception text can contain the host, the user, and
        # sometimes the password, so none of it is reported.
        checks.append(ReadinessCheck(
            "database_connection", False,
            "could not connect to the configured database (details withheld: a "
            "connection error can contain the DSN)",
        ))
        return PilotReadiness(ok=False, checks=tuple(checks), warnings=warnings)

    try:
        conn.read_only = True
        checks.append(ReadinessCheck(
            "read_only_transaction", True,
            "the connection is set read-only (defense in depth, not the boundary)",
        ))
        checks.append(_privilege_check(conn))
        if checks[-1].ok:
            checks.append(_query_check(conn))
    except Exception:
        checks.append(ReadinessCheck(
            "database_probe", False,
            "the readiness probe failed against the configured database",
        ))
    finally:
        try:
            conn.rollback()
        except Exception:  # pragma: no cover - rollback of a read-only probe
            pass
        conn.close()

    return PilotReadiness(
        ok=all(check.ok for check in checks), checks=tuple(checks), warnings=warnings,
    )


def build_pilot_app(
    config: PilotConfig,
    *,
    connect=postgres_connection.connect,
    logger: logging.Logger | None = None,
    clock=time.perf_counter,
):
    """A WSGI callable for the pilot, or an exception.

    Refuses to build when the pilot is disabled or its credential
    configuration is missing or malformed — so there is no such thing
    as a half-configured pilot app that merely rejects everything, and
    an operator finds out at assembly rather than from a 401 they have
    to diagnose.

    Opens NOTHING here. `connect` is injected so a test supplies its
    own; the default is the non-migrating path.

    Every response is bound by `PILOT_PROJECTION`, which withholds the
    original excerpt, both translations and `detection.matched_rules`.
    It still serves the filing title, the issuer name and the validated
    source link — a provisional product scope, not a clearance to
    redistribute a source's text."""
    config.require_complete()
    verifier = config.verifier()
    log = logger or logging.getLogger(LOGGER_NAME)

    def app(environ: dict, start_response):
        started = clock()
        method = environ.get("REQUEST_METHOD", "GET") or "GET"
        path = environ.get("PATH_INFO", "") or ""
        subject: str | None = None

        # Step 1: method and authentication, with no database involved.
        gated = preflight(method, environ.get("HTTP_AUTHORIZATION"), verifier)
        if isinstance(gated, Response):
            response = gated
        else:
            subject = gated.subject
            # Step 2: only now is a connection opened.
            response = _serve_authenticated(
                method=method,
                path=path,
                query_string=environ.get("QUERY_STRING", "") or "",
                authorization_header=environ.get("HTTP_AUTHORIZATION"),
                verifier=verifier,
                connect=connect,
                dsn=config.dsn,
            )

        log_request(
            log,
            method=method,
            path=path,
            status=response.status,
            duration_ms=(clock() - started) * 1000.0,
            principal_subject=subject,
        )
        start_response(response.status_line, [list(h) for h in response.headers])
        if method.upper() == "HEAD":
            return [b""]
        return [response.body]

    return app


def _serve_authenticated(
    *,
    method: str,
    path: str,
    query_string: str,
    authorization_header: str | None,
    verifier: TokenVerifier,
    connect,
    dsn: str,
) -> Response:
    """Open, serve, close. One connection, one request.

    `handle` re-runs the method and authentication checks. That
    duplication is deliberate: every response shape in this API is
    produced by `handle` and nowhere else, so the pilot does not get
    its own 401 or its own 500 that could drift from the real one. The
    cost is one extra constant-time digest comparison.

    The connection is closed on every path — success, a rejection
    inside `handle`, and an exception — because `finally` runs for all
    three. A connection error becomes the API's ordinary sanitized
    500: the caller is told nothing about the database, which is what
    keeps a DSN or a table name out of a response body."""
    from src.api.contracts import INTERNAL_ERROR_DETAIL, ApiError, ApiErrorCode
    from src.api.http import _error_response

    try:
        conn = connect(dsn)
    except Exception:
        return _error_response(ApiError(ApiErrorCode.INTERNAL, INTERNAL_ERROR_DETAIL))

    try:
        # Defense in depth, applied before any statement. The grants on
        # the role are the boundary; see the module docstring.
        conn.read_only = True
        return handle(
            method=method,
            path=path,
            query_string=query_string,
            authorization_header=authorization_header,
            repository=PostgresFilingRepository(connection=conn),
            verifier=verifier,
            policy=PILOT_PROJECTION,
        )
    except Exception:
        return _error_response(ApiError(ApiErrorCode.INTERNAL, INTERNAL_ERROR_DETAIL))
    finally:
        try:
            conn.rollback()
        except Exception:  # pragma: no cover
            pass
        conn.close()


__all__ = [
    "API_VERSION",
    "PILOT_SCOPES",
    "PILOT_SUBJECT",
    "PilotConfig",
    "PilotNotConfiguredError",
    "PilotReadiness",
    "RATE_LIMITING_IS_A_PRE_EXPOSURE_REQUIREMENT",
    "READ_ONLY_SETTING_IS_NOT_THE_BOUNDARY",
    "REQUIRED_SELECT_TABLES",
    "ReadinessCheck",
    "TOKEN_ENTROPY_IS_THE_OPERATORS_RESPONSIBILITY",
    "build_pilot_app",
    "readiness",
]

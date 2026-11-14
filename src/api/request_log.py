"""Request logging for the filing API — an allowlist, not a filter.

The design decision that matters: this module builds a record from
NAMED fields and never receives the request. There is no `environ`
parameter, no headers argument, no body argument and no query-string
argument, so there is no value to forget to scrub. A leak would require
adding a parameter, which is a visible change rather than an oversight.

WHAT IS LOGGED
  * `route` — the route TEMPLATE (`/v1/filings`, `/v1/filings/{id}`),
    never the concrete path. A filing id is a pipeline identifier
    rather than a secret, but it is also not needed to understand
    traffic, and templates are what makes the log aggregatable.
  * `status` — the HTTP status actually sent.
  * `outcome` — a coarse label (`ok`, `client_error`, `server_error`)
    so a reader does not have to classify codes.
  * `duration_ms` — wall time for the whole request, measured by the
    caller.
  * `principal` — the authenticated subject, or `-` when there is
    none. A subject is an opaque label chosen by configuration; a
    token never reaches this module.
  * `method` — GET or HEAD.

WHAT IS NEVER LOGGED, and cannot be
  Authorization headers, any other header, bearer tokens, token
  digests, the raw query string, filter values, response bodies, row
  contents, DSNs, database passwords, SQL, exception messages and
  tracebacks. None of these is a parameter of anything here.

An exception's details are deliberately absent even from the
server_error path. The host process may well want them; a request log
that is shipped off the box is not where they belong, and
`src/api/pilot.py` records the failure as a status without a reason
rather than embedding one.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

LOGGER_NAME = "eeva.api.request"

# The route templates this API has. `UNMATCHED` covers a path that
# routed nowhere, so a 404 does not put an arbitrary caller-supplied
# path into the log.
ROUTE_COLLECTION = "/v1/filings"
ROUTE_DETAIL = "/v1/filings/{id}"
ROUTE_UNMATCHED = "unmatched"

_NO_PRINCIPAL = "-"


def route_template(path: str) -> str:
    """The template a concrete path belongs to.

    Derived from the SHAPE of the path only. The detail template is
    returned without the id, so nothing caller-supplied is carried
    through: a request for `/v1/filings/../../etc/passwd` logs as
    `unmatched`, not as itself."""
    normalized = (path or "").rstrip("/") or (path or "")
    if normalized == ROUTE_COLLECTION:
        return ROUTE_COLLECTION
    prefix = f"{ROUTE_COLLECTION}/"
    if normalized.startswith(prefix):
        remainder = normalized[len(prefix):]
        if remainder and "/" not in remainder:
            return ROUTE_DETAIL
    return ROUTE_UNMATCHED


def outcome_for(status: int) -> str:
    if status >= 500:
        return "server_error"
    if status >= 400:
        return "client_error"
    return "ok"


@dataclass(frozen=True)
class RequestLogRecord:
    """One request's outcome. Every field is safe to emit by
    construction — see the module docstring."""

    method: str
    route: str
    status: int
    duration_ms: float
    principal: str = _NO_PRINCIPAL

    @property
    def outcome(self) -> str:
        return outcome_for(self.status)

    def to_message(self) -> str:
        return (
            f"method={self.method} route={self.route} status={self.status} "
            f"outcome={self.outcome} duration_ms={self.duration_ms:.1f} "
            f"principal={self.principal}"
        )


def log_request(
    logger: logging.Logger,
    *,
    method: str,
    path: str,
    status: int,
    duration_ms: float,
    principal_subject: str | None = None,
) -> RequestLogRecord:
    """Emit one request record and return it.

    `path` is converted to a template here and the concrete path is
    discarded, so a caller cannot accidentally pass the raw path
    through to the log. Returned so a test can assert on the record
    without parsing the log line.

    Level follows the outcome: a server error is a WARNING because it
    is the operator's problem; a client error is INFO because it is
    the caller's and is not actionable at 4xx volume."""
    record = RequestLogRecord(
        method=(method or "").upper(),
        route=route_template(path),
        status=status,
        duration_ms=duration_ms,
        principal=principal_subject or _NO_PRINCIPAL,
    )
    logger.log(
        logging.WARNING if record.outcome == "server_error" else logging.INFO,
        record.to_message(),
    )
    return record

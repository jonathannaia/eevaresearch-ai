"""A WSGI adapter over `service.py` — stdlib only, and never served.

This module defines a callable. It does NOT bind a port, start a
thread, or run on import: there is no `if __name__ == "__main__"`, no
`make_server` call, and no `app` instance created at module scope with
a live store behind it. A test builds one with
`build_app(repository, verifier)` and calls it in-process.

No new dependency: WSGI is a calling convention, not a package. A real
deployment would put a WSGI server in front of this, which is part of
the work the branch report lists as still requiring approval.

Routing is deliberately tiny and literal — two paths, GET and HEAD
only. There is no router library, no middleware stack, and no path
pattern language, because two endpoints do not need one and each
indirection would be somewhere a write path could later be added
without anyone noticing.
"""
from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from urllib.parse import parse_qs

from src.api.auth import DenyAllVerifier, Principal, TokenVerifier, authenticate
from src.api.contracts import (
    API_VERSION,
    INTERNAL_ERROR_DETAIL,
    ApiError,
    ApiErrorCode,
    parse_list_query,
)
from src.api.repository import FilingReadRepository
from src.api.service import FULL_PROJECTION, ProjectionPolicy, get_filing, list_filings

_COLLECTION_PATH = f"/{API_VERSION}/filings"
_READ_METHODS = frozenset({"GET", "HEAD"})

# Sent on every response. A read-only JSON API that never sets a cookie
# and never reflects HTML still benefits from these: `nosniff` stops a
# browser treating a JSON body as HTML, and the restrictive CSP plus
# `DENY` mean a response that somehow reaches a browser context cannot
# load or frame anything.
_SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"),
    ("Referrer-Policy", "no-referrer"),
    ("Cache-Control", "no-store"),
)


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes
    headers: tuple[tuple[str, str], ...]

    @property
    def status_line(self) -> str:
        from http import HTTPStatus

        try:
            phrase = HTTPStatus(self.status).phrase
        except ValueError:  # pragma: no cover - only for a non-standard code
            phrase = "Unknown"
        return f"{self.status} {phrase}"


def _json_response(status: int, payload: dict) -> Response:
    body = json.dumps(payload, ensure_ascii=False, sort_keys=False).encode("utf-8")
    headers = (
        ("Content-Type", "application/json; charset=utf-8"),
        ("Content-Length", str(len(body))),
        *_SECURITY_HEADERS,
    )
    return Response(status=status, body=body, headers=headers)


def _error_response(error: ApiError) -> Response:
    response = _json_response(error.http_status, error.to_dict())
    if error.code is ApiErrorCode.METHOD_NOT_ALLOWED:
        return Response(
            status=response.status, body=response.body,
            headers=response.headers + (("Allow", "GET, HEAD"),),
        )
    if error.code is ApiErrorCode.UNAUTHENTICATED:
        # RFC 7235: a 401 must say how to authenticate. The realm is a
        # fixed label and reveals nothing about configured tokens.
        return Response(
            status=response.status, body=response.body,
            headers=response.headers + (("WWW-Authenticate", 'Bearer realm="filings"'),),
        )
    return response


def handle(
    method: str,
    path: str,
    query_string: str,
    authorization_header: str | None,
    repository: FilingReadRepository,
    verifier: TokenVerifier,
    policy: ProjectionPolicy = FULL_PROJECTION,
) -> Response:
    """The whole request lifecycle.

    `policy` decides which content classes the response may carry. It
    defaults to `FULL_PROJECTION`, so every existing caller behaves
    exactly as before; a deployment that must withhold original
    excerpts or machine translations passes `METADATA_ONLY` (or its own
    policy) to `build_app` and every response from that app is bound by
    it. The policy is applied in the SERVICE, not by filtering a
    rendered body — a withheld class is never projected, so it cannot
    be forgotten on one code path.

    Order matters and is the point: method, then authentication, then
    routing, then parameter validation. Authentication precedes routing
    so an unauthenticated caller cannot use 404-vs-401 to discover
    which paths exist.

    Any exception from the repository or the verifier becomes a
    sanitized 500. Nothing from the exception reaches the response: not
    its message, not its type, not a traceback, and not the query or
    identifier that triggered it. A caller learns only that the request
    could not be served, which is all they are owed and all that can be
    said without risking a leak."""
    try:
        return _dispatch(
            method, path, query_string, authorization_header, repository, verifier, policy,
        )
    except Exception:
        # Deliberately bare: a repository or verifier may raise anything,
        # and the response must not depend on which. Logging belongs to
        # the host, which can see the exception; this function cannot
        # put it in a body.
        return _error_response(ApiError(ApiErrorCode.INTERNAL, INTERNAL_ERROR_DETAIL))


def preflight(
    method: str,
    authorization_header: str | None,
    verifier: TokenVerifier,
) -> Response | Principal:
    """The checks that precede routing: method, then authentication.

    Neither needs a repository, which is the point of exposing it. A
    host that opens a database connection per request can call this
    first and open nothing at all for a rejected request — see
    `src/api/pilot.py`. `_dispatch` calls the same function, so the two
    paths cannot drift into answering a rejected request differently.

    Returns the `Response` to send, or the `Principal` to proceed
    with."""
    if method.upper() not in _READ_METHODS:
        return _error_response(ApiError(
            ApiErrorCode.METHOD_NOT_ALLOWED,
            f"{method.upper()} is not supported; this API is read-only",
        ))
    principal = authenticate(authorization_header, verifier)
    if isinstance(principal, ApiError):
        return _error_response(principal)
    return principal


def _dispatch(
    method: str,
    path: str,
    query_string: str,
    authorization_header: str | None,
    repository: FilingReadRepository,
    verifier: TokenVerifier,
    policy: ProjectionPolicy,
) -> Response:
    gated = preflight(method, authorization_header, verifier)
    if isinstance(gated, Response):
        return gated
    principal = gated

    normalized = path.rstrip("/") or path
    if normalized == _COLLECTION_PATH:
        query = parse_list_query(parse_qs(query_string, keep_blank_values=True))
        if isinstance(query, ApiError):
            return _error_response(query)
        result = list_filings(query, repository, principal, policy)
        if isinstance(result, ApiError):
            return _error_response(result)
        return _json_response(200, result.to_dict())

    if normalized.startswith(f"{_COLLECTION_PATH}/"):
        filing_id = normalized[len(_COLLECTION_PATH) + 1:]
        if "/" in filing_id:
            return _error_response(ApiError(ApiErrorCode.NOT_FOUND, "no such resource"))
        if query_string:
            return _error_response(ApiError(
                ApiErrorCode.INVALID_REQUEST,
                "this endpoint takes no query parameters",
            ))
        found = get_filing(filing_id, repository, principal, policy)
        if isinstance(found, ApiError):
            return _error_response(found)
        return _json_response(200, {
            "api_version": API_VERSION,
            "filing": found.to_dict(),
        })

    return _error_response(ApiError(ApiErrorCode.NOT_FOUND, "no such resource"))


def build_app(
    repository: FilingReadRepository,
    verifier: TokenVerifier | None = None,
    policy: ProjectionPolicy = FULL_PROJECTION,
) -> Callable[[dict, Callable], Iterable[bytes]]:
    """A WSGI callable bound to one repository, one verifier and one
    projection policy.

    `verifier` defaults to `DenyAllVerifier`, so an app built without
    one answers 401 to everything rather than serving data. `policy`
    defaults to `FULL_PROJECTION`, so an app built without one behaves
    exactly as it did before the parameter existed — the default is
    deliberately the permissive one, because a deployment that needs to
    withhold content states that explicitly rather than relying on a
    default nobody set."""
    resolved = verifier or DenyAllVerifier()

    def app(environ: dict, start_response: Callable) -> Iterable[bytes]:
        response = handle(
            method=environ.get("REQUEST_METHOD", "GET"),
            path=environ.get("PATH_INFO", "") or "",
            query_string=environ.get("QUERY_STRING", "") or "",
            authorization_header=environ.get("HTTP_AUTHORIZATION"),
            repository=repository,
            verifier=resolved,
            policy=policy,
        )
        # HEAD keeps the status line and every header the equivalent
        # GET would send — Content-Length included, per RFC 9110 §9.3.2
        # — and emits no body. That holds for error responses too: a
        # HEAD to a missing filing is a 404 with 404's headers and no
        # body, not a 200 and not an empty 404 with the headers
        # recomputed for an empty payload.
        start_response(response.status_line, [list(h) for h in response.headers])
        if environ.get("REQUEST_METHOD", "GET").upper() == "HEAD":
            return [b""]
        return [response.body]

    return app

"""The authentication boundary — a TEST boundary, and deny-by-default.

What this is: a seam with the right shape, so the handlers cannot be
written as if authentication were somebody else's problem, and so the
403/401 paths are exercised by tests.

What this is NOT: a credential system. It reads no environment
variable, no file, no secret store, and no database. The default
verifier accepts NOTHING, so a deployment that forgot to configure a
real verifier fails closed with 401 rather than open. Supplying a real
verifier is part of the deployment work listed in the branch report.

Tokens are compared with `hmac.compare_digest` and are never echoed,
logged, or included in an error body.
"""
from __future__ import annotations

import hmac
from dataclasses import dataclass, field
from enum import Enum
from typing import Protocol

from src.api.contracts import ApiError, ApiErrorCode

_BEARER_PREFIX = "bearer "


class Scope(str, Enum):
    """The only scopes this read-only API knows. There is no write
    scope, because there is no write path."""

    READ_FILINGS = "filings:read"


@dataclass(frozen=True)
class Principal:
    """Who is calling. `subject` is an opaque identifier for logging; a
    token never appears here."""

    subject: str
    scopes: frozenset[Scope]

    def has(self, scope: Scope) -> bool:
        return scope in self.scopes


class TokenVerifier(Protocol):
    """Maps a presented bearer token to a principal, or None."""

    def verify(self, token: str) -> Principal | None: ...


@dataclass(frozen=True)
class DenyAllVerifier(TokenVerifier):
    """The default. Accepts nothing, so an unconfigured deployment is
    closed rather than open."""

    def verify(self, token: str) -> Principal | None:
        return None


@dataclass(frozen=True)
class StaticTokenVerifier(TokenVerifier):
    """FOR TESTS AND LOCAL USE ONLY.

    An in-memory token->principal table, supplied by the caller. It is
    not a credential store: nothing is read from the environment or
    persisted, and the tokens live only as long as the object. A
    constant-time comparison is used anyway, so the local path does not
    teach a timing-unsafe pattern that would get copied into a real
    verifier."""

    tokens: dict[str, Principal] = field(default_factory=dict)

    def verify(self, token: str) -> Principal | None:
        for known, principal in self.tokens.items():
            if hmac.compare_digest(known, token):
                return principal
        return None


def authenticate(
    authorization_header: str | None, verifier: TokenVerifier,
) -> Principal | ApiError:
    """Bearer-token authentication.

    Every failure returns the same 401 detail. A header that is missing,
    malformed, or carries an unknown token are not distinguished to the
    caller: telling them which would let them probe for valid token
    shapes. Nothing from the header is echoed back."""
    unauthenticated = ApiError(
        ApiErrorCode.UNAUTHENTICATED,
        "a valid bearer token is required",
    )
    if not authorization_header:
        return unauthenticated
    header = authorization_header.strip()
    if not header.casefold().startswith(_BEARER_PREFIX):
        return unauthenticated
    token = header[len(_BEARER_PREFIX):].strip()
    if not token:
        return unauthenticated
    principal = verifier.verify(token)
    if principal is None:
        return unauthenticated
    return principal


def require(principal: Principal, scope: Scope) -> ApiError | None:
    """Authorization, separate from authentication: a valid token
    without the scope is 403, not 401."""
    if principal.has(scope):
        return None
    return ApiError(
        ApiErrorCode.FORBIDDEN, f"this token lacks the {scope.value} scope",
    )

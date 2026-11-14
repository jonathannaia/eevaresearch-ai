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

import hashlib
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


# --- the pilot verifier ---------------------------------------------------
#
# One token, configured as its SHA-256 digest. The plaintext token never
# exists in this process, in the repository, or in any artifact this code
# writes: the operator generates it, hands the digest to the
# configuration, and keeps the token itself.
#
# WHAT A DIGEST DOES AND DOES NOT BUY. It means a leaked configuration
# value cannot be replayed as a credential, and that no log, core dump
# or traceback of THIS process can contain the token unless a request
# carrying it is being handled. It is NOT password hashing: SHA-256 is
# fast by design, so a LOW-ENTROPY token would be brute-forcible from
# its digest offline. The verifier cannot check entropy — it never sees
# the token's generation — so sufficient entropy is the operator's
# responsibility, stated here rather than implied. The readiness check
# in `src/api/pilot.py` says the same thing to the operator.

_SHA256_HEX_LENGTH = 64
# A presented token shorter than this is rejected without a digest
# comparison. It is a guard against a trivially guessable credential
# being accepted because its digest happened to be configured, not a
# security control, and it leaks nothing: the response is the same 401.
MINIMUM_TOKEN_LENGTH = 32


class InvalidTokenDigestError(ValueError):
    """Raised when a configured digest is not a SHA-256 hex digest.

    Deliberately a construction-time failure rather than a verifier
    that quietly accepts nothing: a typo in the configured digest and a
    deliberate deny-all are different situations, and silently
    conflating them would let a misconfigured pilot look like a
    correctly locked-down one."""


def normalize_token_digest(configured: object) -> str:
    """Strict validation of a configured SHA-256 digest.

    Accepts exactly one shape: 64 hexadecimal characters, in either
    case, with surrounding whitespace allowed because a value arriving
    from an environment variable or a file commonly carries a trailing
    newline. Everything else raises — wrong length, non-hex characters,
    an empty value, a non-string, embedded whitespace, a `0x` prefix.

    Returns the lowercase form, so comparison is against a single
    canonical spelling.

    The error message describes the SHAPE that was wrong and never
    includes the configured value: a digest is not a secret, but a
    misconfiguration is often a pasted secret, and this function cannot
    tell which it was handed."""
    if not isinstance(configured, str):
        raise InvalidTokenDigestError(
            "the pilot token digest must be a string of 64 hex characters; "
            f"got {type(configured).__name__}"
        )
    candidate = configured.strip()
    if not candidate:
        raise InvalidTokenDigestError(
            "the pilot token digest is empty; expected 64 hex characters"
        )
    if len(candidate) != _SHA256_HEX_LENGTH:
        raise InvalidTokenDigestError(
            "the pilot token digest must be exactly 64 hex characters "
            f"(a SHA-256 digest); got a value of length {len(candidate)}"
        )
    stripped = candidate.lower()
    if any(character not in "0123456789abcdef" for character in stripped):
        raise InvalidTokenDigestError(
            "the pilot token digest must contain only hex characters 0-9a-f; "
            "the configured value contains at least one other character"
        )
    return stripped


@dataclass(frozen=True)
class DigestTokenVerifier(TokenVerifier):
    """Accepts exactly one bearer token, identified by its SHA-256
    digest, and maps it to one fixed principal.

    No token table, no store, no lookup by prefix, and no second
    credential: a pilot has one caller, and a verifier that cannot
    express a second token cannot grow one by accident. Rotating the
    credential means configuring a new digest and rebuilding the app.

    The digest is validated at construction (see
    `normalize_token_digest`), so a malformed configuration fails where
    an operator will see it rather than at the first request.

    Comparison is `hmac.compare_digest` over the hex digests. Both
    operands are fixed-length hex, so the comparison is over equal
    lengths and does not reveal a prefix match through timing. The
    presented token is hashed first, which also means its length does
    not influence comparison time."""

    token_sha256: str
    principal: Principal

    @classmethod
    def from_digest(
        cls,
        token_sha256: object,
        *,
        subject: str,
        scopes: frozenset[Scope] = frozenset({Scope.READ_FILINGS}),
    ) -> "DigestTokenVerifier":
        """The construction path that validates. Prefer it to calling
        the dataclass directly, which would accept any string."""
        return cls(
            token_sha256=normalize_token_digest(token_sha256),
            principal=Principal(subject=subject, scopes=frozenset(scopes)),
        )

    def verify(self, token: str) -> Principal | None:
        if not isinstance(token, str) or len(token) < MINIMUM_TOKEN_LENGTH:
            return None
        presented = hashlib.sha256(token.encode("utf-8")).hexdigest()
        if hmac.compare_digest(self.token_sha256, presented):
            return self.principal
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

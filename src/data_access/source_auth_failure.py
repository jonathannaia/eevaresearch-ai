"""Recognising a credential failure from a filing source, and saying so
loudly.

WHY THIS EXISTS. scripts/radar_worker.py catches every provider
exception in one place and records `failure_code=type(exc).__name__`.
That makes a rejected API key and a network blip look identical in the
scan status — both land as "DartError" — and nothing anywhere raises
its voice.

That gap is not theoretical, and the way it was found makes the point
better than an outage would have. DART filings had gone quiet for a few
days while EDGAR kept arriving, and nothing in the system could say
whether the source was broken or simply had nothing material to report
— so it was investigated by hand, and the investigation reached the
wrong conclusion (a diagnostic script was mis-constructing the client,
not a rejected key). A source going quiet and a source being broken
look identical from outside. This is what makes them distinguishable.

A credential failure is categorically different from a transient one.
It does not heal on the next tick, it silently freezes one source's
coverage while the others keep moving, and it needs a person. So it
gets its own failure code and an ERROR-level log line with a fixed,
greppable event name.

CLASSIFICATION IS BY TYPE AND STATUS, NEVER BY MESSAGE TEXT. Provider
messages are localised — DART answers in Korean — and substring
matching on them would break the first time a provider rewords
anything.

NOTHING HERE TOUCHES A CREDENTIAL. It reads exception types and status
codes only; no key, no header and no response body passes through this
module, which is also why the log line it writes is safe to ship to any
aggregator.
"""
from __future__ import annotations

import logging

from src.data_access.dart.errors import DartApiError, DartConfigError, DartError
from src.data_access.edgar.errors import EdgarApiError, EdgarConfigError, EdgarError
from src.data_access.edinet.errors import (
    EdinetApiError,
    EdinetConfigError,
    EdinetError,
    EdinetForbiddenError,
    EdinetUnauthorizedError,
)

#: The failure_code written to ProviderScanStatus instead of a bare
#: exception class name. Distinct on purpose: Coverage and the Radar
#: status block can single this out without re-deriving it.
AUTH_FAILURE_CODE = "source_auth_failure"

#: The one event name to grep for, in the worker's logs or anywhere they
#: are shipped. Stable — the failure-alerting work keys off this.
AUTH_FAILURE_EVENT = "source_auth_failure"

#: DART answers 100 for a key it does not accept and 101 for one it
#: refuses to serve ("improper access"). Both are credential problems
#: and neither resolves by retrying. Every other DART status — 013 no
#: data, 020 rate limit, 800/900 service — is something else.
_DART_AUTH_STATUSES = frozenset({"100", "101"})

#: HTTP's own credential statuses, for the two sources that speak them.
_HTTP_AUTH_STATUSES = frozenset({401, 403})

_logger = logging.getLogger("eeva.source_auth")


def is_auth_failure(exc: BaseException) -> bool:
    """True when `exc` says the source rejected (or never received) our
    credential, as opposed to failing for any other reason."""
    # A missing credential is a credential failure: the source never
    # even got the chance to reject it, and a person still has to act.
    if isinstance(exc, (DartConfigError, EdgarConfigError, EdinetConfigError)):
        return True
    if isinstance(exc, (EdinetUnauthorizedError, EdinetForbiddenError)):
        return True
    if isinstance(exc, DartApiError):
        return str(exc.status) in _DART_AUTH_STATUSES
    if isinstance(exc, (EdgarApiError, EdinetApiError)):
        return exc.status in _HTTP_AUTH_STATUSES
    return False


def is_source_error(exc: BaseException) -> bool:
    """True for any error raised by one of the three filing clients —
    used to tell a provider failure apart from a bug in our own code."""
    return isinstance(exc, (DartError, EdgarError, EdinetError))


def failure_code_for(exc: BaseException) -> str:
    """What to record on ProviderScanStatus. An auth failure gets its
    own code; everything else keeps the exception class name the worker
    has always written, so no existing status value changes meaning."""
    return AUTH_FAILURE_CODE if is_auth_failure(exc) else type(exc).__name__


def log_auth_failure(source: str, exc: BaseException, logger: logging.Logger | None = None) -> bool:
    """Log loudly if `exc` is a credential failure. Returns whether it
    was, so a caller can branch without classifying twice.

    The line carries the source, the exception type and, where the
    provider gave one, its status code — enough to act on, and nothing
    that could be a secret.
    """
    if not is_auth_failure(exc):
        return False
    status = getattr(exc, "status", None)
    (logger or _logger).error(
        'event="%s" source="%s" error_type="%s" provider_status="%s" '
        "message=\"filing source rejected our credential; this source's coverage is "
        'frozen until it is replaced, and it will not recover by retrying"',
        AUTH_FAILURE_EVENT, source, type(exc).__name__, "" if status is None else status,
    )
    return True

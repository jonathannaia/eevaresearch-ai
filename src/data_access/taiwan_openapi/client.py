"""Read-only HTTP client for the six TWSE/TPEx OpenAPI endpoints. Dormant.

Off unless EDGE_TWSE_TPEX_OPENAPI_ENABLED is set (`Settings.
twse_tpex_openapi_enabled`). With it off, `read()` returns "unavailable
(disabled)" without making a request, and no HTTP session is created.
Importing this module makes no request either.

When on, per endpoint and per client (one client is one run):

- one read. A second `read()` of the same endpoint in the same run is
  refused without a request;
- GET only, with `Accept: application/json`, our User-Agent and a
  timeout. Redirects are not followed: a 3xx is a failed read, so we only
  ever read the URL we were agreed to read;
- at most one retry, and only after a network error (a timeout or a
  failed connection), where no response arrived. An HTTP error status,
  a body that is not JSON or a schema failure is never retried. After
  the retry fails, the endpoint is unavailable;
- the response's Last-Modified header is recorded with the read, as
  received and in UTC. The research (design/research/taiwan-coverage.md,
  section 2.1) found daily batches: TWSE's at about 21:24 UTC, TPEx's at
  about 15:30 UTC. Two weeks of these pin the batch times;
- the body must be JSON (`Content-Type: application/json`, UTF-8), then
  pass `schema.check_payload`.

Nothing is stored. An unavailable read carries a reason code and a short
safe detail, never a response body or exception text.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests

from src.data_access.taiwan_openapi.endpoints import ENDPOINTS, Endpoint
from src.data_access.taiwan_openapi.schema import ReadStatus, Reason, Record, SchemaResult, check_payload

USER_AGENT = "EevaResearch-TaiwanOpenAPI/1.0 (read-only; contact: eevaresearch@gmail.com)"
REQUEST_HEADERS = {"User-Agent": USER_AGENT, "Accept": "application/json"}
DEFAULT_TIMEOUT_SECONDS = 20.0
_JSON_MEDIA_TYPE = "application/json"


@dataclass(frozen=True)
class LastModified:
    #: The header exactly as received; None when the response had none.
    as_received: str | None
    #: The same moment in UTC; None when absent or unreadable.
    at_utc: datetime | None

    @classmethod
    def from_header(cls, value: str | None) -> LastModified:
        if value is None:
            return cls(None, None)
        try:
            parsed = parsedate_to_datetime(value)
        except (TypeError, ValueError, IndexError):
            return cls(value, None)
        if parsed is None or parsed.tzinfo is None:
            return cls(value, None)
        return cls(value, parsed.astimezone(timezone.utc))


_NO_LAST_MODIFIED = LastModified(None, None)


@dataclass(frozen=True)
class EndpointRead:
    endpoint: Endpoint
    status: ReadStatus
    records: tuple[Record, ...]
    reason: Reason | None
    detail: str
    #: When our request started (UTC); None if no request was made.
    read_at_utc: datetime | None
    duration_ms: float | None
    #: HTTP requests made: 0 (refused), 1, or 2 (one retry).
    attempts: int
    http_status: int | None
    last_modified: LastModified
    missing_keys: tuple[str, ...] = ()
    unexpected_keys: tuple[str, ...] = ()

    @property
    def item_count(self) -> int | None:
        """The number of items read; None when the read failed (never 0
        for a failure: zero means the read was fine and empty)."""
        return None if self.status is ReadStatus.UNAVAILABLE else len(self.records)

    @property
    def schema_status(self) -> str:
        if self.status is ReadStatus.OK:
            return "ok"
        if self.status is ReadStatus.EMPTY:
            return "ok (no rows to check)"
        if self.reason in (Reason.SCHEMA_MISMATCH, Reason.VALUE_UNREADABLE, Reason.NOT_AN_ARRAY):
            return f"failed: {self.detail}"
        return "not checked (the read failed)"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class TaiwanOpenApiClient:
    def __init__(
        self,
        *,
        enabled: bool,
        session: requests.Session | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        clock: Callable[[], datetime] = _utc_now,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._enabled = enabled is True
        self._session = session
        self._owns_session = False
        self._timeout = timeout
        self._clock = clock
        self._monotonic = monotonic
        self._read_this_run: set[str] = set()

    @property
    def enabled(self) -> bool:
        return self._enabled

    def __enter__(self) -> TaiwanOpenApiClient:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def close(self) -> None:
        if self._owns_session and self._session is not None:
            self._session.close()
        self._session = None
        self._owns_session = False

    def _http(self) -> requests.Session:
        if self._session is None:
            self._session = requests.Session()
            self._owns_session = True
        return self._session

    def _refused(self, endpoint: Endpoint, reason: Reason, detail: str) -> EndpointRead:
        return EndpointRead(endpoint=endpoint, status=ReadStatus.UNAVAILABLE, records=(), reason=reason,
                            detail=detail, read_at_utc=None, duration_ms=None, attempts=0, http_status=None,
                            last_modified=_NO_LAST_MODIFIED)

    def _get_once(self, endpoint: Endpoint) -> requests.Response:
        return self._http().get(endpoint.url, headers=dict(REQUEST_HEADERS), timeout=self._timeout,
                                allow_redirects=False)

    def read(self, endpoint: Endpoint) -> EndpointRead:
        if not self._enabled:
            return self._refused(endpoint, Reason.DISABLED,
                                 "EDGE_TWSE_TPEX_OPENAPI_ENABLED is off: no request was made")
        if endpoint.key in self._read_this_run:
            return self._refused(endpoint, Reason.ALREADY_READ,
                                 "this endpoint was already read in this run: no second request")
        self._read_this_run.add(endpoint.key)

        read_at = self._clock()
        started = self._monotonic()
        attempts = 0
        response: requests.Response | None = None
        failure: tuple[Reason, str] | None = None
        try:
            attempts = 1
            response = self._get_once(endpoint)
        except (requests.Timeout, requests.ConnectionError):
            # A network error: no response arrived. One retry, no more.
            try:
                attempts = 2
                response = self._get_once(endpoint)
            except requests.Timeout:
                failure = (Reason.TIMEOUT, f"timed out twice (limit {self._timeout:g} s each)")
            except requests.ConnectionError:
                failure = (Reason.NETWORK_ERROR, "network error on the request and on its one retry")
            except requests.RequestException:
                failure = (Reason.REQUEST_ERROR, "the retry could not be sent")
        except requests.RequestException:
            failure = (Reason.REQUEST_ERROR, "the request could not be sent")
        duration_ms = (self._monotonic() - started) * 1000.0

        def done(result: SchemaResult, http_status: int | None, last_modified: LastModified) -> EndpointRead:
            return EndpointRead(endpoint=endpoint, status=result.status, records=result.records,
                                reason=result.reason, detail=result.detail, read_at_utc=read_at,
                                duration_ms=duration_ms, attempts=attempts, http_status=http_status,
                                last_modified=last_modified, missing_keys=result.missing_keys,
                                unexpected_keys=result.unexpected_keys)

        def unavailable(reason: Reason, detail: str) -> SchemaResult:
            return SchemaResult(status=ReadStatus.UNAVAILABLE, reason=reason, detail=detail)

        if response is None:
            reason, detail = failure or (Reason.REQUEST_ERROR, "no response")
            return done(unavailable(reason, detail), None, _NO_LAST_MODIFIED)

        status_code = response.status_code
        last_modified = LastModified.from_header(response.headers.get("Last-Modified"))
        if status_code != 200:
            return done(unavailable(Reason.HTTP_STATUS, f"HTTP {status_code}"), status_code, last_modified)
        media_type = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if media_type != _JSON_MEDIA_TYPE:
            return done(unavailable(Reason.NOT_JSON, "the response is not application/json"),
                        status_code, last_modified)
        try:
            payload = json.loads(response.content.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return done(unavailable(Reason.NOT_JSON, "the body is not valid UTF-8 JSON"), status_code, last_modified)
        return done(check_payload(endpoint, payload), status_code, last_modified)

    def read_all(self, endpoints: Iterable[Endpoint] = ENDPOINTS) -> tuple[EndpointRead, ...]:
        return tuple(self.read(endpoint) for endpoint in endpoints)


def client_from_settings(settings, **kwargs) -> TaiwanOpenApiClient:
    """The client as configured: on only if EDGE_TWSE_TPEX_OPENAPI_ENABLED."""
    return TaiwanOpenApiClient(enabled=settings.twse_tpex_openapi_enabled is True, **kwargs)

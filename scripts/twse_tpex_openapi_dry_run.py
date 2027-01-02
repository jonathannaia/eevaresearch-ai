"""Taiwan T1 dry run: read the six TWSE/TPEx OpenAPI endpoints once and
print, per endpoint, the item count, Last-Modified, the schema status
and the read time (design/research/taiwan-coverage.md, section 9).

DRY RUN ONLY. It writes nothing: no database, no file, no cache. It is
not imported by any worker or page.

It does nothing unless EDGE_TWSE_TPEX_OPENAPI_ENABLED is set. With the
flag off it prints that no request was made and exits with code 2. With
it on, it makes one GET per endpoint (at most one retry after a network
error) to the exchanges' public OpenAPI hosts:

    EDGE_TWSE_TPEX_OPENAPI_ENABLED=1 .venv/bin/python -m scripts.twse_tpex_openapi_dry_run

Do not run it with the flag on until TWSE and TPEx have answered the T0
questions (section 3.4).

Exit codes: 0 every endpoint read (some may be empty), 1 at least one
endpoint unavailable, 2 the flag is off.
"""

from __future__ import annotations

import sys
from typing import TextIO

from src.config.settings import get_settings
from src.data_access.taiwan_openapi.client import EndpointRead, client_from_settings
from src.data_access.taiwan_openapi.endpoints import ENDPOINTS
from src.data_access.taiwan_openapi.schema import ReadStatus

EXIT_OK = 0
EXIT_UNAVAILABLE = 1
EXIT_DISABLED = 2


def _last_modified(read: EndpointRead) -> str:
    lm = read.last_modified
    if read.http_status is None:
        return "-"
    if lm.as_received is None:
        return "absent"
    if lm.at_utc is None:
        return f"{lm.as_received} (unreadable)"
    return lm.at_utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def _items(read: EndpointRead) -> str:
    if read.status is ReadStatus.UNAVAILABLE:
        return f"unavailable ({read.reason.value})"
    if read.status is ReadStatus.EMPTY:
        return "0 (read fine, empty)"
    return str(read.item_count)


def _read_time(read: EndpointRead) -> str:
    if read.read_at_utc is None:
        return "-"
    took = f", took {read.duration_ms:.0f} ms" if read.duration_ms is not None else ""
    retry = ", after one retry" if read.attempts == 2 else ""
    return read.read_at_utc.strftime("%Y-%m-%dT%H:%M:%SZ") + took + retry


def report(reads: tuple[EndpointRead, ...], out: TextIO) -> None:
    print("TWSE/TPEx OpenAPI dry run: read only, nothing is written.", file=out)
    for read in reads:
        print(f"\n{read.endpoint.key} ({read.endpoint.market.value})  {read.endpoint.url}", file=out)
        print(f"  items          {_items(read)}", file=out)
        print(f"  Last-Modified  {_last_modified(read)}", file=out)
        print(f"  schema         {read.schema_status}", file=out)
        print(f"  read at (UTC)  {_read_time(read)}", file=out)
        if read.status is ReadStatus.UNAVAILABLE and read.detail:
            print(f"  detail         {read.detail}", file=out)


def main(*, settings=None, session=None, out: TextIO = sys.stdout) -> int:
    settings = settings or get_settings()
    if not settings.twse_tpex_openapi_enabled:
        print("EDGE_TWSE_TPEX_OPENAPI_ENABLED is off: no request was made.", file=out)
        return EXIT_DISABLED
    with client_from_settings(settings, session=session) as client:
        reads = client.read_all(ENDPOINTS)
    report(reads, out)
    return EXIT_UNAVAILABLE if any(r.status is ReadStatus.UNAVAILABLE for r in reads) else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())

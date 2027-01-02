"""The fetch step for the Form 6-K document map (design/research/
fpi-coverage.md §8, PR F1), dormant behind
`EDGE_EDGAR_6K_DOCUMENT_MAP_ENABLED` (off by default).

`edgar_pipeline.run_pipeline` calls `run_step` only when the flag is on,
and last: after the scan and candidate processing have made all of their
requests. With the flag off, nothing here runs and the scan is unchanged.

When it runs, it maps the 6-K and 6-K/A filings the scan found new, plus
any filing still pending or failed from earlier runs:
- one request for the filing index page;
- one request for each document `six_k_document_map.documents_to_read`
  names;
- everything goes through the production `EdgarClient`, and its
  throttle, like every other EDGAR read.

It stores the map only, in `edgar_6k_document_maps.json` in the scan's
cache directory, next to the scan's own `edgar_filing_events.json`. It
classifies nothing, creates no candidate and publishes nothing; F2 is the
first reader.

Bounds and failure handling:
- at most `MAX_FILINGS_PER_RUN` filings a run, oldest first;
- a read that fails is retried on later runs, up to `MAX_ATTEMPTS` in
  all;
- a rate-limit or forbidden answer from SEC stops the step for this run,
  leaving the rest pending;
- a failure is recorded as the exception's class name only, never its
  text.
"""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

from src.data_access.edgar import six_k_document_map as document_map
from src.data_access.edgar.client import EdgarClient
from src.data_access.edgar.errors import EdgarError, EdgarForbiddenError, EdgarRateLimitError
from src.models.models import FilingEvent

STORE_FILENAME = "edgar_6k_document_maps.json"
MAX_FILINGS_PER_RUN = 10
MAX_ATTEMPTS = 3
# Entries for filings older than this are dropped from the store. The
# scan never looks back further than 90 days, so such a filing can never
# come back as new.
STORE_RETENTION_DAYS = 120
STATUS_PENDING = "pending"


@dataclass(frozen=True)
class MapStepReport:
    attempted: int = 0
    mapped: int = 0
    no_content: int = 0
    read_failed: int = 0
    # Filings the next run will try: never tried yet, or failed fewer
    # than MAX_ATTEMPTS times.
    still_pending: int = 0
    # The SEC answer that stopped this run early, as a class name
    # ("EdgarRateLimitError", "EdgarForbiddenError"), or None.
    stopped_by: str | None = None

    def summary_line(self) -> str:
        line = (
            f"EDGAR: 6-K document map — attempted={self.attempted} mapped={self.mapped} "
            f"no_content={self.no_content} read_failed={self.read_failed} pending={self.still_pending}"
        )
        return line + (f" stopped_by={self.stopped_by}" if self.stopped_by else "")


def _store_path(cache_dir: Path) -> Path:
    return Path(cache_dir) / STORE_FILENAME


def load_store(cache_dir: Path) -> dict[str, dict]:
    """Entries by accession number. A missing file is an empty store; an
    unreadable one raises, so a broken store is never silently replaced
    by an empty one."""
    path = _store_path(cache_dir)
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("6-K document map store is not a JSON object.")
    return data


def _save_store(cache_dir: Path, store: dict[str, dict]) -> None:
    path = _store_path(cache_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".edgar_6k_maps.", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(store, handle, ensure_ascii=False, sort_keys=True)
    os.replace(tmp, path)


def fetch_and_map(client: EdgarClient, cik: str, accession_no: str, primary_document: str) -> document_map.SixKDocumentMap:
    """Read one filing's index and content documents and map them. A
    rate-limit or forbidden answer propagates to the caller; any other
    EDGAR error makes the map read_failed."""
    try:
        index_html = document_map.decode_document(
            client.fetch_document(cik, accession_no, f"{accession_no}-index.htm")
        )
    except (EdgarRateLimitError, EdgarForbiddenError):
        raise
    except EdgarError as exc:
        return document_map.read_failed(f"index:{type(exc).__name__}")

    wanted = document_map.documents_to_read(index_html, accession_no, primary_document)
    documents: dict[str, bytes | None] = {}
    for filename in wanted or ():
        try:
            documents[filename] = client.fetch_document(cik, accession_no, filename)
        except (EdgarRateLimitError, EdgarForbiddenError):
            raise
        except EdgarError as exc:
            # One failed document makes the whole map read_failed, so the
            # rest are not read.
            return document_map.read_failed(f"document:{type(exc).__name__}")
    return document_map.map_filing(index_html, accession_no, primary_document, documents)


def _new_entry(filing: FilingEvent) -> dict:
    return {
        "accession": filing.rcept_no,
        "cik": filing.corp_code,
        "company": filing.corp_name,
        "form": filing.pblntf_ty,
        "filing_date": filing.rcept_dt,
        "primary_document": filing.primary_document,
        "status": STATUS_PENDING,
        "attempts": 0,
    }


def _is_six_k(filing: FilingEvent) -> bool:
    return (filing.source_name == "SEC EDGAR"
            and (filing.pblntf_ty or "").strip().upper() in document_map.SIX_K_FORMS)


def _due(entry: dict) -> bool:
    if entry.get("status") == STATUS_PENDING:
        return True
    return entry.get("status") == document_map.STATUS_READ_FAILED and int(entry.get("attempts", 0)) < MAX_ATTEMPTS


def _prune(store: dict[str, dict], today: date) -> None:
    cutoff = (today - timedelta(days=STORE_RETENTION_DAYS)).isoformat()
    for accession in [a for a, e in store.items() if (e.get("filing_date") or "") < cutoff]:
        del store[accession]


def run_step(
    client: EdgarClient,
    new_filing_events: Iterable[FilingEvent],
    cache_dir: Path,
    now: datetime | None = None,
) -> MapStepReport:
    now = now or datetime.now(timezone.utc)
    store = load_store(cache_dir)
    for filing in new_filing_events:
        if _is_six_k(filing) and filing.rcept_no not in store and filing.corp_code and filing.primary_document:
            store[filing.rcept_no] = _new_entry(filing)
    _prune(store, now.date())

    queue = sorted((e for e in store.values() if _due(e)), key=lambda e: (e.get("filing_date", ""), e["accession"]))
    counts = {document_map.STATUS_MAPPED: 0, document_map.STATUS_NO_CONTENT: 0, document_map.STATUS_READ_FAILED: 0}
    attempted = 0
    stopped_by = None
    stamp = now.isoformat()
    for entry in queue[:MAX_FILINGS_PER_RUN]:
        try:
            result = fetch_and_map(client, entry["cik"], entry["accession"], entry["primary_document"])
        except (EdgarRateLimitError, EdgarForbiddenError) as exc:
            stopped_by = type(exc).__name__
            break
        attempted += 1
        counts[result.status] += 1
        entry.update(
            status=result.status,
            problem=result.problem,
            attempts=int(entry.get("attempts", 0)) + 1,
            mapped_at=stamp,
            map=result.to_dict(),
        )

    _save_store(cache_dir, store)
    return MapStepReport(
        attempted=attempted,
        mapped=counts[document_map.STATUS_MAPPED],
        no_content=counts[document_map.STATUS_NO_CONTENT],
        read_failed=counts[document_map.STATUS_READ_FAILED],
        still_pending=sum(1 for e in store.values() if _due(e)),
        stopped_by=stopped_by,
    )

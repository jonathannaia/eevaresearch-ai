"""The read-only store seam, and the synthetic repository behind it.

Two methods, both reads. There is no write method to call, so this
API's read-only character is a property of the protocol rather than a
convention the handlers have to respect.

The only implementation here is synthetic and in-memory. A real
implementation would wrap the existing candidate store; wiring one is
deliberately not part of this package, because a store that can reach
production data is exactly what the branch report lists as still
requiring approval.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from src.api.contracts import FilingListQuery, FilingSortOrder
from src.models.models import CandidateSignal


class FilingReadRepository(Protocol):
    """Reads only. `list_filings` returns at most `limit + 1` records so
    the service can tell "there is another page" from "this page is
    exactly full" without a count query."""

    def list_filings(self, query: FilingListQuery, fetch: int) -> list[CandidateSignal]: ...

    def get_filing(self, filing_id: str) -> CandidateSignal | None: ...


def sort_key(signal: CandidateSignal) -> tuple[str, str]:
    """The total order every page and cursor uses: filing date, then id.

    Including the id makes the order total, so two filings on the same
    date cannot straddle a page boundary ambiguously — which is what
    would let a record be served twice or skipped."""
    return (signal.filing.rcept_dt or "", signal.id or "")


def _matches(signal: CandidateSignal, query: FilingListQuery) -> bool:
    filing = signal.filing
    if query.source_name and (filing.source_name or "").casefold() != query.source_name.casefold():
        return False
    if query.status is not None and signal.status is not query.status:
        return False
    if query.extraction_state is not None and signal.extraction_state is not query.extraction_state:
        return False
    if query.translation_state is not None and signal.translation_state is not query.translation_state:
        return False
    if query.theme_slug and (filing.theme_slug or "") != query.theme_slug:
        return False
    if query.stock_code and (filing.stock_code or "") != query.stock_code:
        return False
    filed = filing.rcept_dt or ""
    if query.filed_from and filed < query.filed_from:
        return False
    if query.filed_to and filed > query.filed_to:
        return False
    return True


def _after_cursor(signal: CandidateSignal, query: FilingListQuery) -> bool:
    """Keyset comparison. Strictly after the cursor position in the
    query's own order, so the cursor's own record is never repeated."""
    if query.cursor is None:
        return True
    position = (query.cursor.filed_at, query.cursor.filing_id)
    key = sort_key(signal)
    if query.order is FilingSortOrder.FILED_AT_DESC:
        return key < position
    return key > position


@dataclass
class InMemoryFilingRepository(FilingReadRepository):
    """SYNTHETIC. Holds whatever records a caller hands it and serves
    them from memory.

    It never reads `data/cache/`, never opens a database, and never
    touches the network — a test constructs it with fixtures. It is the
    only repository this package ships."""

    signals: list[CandidateSignal] = field(default_factory=list)
    # Records every query it was asked, so a test can assert the service
    # bounded the fetch instead of pulling the whole store.
    fetch_calls: list[int] = field(default_factory=list)

    def list_filings(self, query: FilingListQuery, fetch: int) -> list[CandidateSignal]:
        self.fetch_calls.append(fetch)
        candidates = [s for s in self.signals if _matches(s, query) and _after_cursor(s, query)]
        candidates.sort(
            key=sort_key, reverse=query.order is FilingSortOrder.FILED_AT_DESC,
        )
        return candidates[:fetch]

    def get_filing(self, filing_id: str) -> CandidateSignal | None:
        for signal in self.signals:
            if signal.id == filing_id:
                return signal
        return None

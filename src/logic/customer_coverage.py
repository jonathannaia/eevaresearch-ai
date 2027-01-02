"""The customer view of Coverage: which companies Eeva covers, by market,
and whether each one's filings are being read yet.

Pure: callers pass the issuers and the measured coverage rows they have
already read (`instrument_lane_coverage`, see
src/data_access/state_db/coverage_status_repository.py); nothing here
does I/O or imports Streamlit.

WHAT A CUSTOMER SEES, AND NOTHING MORE. Each company carries a market,
ticker, name, filing source and exactly one of two statuses:

- "Live": its own filing source has read it successfully at least once
  and it is still in the scanned universe. A later failed or late tick
  does not demote it; the per-source "last successful scan" line is
  where a reader sees how recent the reads are.
- "Being added": everything else. That includes a company with no
  measured row yet (newly configured), one whose identity is not yet
  resolved (Unmapped, e.g. a foreign private issuer whose filing type is
  not supported yet), and one the scanner does not expect to read
  (NotExpected). The internal state and reason never leave this module.

FAILS CLOSED. No rows at all, or a failed read (None), means coverage
cannot be stated: `build_customer_coverage` returns None and the page
says so, rather than listing every company as "Being added". A market
whose source has no rows is marked unavailable on its own for the same
reason. A last-scan time that does not parse is "unavailable", never
shown as text it cannot vouch for.

PLANNED MARKETS. Taiwan is listed as a market of planned companies
(design/DECISIONS.md, 2027-01-02 "Taiwan on Coverage as a planned
market", which replaces the 2026-12-18 rule that left it out). Its
companies come from src/config/taiwan_issuers.py, not from the measured
rows: no Taiwan source is enabled, so every one of them is "Being added"
by definition, and Taiwan gets no last-scan line because nothing has
been scanned. Only ticker, display name, exchange and status reach the
customer; the sector, the official names and the internal state stay in
the admin view.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from src.config.issuer_registry import source_name_for_seed_issuer
from src.config.taiwan_issuers import PLANNED, TaiwanIssuer
from src.models.issuer import CoverageState, Issuer

LIVE = "Live"
BEING_ADDED = "Being added"

# Registry source name -> (lane key in instrument_lane_coverage,
# customer-facing source label, market). Display order is this order.
_SOURCES: tuple[tuple[str, str, str, str], ...] = (
    ("SEC EDGAR", "edgar", "SEC EDGAR", "US"),
    ("OpenDART / DART", "dart", "OpenDART", "Korea"),
    ("EDINET", "edinet", "EDINET", "Japan"),
)
_BY_REGISTRY_SOURCE = {registry: (lane, label, market) for registry, lane, label, market in _SOURCES}

# The planned Taiwan market: its customer-facing source label. Each
# company's own "Filing source" is its exchange (TWSE or TPEx).
TAIWAN_MARKET = "Taiwan"
TAIWAN_SOURCE_LABEL = "TWSE and TPEx"

# States in which the scanner cannot read the company's filings yet.
_NOT_READ_STATES = frozenset({"Unmapped", "NotExpected"})


@dataclass(frozen=True)
class CustomerCompany:
    ticker: str
    name: str
    source: str
    status: str


@dataclass(frozen=True)
class MarketCoverage:
    market: str
    source: str
    available: bool  # False: this source has no measured rows, so statuses cannot be stated
    companies: tuple[CustomerCompany, ...]

    @property
    def live_count(self) -> int:
        return sum(1 for c in self.companies if c.status == LIVE)

    @property
    def being_added_count(self) -> int:
        return sum(1 for c in self.companies if c.status == BEING_ADDED)


@dataclass(frozen=True)
class SourceScan:
    source: str
    available: bool  # False: the time cannot be stated ("unavailable")
    last_success_at: str | None  # None with available=True: no successful scan yet


@dataclass(frozen=True)
class CustomerCoverage:
    markets: tuple[MarketCoverage, ...]
    sources: tuple[SourceScan, ...]


def shows_last_scan_line(scan: SourceScan) -> bool:
    """Whether a "last successful scan" line is shown for `scan`
    (2027-01-01). Not when nothing has been scanned successfully yet:
    every company on that source is then "Being added", and "Being added
    · Last successful scan: no successful scan yet" says the same thing
    twice. Shown with a time for a Live source, and shown as
    "unavailable" when the time cannot be read (fail closed)."""
    return not (scan.available and scan.last_success_at is None)


def company_status(row) -> str:
    """"Live" or "Being added" for one measured row (None: no row)."""
    if row is None:
        return BEING_ADDED
    if getattr(row, "coverage_state", None) in _NOT_READ_STATES or not getattr(row, "expected", True):
        return BEING_ADDED
    return LIVE if getattr(row, "last_success_at", None) else BEING_ADDED


def _valid_timestamp(value: str | None) -> bool:
    if not value:
        return False
    try:
        datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return False
    return True


def _source_scan(label: str, lane_rows: list) -> SourceScan:
    if not lane_rows:
        return SourceScan(source=label, available=False, last_success_at=None)
    stamps = [row.last_success_at for row in lane_rows if row.last_success_at]
    if not stamps:
        return SourceScan(source=label, available=True, last_success_at=None)
    if not all(_valid_timestamp(stamp) for stamp in stamps):
        return SourceScan(source=label, available=False, last_success_at=None)
    newest = max(stamps, key=datetime.fromisoformat)
    return SourceScan(source=label, available=True, last_success_at=newest)


def _planned_taiwan_market(taiwan: tuple[TaiwanIssuer, ...]) -> MarketCoverage | None:
    companies = tuple(
        sorted(
            (
                CustomerCompany(ticker=t.stock_code, name=t.display_name, source=t.market.value, status=BEING_ADDED)
                for t in taiwan
                # Anything but a planned entry would be a state this
                # view has no wording for: leave it out, never "Live".
                if t.coverage_state == PLANNED
            ),
            key=lambda c: (c.name.casefold(), c.ticker),
        )
    )
    if not companies:
        return None
    return MarketCoverage(market=TAIWAN_MARKET, source=TAIWAN_SOURCE_LABEL, available=True, companies=companies)


def build_customer_coverage(issuers, rows, taiwan: tuple[TaiwanIssuer, ...] = ()) -> CustomerCoverage | None:
    """None when coverage cannot be stated at all (failed read, or no
    measured row anywhere). Otherwise every covered company, grouped by
    market in display order, plus one last-scan line per source.

    Only issuers in the active tracked universe (CoverageState.SEED) on
    one of the three filing sources are listed: a discovery stub or a
    deactivated company is not coverage. `taiwan` adds the planned
    Taiwan market after them, every company "Being added", with no
    source line of its own (see the module docstring)."""
    if not rows:
        return None
    by_key = {(row.issuer_id, row.lane): row for row in rows}
    rows_by_lane: dict[str, list] = {}
    for row in rows:
        rows_by_lane.setdefault(row.lane, []).append(row)

    grouped: dict[str, list[CustomerCompany]] = {}
    for issuer in issuers:
        if issuer.coverage_state != CoverageState.SEED:
            continue
        mapping = _BY_REGISTRY_SOURCE.get(source_name_for_seed_issuer(issuer))
        if mapping is None:
            continue
        lane, label, _market = mapping
        grouped.setdefault(lane, []).append(
            CustomerCompany(
                ticker=issuer.primary_ticker or "",
                name=issuer.legal_name,
                source=label,
                status=company_status(by_key.get((issuer.issuer_id, lane))),
            )
        )

    markets = []
    sources = []
    for _registry, lane, label, market in _SOURCES:
        companies = tuple(sorted(grouped.get(lane, ()), key=lambda c: (c.name.casefold(), c.ticker)))
        lane_rows = rows_by_lane.get(lane, [])
        if companies:
            markets.append(MarketCoverage(market=market, source=label, available=bool(lane_rows), companies=companies))
        sources.append(_source_scan(label, lane_rows))
    planned = _planned_taiwan_market(tuple(taiwan))
    if planned is not None:
        markets.append(planned)
    return CustomerCoverage(markets=tuple(markets), sources=tuple(sources))


@dataclass(frozen=True)
class CompanySourceStatus:
    """One company's customer status on its own filing source: the same
    two statuses and last-scan rule the Coverage page's customer view
    uses, for the Company page's "Source status" panel."""

    source: str
    status: str
    scan: SourceScan


def company_source_status(issuer: Issuer, rows) -> CompanySourceStatus | None:
    """None when the issuer has no filing source this view covers.
    `rows` is every measured row (already read; not None). No row for
    the company means "Being added" with the scan time unavailable, as
    on the Coverage page. Nothing from the row but the two statuses and
    its last-success time leaves this function."""
    mapping = _BY_REGISTRY_SOURCE.get(source_name_for_seed_issuer(issuer))
    if mapping is None:
        return None
    lane, label, _market = mapping
    row = next((r for r in rows if r.issuer_id == issuer.issuer_id and r.lane == lane), None)
    return CompanySourceStatus(
        source=label,
        status=company_status(row),
        scan=_source_scan(label, [row] if row is not None else []),
    )


def customer_issuers(issuers: tuple[Issuer, ...]) -> tuple[Issuer, ...]:
    """The issuers the customer view lists — exposed for tests."""
    return tuple(
        i for i in issuers
        if i.coverage_state == CoverageState.SEED and source_name_for_seed_issuer(i) in _BY_REGISTRY_SOURCE
    )

"""Measured scan coverage, read once, for the redesign's small status
panels — Today's "Coverage health" and a Company page's "Source status".

The Coverage page (src/ui/pages/coverage.py) is the full operator view
over the same `instrument_lane_coverage` rows; these panels show only
the two numbers a reader needs — how many tracked instruments on a lane
are scanning cleanly, and when a given company was last verified — and
reuse its rules (issuer_coverage.effective_state / stale_after_hours)
rather than restating them.

FAILS CLOSED. Measured coverage exists only on the sqlite/postgres
backends; on JSON, or on any read failure, every function here returns
None and the caller shows that the status is unavailable. A reader is
never shown a number that was not measured, and never a raw error.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from src.logic.issuer_coverage import effective_state, stale_after_hours

#: The reader-facing name of each scan lane, in display order.
LANE_LABELS: dict[str, str] = {"edgar": "SEC EDGAR · US", "dart": "DART · Korea", "edinet": "EDINET · Japan"}
_HEALTHY_STATES = frozenset({"Covered", "NoData"})


@dataclass(frozen=True)
class LaneHealth:
    lane: str
    healthy: int
    tracked: int

    @property
    def label(self) -> str:
        return LANE_LABELS.get(self.lane, self.lane)


@dataclass(frozen=True)
class InstrumentStatus:
    lane: str
    state: str
    last_success_at: str | None

    @property
    def label(self) -> str:
        return LANE_LABELS.get(self.lane, self.lane)


def load_rows(settings):
    """Every measured row, or None when coverage cannot be read."""
    try:
        from src.data_access import backend_factory

        repository = backend_factory.get_coverage_status_repository(settings)
        return tuple(repository.get_all_coverage_statuses().values())
    except Exception:  # noqa: BLE001 — observability must never take down a page
        return None


def lane_health(rows, settings, now: datetime | None = None) -> tuple[LaneHealth, ...]:
    """Healthy (Covered or NoData, and not stale) over tracked, per lane,
    in LANE_LABELS order. A lane with no rows is omitted, not shown as 0/0."""
    now = now or datetime.now(timezone.utc)
    stale_hours = stale_after_hours(getattr(settings, "radar_scan_interval_minutes", 60))
    totals: dict[str, list[int]] = {}
    for row in rows:
        counts = totals.setdefault(row.lane, [0, 0])
        counts[1] += 1
        if effective_state(row, now, stale_hours) in _HEALTHY_STATES:
            counts[0] += 1
    ordered = [lane for lane in LANE_LABELS if lane in totals] + sorted(set(totals) - set(LANE_LABELS))
    return tuple(LaneHealth(lane=lane, healthy=totals[lane][0], tracked=totals[lane][1]) for lane in ordered)


def instrument_status(rows, issuer_id: str, settings, now: datetime | None = None) -> tuple[InstrumentStatus, ...]:
    now = now or datetime.now(timezone.utc)
    stale_hours = stale_after_hours(getattr(settings, "radar_scan_interval_minutes", 60))
    return tuple(
        InstrumentStatus(lane=row.lane, state=effective_state(row, now, stale_hours), last_success_at=row.last_success_at)
        for row in rows
        if row.issuer_id == issuer_id
    )


def is_healthy(state: str) -> bool:
    return state in _HEALTHY_STATES


def last_scan_text(scan, now: datetime | None = None) -> str:
    """The customer wording for a customer_coverage.SourceScan, shared by
    the Coverage page and the Company page: a local time with its age,
    "no successful scan yet", or "unavailable"."""
    from src.logic.formatting import fmt_datetime_local

    if not scan.available:
        return "unavailable"
    if scan.last_success_at is None:
        return "no successful scan yet"
    return f"{fmt_datetime_local(scan.last_success_at)} ({relative_age(scan.last_success_at, now)})"


def relative_age(timestamp: str | None, now: datetime | None = None) -> str:
    if not timestamp:
        return "never"
    try:
        moment = datetime.fromisoformat(timestamp)
    except ValueError:
        return "unknown"
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    minutes = int(((now or datetime.now(timezone.utc)) - moment).total_seconds() // 60)
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return f"{minutes}m ago"
    hours = minutes // 60
    return f"{hours}h ago" if hours < 48 else f"{hours // 24}d ago"

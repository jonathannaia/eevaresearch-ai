"""The 24h-without-a-successful-scan alert.

Why this exists and why it reads what it reads: a source that has
nothing to report looks exactly like one that cannot be reached. The
only field that separates them is last_successful_at, and reading
anything else — newest filing date especially — produces false
outages. That is not hypothetical: a DART "stall" was reported from
filing dates on 2026-12-12 while all three providers were scanning
successfully every tick.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import pytest

from src.data_access.state_db.scan_status_repository import ProviderScanStatus
from src.logic import radar_freshness as F

_NOW = datetime(2026, 12, 12, 6, 0, tzinfo=timezone.utc)
_SOURCES = ("SEC EDGAR", "OpenDART / DART", "EDINET")


def _status(provider: str, hours_ago: float | None, failure_code: str | None = None) -> ProviderScanStatus:
    last = None if hours_ago is None else (_NOW - timedelta(hours=hours_ago)).isoformat()
    return ProviderScanStatus(
        provider=provider, cursor_value=None, started_at="", completed_at="",
        last_successful_at=last, items_discovered=0, candidates_created=0,
        skipped_unresolved_count=0, failure_code=failure_code, updated_at="",
    )


def _overdue(statuses):
    return F.sources_overdue_for_success(statuses, _SOURCES, _NOW)


def test_a_source_scanning_normally_raises_nothing():
    statuses = {s: _status(s, 0.5) for s in _SOURCES}
    assert _overdue(statuses) == ()


def test_a_source_silent_for_more_than_a_day_is_reported():
    statuses = {s: _status(s, 0.5) for s in _SOURCES}
    statuses["OpenDART / DART"] = _status("OpenDART / DART", 30)
    overdue = _overdue(statuses)
    assert [o.provider for o in overdue] == ["OpenDART / DART"]
    assert overdue[0].hours_since_success == pytest.approx(30, abs=0.01)
    assert overdue[0].never_succeeded is False


@pytest.mark.parametrize("hours,expected", [(23.9, False), (24.0, True), (24.1, True)])
def test_the_boundary_is_exactly_the_configured_window(hours, expected):
    statuses = {s: _status(s, 0.5) for s in _SOURCES}
    statuses["EDINET"] = _status("EDINET", hours)
    assert bool(_overdue(statuses)) is expected


def test_a_source_that_never_succeeded_is_reported_immediately():
    """There is no window in which "never worked" is acceptable, and
    waiting a day to say so only delays the same conclusion."""
    statuses = {s: _status(s, 0.5) for s in _SOURCES}
    statuses["EDINET"] = _status("EDINET", None)
    overdue = _overdue(statuses)
    assert [o.provider for o in overdue] == ["EDINET"]
    assert overdue[0].never_succeeded is True
    assert overdue[0].hours_since_success is None, "never-succeeded must not be reported as an age"


def test_a_missing_status_row_counts_as_never_succeeded():
    statuses = {s: _status(s, 0.5) for s in _SOURCES}
    statuses["EDINET"] = None
    assert [o.provider for o in _overdue(statuses)] == ["EDINET"]
    assert _overdue({})[0].never_succeeded is True


def test_a_recent_success_is_not_an_alert_even_when_the_latest_attempt_failed():
    """A provider can fail its newest attempt and still have succeeded
    minutes ago. That is the credential/transient alert's job
    (source_auth_failure), not this one — firing here too would mean
    two pages for one event, and would make a single flaky tick look
    like an outage."""
    statuses = {s: _status(s, 0.5) for s in _SOURCES}
    statuses["SEC EDGAR"] = _status("SEC EDGAR", 0.5, failure_code="source_auth_failure")
    assert _overdue(statuses) == ()


def test_only_enabled_sources_are_considered():
    """A provider the worker is not running cannot be overdue; it is
    switched off, which is a different thing from broken."""
    statuses = {"SEC EDGAR": _status("SEC EDGAR", 0.5)}
    assert F.sources_overdue_for_success(statuses, ("SEC EDGAR",), _NOW) == ()


def test_results_come_back_in_the_order_the_worker_runs_them():
    statuses = {s: _status(s, 99) for s in _SOURCES}
    assert [o.provider for o in _overdue(statuses)] == list(_SOURCES)


def test_the_window_is_far_longer_than_the_ui_staleness_badge():
    """The badge says "this reading may be a little old" at 3x the scan
    interval. An alert is a different claim and must not fire at the
    same threshold, or it would page on every slow tick."""
    assert F.STALE_ALERT_AFTER_HOURS == 24
    assert F.stale_threshold_minutes(60) < F.STALE_ALERT_AFTER_HOURS * 60


def test_the_worker_checks_after_every_provider_has_had_its_turn(caplog):
    """A decision nothing calls is worthless, and calling it mid-loop
    would alert on sources that had not been attempted yet this tick."""
    from pathlib import Path

    source = (Path(__file__).parent.parent / "scripts" / "radar_worker.py").read_text(encoding="utf-8")
    assert "_alert_on_overdue_sources(worker_settings, scan_status_repo, providers)" in source
    # After the provider loop, before the downstream theme steps.
    loop = source.index("for provider_key in providers:")
    call = source.index("_alert_on_overdue_sources(worker_settings")
    matching = source.index("_run_theme_matching_step(worker_settings")
    assert loop < call < matching


def test_the_alert_line_is_greppable_and_names_no_filing_dates():
    from pathlib import Path

    import scripts.radar_worker as worker

    assert worker.STALE_SOURCE_EVENT == "source_scan_stale"
    source = (Path(__file__).parent.parent / "scripts" / "radar_worker.py").read_text(encoding="utf-8")
    body = source[source.index("def _alert_on_overdue_sources"):source.index("def _sleep_in_chunks")]
    assert 'event="%s"' in body
    assert "last_successful_at" in body, "the alert must be justified by the field it reads"
    for forbidden in ("filing_events", "rcept_dt", "filed_at"):
        assert forbidden not in body, f"the alert must not reason about {forbidden}"

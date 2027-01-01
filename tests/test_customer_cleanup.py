"""Customer-facing cleanup (design/DECISIONS.md, 2027-01-01).

1. Radar fails closed: a failed read shows one fixed "unavailable"
   sentence (no list, no counts, no filters, no error text, no env
   names) on the Filings page, the Radar Signals page and every
   Radar-fed section of Today; a read that worked and found nothing
   keeps its own empty state.
2. Company page "Source status": a non-admin sees the Coverage page's
   customer wording ("Live"/"Being added", last successful scan) and
   never an internal state; an admin keeps the detail.
3. The unused EDINET scope-line read is gone from the Radar snapshot.
"""
from __future__ import annotations

import dataclasses
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from src.config.issuer_registry import SEED_ISSUERS
from src.config.settings import Settings
from src.data_access.state_db.coverage_status_repository import InstrumentLaneCoverage
from src.logic import customer_coverage
from src.ui.components import radar_status
from src.ui.components.radar_status import SOURCE_READ_FAILED
from src.ui.pages import radar_inbox

_PAGES = Path(__file__).parent / "apptest_pages"

# Text a failing read carries; none of it may reach the page.
_SECRET_ERROR = "connect failed postgres://user:SHOULD_NOT_LEAK@db.internal:5432/eeva EDGE_STATE_DB_URL"
_LEAKS = ("SHOULD_NOT_LEAK", "postgres://", "db.internal", "EDGE_", "RuntimeError", "Traceback", "connect failed")


def _text(at: AppTest) -> str:
    parts = [m.value for m in at.markdown if not m.value.lstrip().startswith(("<style>", "<script>"))]
    parts += [c.value for c in at.caption] + [e.label for e in at.expander]
    parts += [e.value for e in at.error] + [w.value for w in at.warning] + [i.value for i in at.info]
    return "\n".join(str(p) for p in parts)


def _boom(*_args, **_kwargs):
    raise RuntimeError(_SECRET_ERROR)


@pytest.fixture(autouse=True)
def _clear_radar_snapshot_cache():
    radar_inbox._load_dashboard_snapshot.clear()
    yield
    radar_inbox._load_dashboard_snapshot.clear()


# --- 1. Filings page ------------------------------------------------------

def _edinet_only_settings(tmp_path) -> Settings:
    # EDINET alone is ready, with no network or database involved: the
    # JSON backend reads from tmp_path.
    return Settings(
        cache_dir=tmp_path, db_backend="json", dart_api_key=None, translation_api_key="test-translation-key",
        edgar_user_agent=None, edinet_subscription_key="test-key",
    )


def _run_filings(settings) -> AppTest:
    with patch("src.ui.pages.radar_inbox.get_settings", return_value=settings):
        at = AppTest.from_file(str(_PAGES / "radar_inbox_page.py"), default_timeout=15)
        at.run()
    assert not at.exception, at.exception
    return at


def test_a_failed_filings_read_shows_unavailable_without_list_counts_or_error_text(tmp_path):
    settings = _edinet_only_settings(tmp_path)
    with patch("src.ui.pages.radar_inbox.edinet_scan_service.load_filing_events", _boom):
        at = _run_filings(settings)
    text = _text(at)

    assert radar_status.FILINGS_UNAVAILABLE in text
    assert "No filings captured yet" not in text
    assert "items · Page" not in text  # no counts line
    assert "not configured" not in text
    assert "Filing data" not in text  # no freshness line either
    assert len(at.text_input) == 0 and len(at.selectbox) == 0 and len(at.multiselect) == 0
    for leak in _LEAKS:
        assert leak not in text


def test_an_empty_successful_filings_read_keeps_the_empty_state(tmp_path):
    at = _run_filings(_edinet_only_settings(tmp_path))
    text = _text(at)

    assert "No filings captured yet" in text
    assert radar_status.FILINGS_UNAVAILABLE not in text


def test_a_failed_read_is_shown_but_never_cached(tmp_path):
    settings = _edinet_only_settings(tmp_path)
    fingerprint = radar_inbox._dashboard_config_fingerprint(settings)
    with patch("src.ui.pages.radar_inbox.edinet_scan_service.load_filing_events", _boom):
        failed = radar_inbox._read_dashboard_snapshot(settings.cache_dir, fingerprint, settings)
    assert failed.reads_ok is False and failed.items == []

    # The next load reads again and, now that the read works, says so.
    recovered = radar_inbox._read_dashboard_snapshot(settings.cache_dir, fingerprint, settings)
    assert recovered.reads_ok is True


def test_a_readiness_check_that_could_not_run_is_a_failed_read_not_missing_configuration(tmp_path):
    settings = Settings(
        cache_dir=tmp_path, db_backend="json", dart_api_key="k", translation_api_key=None,
        edgar_user_agent=None, edinet_subscription_key=None,
    )
    with patch("src.ui.pages.radar_inbox.radar_service.radar_readiness", _boom):
        at = _run_filings(settings)
    text = _text(at)

    assert radar_status.FILINGS_UNAVAILABLE in text
    assert "not configured" not in text
    assert "status unavailable" not in text
    for leak in _LEAKS:
        assert leak not in text


# --- 1. Radar Signals page ------------------------------------------------

def test_the_radar_signals_page_fails_closed_on_its_default_repository():
    failing = SimpleNamespace(
        theme_repository=SimpleNamespace(get_all_themes=lambda: []),
        signal_repository=SimpleNamespace(get_all_signals=_boom),
    )
    with patch("src.ui.pages.signals.get_repositories", return_value=failing):
        at = AppTest.from_file(str(_PAGES / "signals_page.py"), default_timeout=15)
        at.run()
    assert not at.exception, at.exception
    text = _text(at)

    assert radar_status.RADAR_SIGNALS_UNAVAILABLE in text
    assert "No eligible Radar Signals yet" not in text
    assert len(at.multiselect) == 0
    for leak in _LEAKS:
        assert leak not in text


# --- 1. Today's Radar-fed sections ----------------------------------------

def test_todays_inputs_mark_a_failed_source_read():
    from src.ui.pages.dashboard import SourceRead, _candidate_inputs, _regional_inputs

    reads = {
        "SEC EDGAR": SourceRead(filings=[], candidates=[], not_material_ids=frozenset()),
        "OpenDART / DART": SourceRead(filings=[], candidates=[], not_material_ids=frozenset(), filings_read=False),
        "EDINET": SourceRead(filings=[], candidates=[], not_material_ids=frozenset(), candidates_read=False),
    }
    regional = _regional_inputs(reads)
    candidates = _candidate_inputs(reads)

    assert regional["SEC EDGAR"] == ([], frozenset())  # read, and empty
    assert regional["OpenDART / DART"] is SOURCE_READ_FAILED
    # No candidates means no NOT_MATERIAL exclusions: unfiltered filings are not shown.
    assert regional["EDINET"] is SOURCE_READ_FAILED
    assert candidates["SEC EDGAR"] == [] and candidates["OpenDART / DART"] == []
    assert candidates["EDINET"] is SOURCE_READ_FAILED


def _render_regional_brief(preloaded):
    from src.config.settings import Settings
    from src.ui.components.regional_brief import render_regional_brief

    render_regional_brief(Settings(), preloaded)


def test_regional_brief_shows_a_failed_region_as_unavailable_and_an_empty_one_as_empty():
    preloaded = {
        "SEC EDGAR": ([], frozenset()),
        "OpenDART / DART": SOURCE_READ_FAILED,
        "EDINET": ([], frozenset()),
    }
    at = AppTest.from_function(_render_regional_brief, args=(preloaded,), default_timeout=15)
    at.run()
    assert not at.exception, at.exception
    text = _text(at)

    assert text.count(radar_status.REGION_FILINGS_UNAVAILABLE) == 1
    assert text.count("No recent tracked-issuer disclosures available.") == 2


def test_regional_brief_fails_closed_on_its_own_read():
    from src.ui.components.regional_brief import _load_recent_filings

    with patch("src.ui.components.regional_brief.backend_factory.get_filing_event_repository", _boom):
        assert _load_recent_filings("SEC EDGAR", Settings()) is None


def test_theme_activity_rows_are_none_when_a_filing_source_failed():
    from src.ui.components.recent_theme_activity import load_theme_activity_rows

    ctx = SimpleNamespace(theme_repository=SimpleNamespace(get_all_themes=lambda: []))
    failed = {"SEC EDGAR": ([], frozenset()), "OpenDART / DART": SOURCE_READ_FAILED, "EDINET": ([], frozenset())}
    worked = {"SEC EDGAR": ([], frozenset()), "OpenDART / DART": ([], frozenset()), "EDINET": ([], frozenset())}

    assert load_theme_activity_rows(ctx, Settings(), preloaded_by_source=failed, preloaded_daily_news_stories={}) is None
    assert load_theme_activity_rows(ctx, Settings(), preloaded_by_source=worked, preloaded_daily_news_stories={}) == []


def _render_theme_activity_unavailable():
    from types import SimpleNamespace

    from src.config.settings import Settings
    from src.ui.components.recent_theme_activity import render_recent_theme_activity

    render_recent_theme_activity(SimpleNamespace(), Settings(), rows=None)


def test_theme_activity_renders_unavailable_with_no_count():
    at = AppTest.from_function(_render_theme_activity_unavailable, default_timeout=15)
    at.run()
    assert not at.exception, at.exception
    text = _text(at)

    assert radar_status.THEME_ACTIVITY_UNAVAILABLE in text
    assert "14d ·" not in text


def test_recently_updated_reports_which_filing_sources_failed():
    from src.ui.components.recently_updated import _filing_row_sources

    failed: list = []
    preloaded = {"SEC EDGAR": [], "OpenDART / DART": SOURCE_READ_FAILED, "EDINET": []}
    rows = _filing_row_sources(Settings(), datetime.now(timezone.utc), preloaded, failed)

    assert rows == []
    assert failed == ["OpenDART / DART"]


def _render_recently_updated(preloaded):
    from src.config.settings import Settings
    from src.ui.components.recently_updated import render_recently_updated

    render_recently_updated(
        Settings(), preloaded_by_source=preloaded, preloaded_daily_news_stories={}, preloaded_editorial_stories=(),
    )


def test_recently_updated_says_filings_are_missing_instead_of_nothing_found():
    failed = {"SEC EDGAR": SOURCE_READ_FAILED, "OpenDART / DART": [], "EDINET": []}
    at = AppTest.from_function(_render_recently_updated, args=(failed,), default_timeout=15)
    at.run()
    assert not at.exception, at.exception
    text = _text(at)
    assert radar_status.RECENT_FILINGS_UNAVAILABLE in text
    assert "No recent updates available." not in text

    worked = {"SEC EDGAR": [], "OpenDART / DART": [], "EDINET": []}
    at = AppTest.from_function(_render_recently_updated, args=(worked,), default_timeout=15)
    at.run()
    assert not at.exception, at.exception
    text = _text(at)
    assert "No recent updates available." in text
    assert radar_status.RECENT_FILINGS_UNAVAILABLE not in text


def _render_priority_signals_failing():
    from types import SimpleNamespace

    from src.ui.pages.dashboard import _render_priority_signals

    def _fail():
        raise RuntimeError("connect failed postgres://user:SHOULD_NOT_LEAK@db.internal:5432/eeva")

    _render_priority_signals(SimpleNamespace(signal_repository=SimpleNamespace(get_all_signals=_fail)))


def test_todays_radar_signals_section_fails_closed():
    at = AppTest.from_function(_render_priority_signals_failing, default_timeout=15)
    at.run()
    assert not at.exception, at.exception
    text = _text(at)

    assert radar_status.RADAR_SIGNALS_UNAVAILABLE in text
    for leak in _LEAKS:
        assert leak not in text


def test_the_sidebar_has_no_radar_count_badge_and_its_refresh_line_fails_closed():
    """The rail's only count badges are the Feed and Theses; Filings and
    Radar Signals carry none. Its "Filings refreshed" line is omitted
    when the scan status cannot be read, never a guessed time."""
    from src.ui import shared_reads, ui

    assert "radar_inbox" not in ui._BADGED_NAV_KEYS and "signals" not in ui._BADGED_NAV_KEYS
    with patch("src.ui.ui.get_settings", return_value=Settings(db_backend="postgres")), \
         patch.object(shared_reads, "scan_statuses", _boom):
        assert ui._latest_filings_refresh_label() is None


# --- 2. Company page Source status -----------------------------------------

_NOW = datetime.now(timezone.utc)
_RECENT = (_NOW - timedelta(minutes=20)).isoformat()
_TSM = next(i for i in SEED_ISSUERS if i.issuer_id == "edgar:TSM")
_NVIDIA = next(i for i in SEED_ISSUERS if i.issuer_id == "edgar:NVDA")
_INTERNAL = ("Unmapped", "NotExpected", "Covered", "NoData", "Failing", "Stale", "never", "identity_unresolved",
             "consent", "blocked", "reason")


def _row(issuer_id, state, *, success, reason=""):
    return InstrumentLaneCoverage(
        issuer_id=issuer_id, lane="edgar", expected=True, coverage_state=state,
        last_attempt_at=_RECENT, last_success_at=success, last_no_data_at=None,
        last_item_at=None, last_material_item_at=None, consecutive_empty_runs=0,
        consecutive_failures=0, failure_class=None, blocking_reason=reason, updated_at=_RECENT,
    )


_ROWS = (
    _row(_TSM.issuer_id, "Unmapped", success=None, reason="identity_unresolved"),
    _row(_NVIDIA.issuer_id, "Covered", success=_RECENT),
)


def _source_status_panel(issuer_id: str, *, admin: bool, tmp_path) -> str:
    with patch("src.ui.pages.company.get_settings", return_value=Settings(cache_dir=tmp_path)), \
         patch("src.ui.components.coverage_health.load_rows", return_value=_ROWS), \
         patch("src.ui.pages.company.is_admin", return_value=admin):
        at = AppTest.from_file(str(_PAGES / "company_page.py"), default_timeout=15)
        at.query_params["issuer"] = issuer_id
        at.run()
    assert not at.exception, at.exception
    panels = [m.value for m in at.markdown if "Source status" in m.value]
    assert len(panels) == 1
    return panels[0]


@pytest.mark.parametrize("issuer, status", [(_TSM, "Being added"), (_NVIDIA, "Live")])
def test_a_non_admin_sees_only_the_customer_status_on_the_company_page(tmp_path, issuer, status):
    panel = _source_status_panel(issuer.issuer_id, admin=False, tmp_path=tmp_path)

    assert status in panel
    # "Being added" is the whole answer: no last-scan line (2027-01-01).
    assert ("Last successful scan:" in panel) is (status == "Live")
    for internal in _INTERNAL:
        assert internal not in panel, internal


def test_a_non_admin_sees_the_scan_time_or_unavailable(tmp_path):
    nvidia = _source_status_panel(_NVIDIA.issuer_id, admin=False, tmp_path=tmp_path)
    assert "m ago)" in nvidia  # a real time, with its age

    # A company with no measured row: "Being added", and no last-scan
    # line (2027-01-01; it read "Last successful scan: unavailable").
    no_row = next(i for i in SEED_ISSUERS if i.issuer_id.startswith("edgar:") and i.issuer_id not in {_TSM.issuer_id, _NVIDIA.issuer_id})
    panel = _source_status_panel(no_row.issuer_id, admin=False, tmp_path=tmp_path)
    assert "Being added" in panel
    assert "Last successful scan" not in panel


def test_an_admin_still_sees_the_internal_state_on_the_company_page(tmp_path):
    panel = _source_status_panel(_TSM.issuer_id, admin=True, tmp_path=tmp_path)

    assert "Unmapped · never" in panel
    assert "Being added" not in panel


def test_the_company_panel_uses_the_coverage_pages_own_helpers():
    status = customer_coverage.company_source_status(_TSM, _ROWS)
    assert status.status == customer_coverage.company_status(_ROWS[0]) == customer_coverage.BEING_ADDED
    assert status.source == "SEC EDGAR"


# --- 3. EDINET scope line ---------------------------------------------------

def test_the_edinet_scope_line_read_is_gone(tmp_path):
    assert not hasattr(radar_inbox, "_edinet_scope_line")
    assert "edinet_scope_line" not in {f.name for f in dataclasses.fields(radar_inbox._DashboardSnapshot)}

    # The scope line read EDINET's filing events and candidates a second
    # time on every snapshot build; now each is read once, for the list.
    settings = _edinet_only_settings(tmp_path)
    fingerprint = radar_inbox._dashboard_config_fingerprint(settings)
    filing_reads, candidate_reads = [], []
    real_filings = radar_inbox.edinet_scan_service.load_filing_events
    real_candidates = radar_inbox.candidate_store.load_candidates

    def _count_candidates(cache_dir, *args, **kwargs):
        if args and args[0] == radar_inbox.edinet_pipeline.CANDIDATE_STORE_FILENAME:
            candidate_reads.append(1)
        return real_candidates(cache_dir, *args, **kwargs)

    with patch("src.ui.pages.radar_inbox.edinet_scan_service.load_filing_events",
               lambda cache_dir: filing_reads.append(1) or real_filings(cache_dir)), \
         patch("src.ui.pages.radar_inbox.candidate_store.load_candidates", _count_candidates):
        snapshot = radar_inbox._read_dashboard_snapshot(settings.cache_dir, fingerprint, settings)

    assert snapshot.reads_ok is True
    assert len(filing_reads) == 1
    assert len(candidate_reads) == 1

"""Coverage page: the customer view (every non-admin) and the admin view.

Covers design/DECISIONS.md, 2026-12-18 "Coverage page: customer view and
admin view":
- a non-admin sees only markets, companies, Live/Being added and one
  last-scan line per source: never a coverage state, blocking reason,
  consent note, error text or setting name, and no admin read runs;
- a company that cannot be read yet (identity unresolved, never read,
  no row) is "Being added";
- a failed or empty coverage read says "Coverage is temporarily
  unavailable" instead of listing nothing;
- an admin sees everything the page showed before, plus the customer
  view.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from streamlit.testing.v1 import AppTest

from src.config.issuer_registry import DISCOVERY_STUBS, SEED_ISSUERS, source_name_for_seed_issuer
from src.config.taiwan_issuers import PLANNED_TAIWAN_ISSUERS
from src.data_access.state_db.coverage_status_repository import InstrumentLaneCoverage
from src.logic import customer_coverage
from src.logic.customer_coverage import BEING_ADDED, LIVE, build_customer_coverage, company_status

_PAGES = Path(__file__).parent / "apptest_pages"
_CUSTOMER_HARNESS = _PAGES / "coverage_page.py"
_ADMIN_HARNESS = _PAGES / "coverage_admin_page.py"

_LANE = {"SEC EDGAR": "edgar", "OpenDART / DART": "dart", "EDINET": "edinet"}
_NOW = datetime.now(timezone.utc)
_RECENT = (_NOW - timedelta(minutes=20)).isoformat()
_OLD = (_NOW - timedelta(days=3)).isoformat()


def _row(issuer_id, lane, state, *, success=_RECENT, reason="", expected=True, failures=0, failure_class=None):
    return InstrumentLaneCoverage(
        issuer_id=issuer_id, lane=lane, expected=expected, coverage_state=state,
        last_attempt_at=_RECENT, last_success_at=success, last_no_data_at=None,
        last_item_at=None, last_material_item_at=None, consecutive_empty_runs=0,
        consecutive_failures=failures, failure_class=failure_class, blocking_reason=reason,
        updated_at=_RECENT,
    )


def _first(source: str):
    return next(i for i in SEED_ISSUERS if source_name_for_seed_issuer(i) == source)


# The blocked and failing instruments these fixtures use.
_UNMAPPED = next(i for i in SEED_ISSUERS if i.issuer_id == "edgar:TSM")
_FAILING_DART = _first("OpenDART / DART")
_MISSING_EDINET = _first("EDINET")


def _production_like_rows():
    """Every seed issuer measured and healthy, except: TSM Unmapped
    (identity_unresolved, never read); one DART issuer Failing on a
    provider error after an earlier success; one EDINET issuer with no
    row at all."""
    rows = []
    for issuer in SEED_ISSUERS:
        lane = _LANE[source_name_for_seed_issuer(issuer)]
        if issuer is _UNMAPPED:
            rows.append(_row(issuer.issuer_id, lane, "Unmapped", success=None, reason="identity_unresolved"))
        elif issuer is _FAILING_DART:
            rows.append(_row(issuer.issuer_id, lane, "Failing", success=_OLD, reason="provider_error",
                             failures=4, failure_class="transport"))
        elif issuer is _MISSING_EDINET:
            continue
        else:
            rows.append(_row(issuer.issuer_id, lane, "Covered"))
    return tuple(rows)


# --- pure logic --------------------------------------------------------------

@pytest.mark.parametrize(
    ("row", "expected"),
    [
        (_row("x", "edgar", "Covered"), LIVE),
        (_row("x", "edgar", "NoData"), LIVE),
        (_row("x", "edgar", "Covered", success=_OLD), LIVE),  # stale is still read; the source line shows when
        (_row("x", "edgar", "Failing", success=_OLD, reason="provider_error"), LIVE),
        (_row("x", "edgar", "Failing", success=None, reason="untrusted_outcome"), BEING_ADDED),
        (_row("x", "edgar", "Unmapped", success=None, reason="identity_unresolved"), BEING_ADDED),
        (_row("x", "edgar", "Unmapped", success=_OLD, reason="identity_unresolved"), BEING_ADDED),
        (_row("x", "edgar", "NotExpected", expected=False), BEING_ADDED),
        (None, BEING_ADDED),
    ],
)
def test_company_status(row, expected):
    assert company_status(row) == expected


@pytest.mark.parametrize("rows", [None, ()])
def test_no_rows_means_coverage_cannot_be_stated(rows):
    assert build_customer_coverage(SEED_ISSUERS, rows) is None


def test_every_seed_issuer_is_listed_once_by_market_and_no_discovery_stub_is():
    coverage = build_customer_coverage(SEED_ISSUERS, _production_like_rows())
    assert [m.market for m in coverage.markets] == ["US", "Korea", "Japan"]
    assert [m.source for m in coverage.markets] == ["SEC EDGAR", "OpenDART", "EDINET"]
    listed = [(c.ticker, c.name) for m in coverage.markets for c in m.companies]
    assert len(listed) == len(SEED_ISSUERS) == len(customer_coverage.customer_issuers(SEED_ISSUERS))
    assert len(set(listed)) == len(listed)
    # Compared by issuer, not name: five stubs (PWR, NVT, ANET, CSCO,
    # HPE) share a name with the tracked company they later became.
    listed_ids = {i.issuer_id for i in customer_coverage.customer_issuers(SEED_ISSUERS + DISCOVERY_STUBS)}
    assert listed_ids == {i.issuer_id for i in SEED_ISSUERS}
    assert not listed_ids & {s.issuer_id for s in DISCOVERY_STUBS}


def test_taiwan_is_a_market_only_through_the_planned_list():
    # The Taiwan discovery stubs never make it a market; the planned list
    # does (2027-01-02, "Taiwan on Coverage as a planned market"). The
    # planned market itself is tested in tests/test_taiwan_issuers.py.
    coverage = build_customer_coverage(SEED_ISSUERS + DISCOVERY_STUBS, _production_like_rows())
    assert "Taiwan" not in {m.market for m in coverage.markets}
    planned = build_customer_coverage(SEED_ISSUERS, _production_like_rows(), taiwan=PLANNED_TAIWAN_ISSUERS)
    assert [m.market for m in planned.markets] == ["US", "Korea", "Japan", "Taiwan"]


def test_blocked_never_read_and_missing_companies_are_being_added():
    coverage = build_customer_coverage(SEED_ISSUERS, _production_like_rows())
    status = {(c.ticker, c.name): c.status for m in coverage.markets for c in m.companies}
    assert status[(_UNMAPPED.primary_ticker, _UNMAPPED.legal_name)] == BEING_ADDED
    assert status[(_MISSING_EDINET.primary_ticker, _MISSING_EDINET.legal_name)] == BEING_ADDED
    assert status[(_FAILING_DART.primary_ticker, _FAILING_DART.legal_name)] == LIVE
    assert sum(1 for s in status.values() if s == BEING_ADDED) == 2


def test_a_market_whose_source_has_no_rows_is_unavailable_not_being_added():
    rows = tuple(r for r in _production_like_rows() if r.lane != "dart")
    coverage = build_customer_coverage(SEED_ISSUERS, rows)
    korea = next(m for m in coverage.markets if m.market == "Korea")
    assert korea.available is False
    dart = next(s for s in coverage.sources if s.source == "OpenDART")
    assert dart.available is False and dart.last_success_at is None


def test_source_line_is_the_newest_success_and_fails_closed_on_a_bad_time():
    rows = _production_like_rows()
    coverage = build_customer_coverage(SEED_ISSUERS, rows)
    assert {s.source: s.last_success_at for s in coverage.sources} == {
        "SEC EDGAR": _RECENT, "OpenDART": _RECENT, "EDINET": _RECENT,
    }

    bad = rows + (_row("edgar:ZZZZ", "edgar", "Covered", success="not-a-time"),)
    edgar = next(s for s in build_customer_coverage(SEED_ISSUERS, bad).sources if s.source == "SEC EDGAR")
    assert edgar.available is False and edgar.last_success_at is None

    never = tuple(_row(r.issuer_id, r.lane, "Unmapped", success=None) if r.lane == "edinet" else r for r in rows)
    edinet = next(s for s in build_customer_coverage(SEED_ISSUERS, never).sources if s.source == "EDINET")
    assert edinet.available is True and edinet.last_success_at is None


# --- the page -----------------------------------------------------------------

_ENV_NAME = re.compile(r"\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b")

# Internal vocabulary that must never reach a customer: coverage states,
# blocking reasons (raw and labelled), failure detail, admin-only section
# names, consent and permission notes.
_INTERNAL = (
    "Unmapped", "NotExpected", "Failing", "Stale", "NoData",
    "identity_unresolved", "provider_error", "untrusted_outcome", "lane_untrusted", "unresolvable_scan_name",
    "Identity not resolved", "Outcome not trustworthy", "Source unavailable", "not trustworthy",
    "transport", "Reason", "blocking", "Scan eligibility", "Lifecycle", "Seed coverage",
    "Discovery", "Registry view", "Coverage notes", "category conflicts", "jurisdiction",
    "consent", "permission", "Measured from completed scans",
)


def _text(at) -> str:
    # The shared chrome's <style>/<script> blocks are page furniture, not text a reader sees.
    parts = [m.value for m in at.markdown if not m.value.lstrip().startswith(("<style>", "<script>"))]
    parts += [c.value for c in at.caption]
    parts += [e.value for e in at.error] + [w.value for w in at.warning] + [i.value for i in at.info]
    parts += [e.label for e in at.expander] + [f"{m.label} {m.value}" for m in at.metric]
    parts += [df.value.to_string() for df in at.dataframe]
    return "\n".join(str(p) for p in parts)


def _run(harness, rows, *, admin_measured=None):
    at = AppTest.from_file(str(harness), default_timeout=15)
    measured = MagicMock(return_value=admin_measured) if admin_measured is not None else MagicMock(
        side_effect=AssertionError("admin read must not run")
    )
    with patch("src.ui.pages.coverage._customer_rows", return_value=rows), \
         patch("src.ui.pages.coverage._measured_coverage_rows", measured):
        at.run()
    return at, measured


def _customer_table(at):
    tables = [df.value for df in at.dataframe]
    return [row for table in tables for row in table.to_dict("records")]


def test_a_non_admin_sees_companies_and_statuses_and_no_internal_detail():
    at, measured = _run(_CUSTOMER_HARNESS, _production_like_rows())
    assert not at.exception
    measured.assert_not_called()  # the admin read, with its blocking reasons, never runs

    rows = _customer_table(at)
    assert len(rows) == len(SEED_ISSUERS) + len(PLANNED_TAIWAN_ISSUERS)
    assert {tuple(r) for r in rows} == {("Ticker", "Company", "Filing source", "Status")}
    tsm = next(r for r in rows if r["Ticker"] == _UNMAPPED.primary_ticker)
    assert tsm["Status"] == BEING_ADDED
    assert {r["Status"] for r in rows} == {LIVE, BEING_ADDED}

    text = _text(at)
    for heading in ("US", "Korea", "Japan", "Taiwan"):
        assert heading in text
    for internal in _INTERNAL:
        assert internal not in text, internal
    assert not _ENV_NAME.findall(text)
    assert not at.metric and not at.expander
    # The only button is the app-wide command palette in the shared chrome.
    assert [b.key for b in at.button] == ["cmdk-trigger"]
    assert not at.multiselect and not at.text_input


def test_a_non_admin_sees_one_last_successful_scan_line_per_source():
    at, _ = _run(_CUSTOMER_HARNESS, _production_like_rows())
    lines = [m.value for m in at.markdown if "last successful scan" in m.value]
    assert [line.split("**")[1] for line in lines] == ["SEC EDGAR", "OpenDART", "EDINET"]
    assert all("unavailable" not in line and "ago)" in line for line in lines)


def test_a_source_whose_time_cannot_be_read_says_unavailable():
    rows = _production_like_rows() + (_row("edgar:ZZZZ", "edgar", "Covered", success="garbled"),)
    at, _ = _run(_CUSTOMER_HARNESS, rows)
    edgar = next(m.value for m in at.markdown if m.value.startswith("**SEC EDGAR**"))
    assert edgar == "**SEC EDGAR** — last successful scan: unavailable"


@pytest.mark.parametrize("rows", [None, ()])
def test_a_failed_or_empty_read_shows_unavailable_not_an_empty_list(rows):
    at, _ = _run(_CUSTOMER_HARNESS, rows)
    assert not at.exception
    text = _text(at)
    assert "Coverage is temporarily unavailable." in text
    assert not at.dataframe  # no list at all, so nothing that reads as "we cover nothing"
    assert " live · " not in text and "last successful scan" not in text


def test_a_read_that_raises_shows_unavailable_and_never_the_error(monkeypatch):
    def boom(_settings):
        raise RuntimeError("could not connect to postgresql://user:secret@db/eeva EEVA_ADMIN_EMAILS")

    monkeypatch.setattr("src.ui.components.coverage_health.load_rows", boom)
    monkeypatch.setattr("src.ui.data_version.supported", lambda _settings: False)
    at = AppTest.from_file(str(_CUSTOMER_HARNESS), default_timeout=15)
    at.run()
    assert not at.exception
    text = _text(at)
    assert "Coverage is temporarily unavailable." in text
    assert "secret" not in text and "postgresql" not in text and "EEVA_ADMIN_EMAILS" not in text


def test_a_market_without_measured_rows_says_unavailable_for_that_market():
    rows = tuple(r for r in _production_like_rows() if r.lane != "edinet")
    at, _ = _run(_CUSTOMER_HARNESS, rows)
    text = _text(at)
    assert "Coverage for Japan is temporarily unavailable." in text
    assert "**EDINET** — last successful scan: unavailable" in text
    assert not any(r["Filing source"] == "EDINET" for r in _customer_table(at))


def test_an_admin_sees_the_diagnostics_unchanged_plus_the_customer_view():
    from src.config.settings import get_settings

    rows = _production_like_rows()
    at, measured = _run(_ADMIN_HARNESS, rows, admin_measured=(rows, get_settings()))
    assert not at.exception
    measured.assert_called_once()
    text = _text(at)
    # Everything the page showed before the split …
    for diagnostic in ("Registry view — static local configuration", "Seed coverage", "Discovery queue",
                       "Coverage notes", "Coverage & Freshness", "instrument coverage gaps"):
        assert diagnostic in text, diagnostic
    assert {m.label for m in at.metric} == {"Active seed issuers", "Discovery proposals", "Scan-eligible",
                                            "Unverified / excluded"}
    # … including the blocked reason a customer never sees …
    gaps = next(df.value for df in at.dataframe if "Reason" in df.value.columns)
    assert "Identity not resolved" in set(gaps["Reason"])
    # … then the customer view, as a customer sees it.
    assert "Customer view" in text
    customer_rows = [r for r in _customer_table(at) if set(r) == {"Ticker", "Company", "Filing source", "Status"}]
    assert len(customer_rows) == len(SEED_ISSUERS) + len(PLANNED_TAIWAN_ISSUERS)
    assert "Coverage is temporarily unavailable." not in text


def test_the_admin_check_is_the_real_one_and_fails_closed_for_a_signed_out_viewer():
    """The customer harness does not patch is_admin(): AppTest has no
    signed-in user, so the real check must say no."""
    from src.ui import ui

    assert ui.is_admin() is False


def test_a_source_with_no_successful_scan_yet_shows_no_last_scan_line():
    """2027-01-01: its companies are all "Being added", which is the whole
    answer; "last successful scan: no successful scan yet" said it twice.
    The other sources keep their line."""
    rows = tuple(
        _row(r.issuer_id, r.lane, "Unmapped", success=None) if r.lane == "edinet" else r
        for r in _production_like_rows()
    )
    at, _ = _run(_CUSTOMER_HARNESS, rows)
    assert not at.exception
    lines = [m.value for m in at.markdown if "last successful scan" in m.value]
    assert [line.split("**")[1] for line in lines] == ["SEC EDGAR", "OpenDART"]
    assert "no successful scan yet" not in _text(at)
    assert {r["Status"] for r in _customer_table(at) if r["Filing source"] == "EDINET"} == {BEING_ADDED}

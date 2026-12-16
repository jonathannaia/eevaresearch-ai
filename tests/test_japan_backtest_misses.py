"""Misses from the live Japan backtest (2026-12-16), fixed before any
source is enabled. Titles are real items from the saved pages and feeds
in tests/fixtures/japan_news_pages/ unless marked otherwise."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from scripts import backtest_japan_news_pages as backtest
from src.data_access.daily_news.materiality_classification import classify_issuer_story
from src.data_access.daily_news.source_registry import (
    JAPAN_IR_SOURCE_REGISTRY,
    JAPAN_NEWS_PAGE_SOURCE_REGISTRY,
    RUNTIME_SOURCE_REGISTRY,
)
from src.models.daily_news_models import NewsMaterialityTier, SourceClass

FIXTURES = Path(__file__).parent / "fixtures" / "japan_news_pages"
_HIGH, _EARLY, _BG = NewsMaterialityTier.HIGH_SIGNAL, NewsMaterialityTier.WATCHLIST, NewsMaterialityTier.BACKGROUND
_AS_OF = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)


def _tier(headline: str, excerpt: str | None = None):
    return classify_issuer_story(headline, excerpt, SourceClass.OFFICIAL_COMPANY, source_is_issuer_bound=True)


def _items(source_id: str):
    entry = next(e for e in JAPAN_NEWS_PAGE_SOURCE_REGISTRY + JAPAN_IR_SOURCE_REGISTRY if e.source_id == source_id)
    return {i.title: i for i in backtest.run_source(entry, days=3650, now=_AS_OF, fixtures=FIXTURES).items}


# --- 1. Renesas answers 403 from Render: skipped, like TDK. ---


def test_renesas_is_not_a_source():
    ids = {e.source_id for e in RUNTIME_SOURCE_REGISTRY}
    assert not any("renesas" in source_id for source_id in ids)
    assert not (FIXTURES / "renesas-investor-news-page.html.gz").exists()


# --- 2. "Financial announcement" is results; its date notice is not. ---


@pytest.mark.parametrize("title", [
    "FY2027 Q2 Financial Announcement",  # TEL
    "Financial announcement for the second quarter ended September 30, 2026",  # SCREEN
])
def test_financial_announcement_is_results(title):
    assert _tier(title) == (_HIGH, ("formal_earnings_materials:financial announcement",))


@pytest.mark.parametrize("title", [  # date notices in the same words (constructed)
    "Date of FY2027 Q3 Financial Announcement",
    "Schedule for the Financial Announcement for the third quarter",
    "FY2027 Q3 Financial Announcement is scheduled for January 30",
    "Financial announcement for the third quarter will be made on January 29",
    "Financial Announcement Date for FY2027 Q3",
])
def test_financial_announcement_date_notice_is_background(title):
    assert _tier(title) == (_BG, ("timely_disclosure_routine:results_date_notice",))


# --- 3. Capital investment, like a facility investment. ---


@pytest.mark.parametrize("title", [
    "Notice Regarding Capital Investment for High-Performance IC Package Substrates(Acquisition of Fixed Assets)",  # Ibiden
    "Notification Regarding Acquisition of Fixed Assets",  # Disco
    "Briefing Materials for capital expenditure for the production of HVDC cable",  # Furukawa
])
def test_capital_investment_is_high(title):
    assert _tier(title) == (_HIGH, ("timely_disclosure:capital_investment",))


# --- 4. A new listing. ---


@pytest.mark.parametrize("title", [
    "Notice Regarding the Confidential Submission of a Draft Registration Statement on Form F-1 for the "
    "Public Listing in the U.S.",  # Kioxia
    "Notice Regarding Preparations for Listing American Depositary Shares Representing the Company's Common "
    "Shares on a U.S. Stock Exchange",  # Kioxia
])
def test_new_listing_is_high(title):
    assert _tier(title) == (_HIGH, ("timely_disclosure:listing",))


@pytest.mark.parametrize("title", [
    "Notice Regarding Compliance with Continued Listing Criteria",  # Kioxia
    "Notice Regarding the Imposition of a Listing Agreement Violation Penalty by the Tokyo Stock Exchange",  # Nidec
    "Receives Nasdaq Notice Regarding Continued Listing on the Nasdaq Global Market",  # constructed
])
def test_listing_compliance_is_not_a_new_listing(title):
    assert "timely_disclosure:listing" not in _tier(title)[1]


# --- 5. Disco's forecasts and sales figures. ---


@pytest.mark.parametrize("title, reason", [
    ("Business Forecast Notification", "forecast_notice"),
    ("Notice Concerning Financial Forecasts", "forecast_notice"),  # FANUC
    ("Preliminary Report on Non-Consolidated Sales Figures and Shipment Figures (Second Quarter of Fiscal Year 2026)",
     "preliminary_sales_figures"),
    ("Preliminary Report on Non-Consolidated Sales Figures(Third Quarter of Fiscal Year 2021)",
     "preliminary_sales_figures"),
])
def test_forecast_and_sales_figures_are_early(title, reason):
    assert _tier(title) == (_EARLY, (f"timely_disclosure:{reason}",))


@pytest.mark.parametrize("title, reason", [
    ("Notice of Revision of Business Forecast", "timely_disclosure:forecast_revision"),
    ("Notification of Revision to the Dividend Forecasts and Business Forecasts", "timely_disclosure:forecast_revision"),
    ("Preliminary Report on Consolidated Sales Figures and Non-Consolidated Earnings Results (Third Quarter of "
     "Fiscal Year 2017)", "formal_earnings_materials:earnings results"),
])
def test_forecast_revision_and_old_results_stay_high(title, reason):
    assert _tier(title) == (_HIGH, (reason,))


# --- 6. Audit/controls findings and recorded losses. ---


@pytest.mark.parametrize("title, reason", [
    ("Notice Regarding Material Weaknesses in Internal Control over Financial Reporting and Disclaimer of Opinion "
     "in the Internal Control Audit Report", "audit_or_internal_control"),
    ("Notice regarding the record of impairment losses on non-financial assets, provisions for loss of contract, "
     "liabilities related to the settlement of claims from suppliers and special investigation and related expenses",
     "impairment_loss"),
    ("Notice Regarding Recognition of Impairment Losses and the Differences Between Financial Forecasts and Actual "
     "Results", "impairment_loss"),  # THK
    ("Notice Regarding Recording of Extraordinary Losses and Gains in Non-Consolidated Financial Results",
     "extraordinary_loss"),  # Nidec
])
def test_audit_findings_and_losses_are_high(title, reason):
    assert _tier(title) == (_HIGH, (f"timely_disclosure:{reason}",))


def test_nidec_disclaimer_is_high_for_the_disclaimer_not_for_financial_results():
    title = (
        "Notice Concerning Disclaimer of Opinion in Independent Auditor's Report for the Securities Report, "
        "Disclaimer of Review Conclusion for the Third Quarter Financial Results, and Disclaimer of Opinion in "
        "Internal Control Audit Report for the Fiscal Year Ended March 31, 2026"
    )
    assert _items("nidec-ir-news-page")[title].reasons == ("timely_disclosure:audit_or_internal_control",)


@pytest.mark.parametrize("title, expected", [
    ("Mitsubishi Electric Expects Extraordinary Gains from Partial Return of Retirement Benefit Trust Assets",
     (_EARLY, ("timely_disclosure:extraordinary_gain_or_loss",))),
    ("Notice Regarding Cancellation of Record Date for Convening an Extraordinary General Meeting of Shareholders",
     (_BG, ("off_taxonomy_no_anchor",))),
])
def test_gains_and_extraordinary_meetings_are_unchanged(title, expected):
    assert _tier(title) == expected


# --- The saved pages end to end. ---


@pytest.mark.parametrize("source_id, title, tier", [
    ("tokyo-electron-ir-news-page", "FY2027 Q2 Financial Announcement", "High"),
    ("screen-ir-news-page", "Financial announcement for the second quarter ended September 30, 2026", "High"),
    ("ibiden-ir-rss", "Notice Regarding Capital Investment for High-Performance IC Package Substrates"
     "(Acquisition of Fixed Assets)", "High"),
    ("kioxia-ir-news-page", "Notice Regarding the Confidential Submission of a Draft Registration Statement on "
     "Form F-1 for the Public Listing in the U.S.", "High"),
    ("disco-ir-news-page", "Business Forecast Notification", "Early"),
    ("disco-ir-news-page", "Preliminary Report on Non-Consolidated Sales Figures and Shipment Figures (Second "
     "Quarter of Fiscal Year 2026)", "Early"),
    ("nidec-ir-news-page", "Notice Regarding Material Weaknesses in Internal Control over Financial Reporting and "
     "Disclaimer of Opinion in the Internal Control Audit Report", "High"),
])
def test_saved_pages_tier_the_misses(source_id, title, tier):
    assert _items(source_id)[title].tier == tier

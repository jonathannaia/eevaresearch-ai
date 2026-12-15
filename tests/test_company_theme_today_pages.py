"""UI redesign items 3-5: the Company page, the Theme page and Today's
mockup content (design/ui-redesign/).

Fixture stories are written into a tmp cache dir and each page's
get_settings() is patched to it, the same technique
tests/test_daily_news_page.py uses for the Feed.
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from src.config.settings import Settings
from src.models.daily_news_models import NewsMaterialityTier
from src.ui.components import feed_rows
from tests.test_feed_compact_view import _filing, _news, _release, _seed

_PAGES = Path(__file__).parent / "apptest_pages"
_NVIDIA = feed_rows.issuer_for_name("NVIDIA")
_SAMSUNG = feed_rows.issuer_for_name("Samsung Electronics")


def _run(harness: str, module: str, tmp_path, **query) -> AppTest:
    with patch(f"src.ui.pages.{module}.get_settings", return_value=Settings(cache_dir=tmp_path)):
        at = AppTest.from_file(str(_PAGES / harness), default_timeout=15)
        for key, value in query.items():
            at.query_params[key] = value
        at.run()
    assert not at.exception, at.exception
    return at


def _html(at: AppTest) -> str:
    return " ".join(m.value for m in at.main.get("markdown") if not m.value.startswith("<style"))


# --- Company ------------------------------------------------------------------

def test_company_page_shows_the_registry_header_and_its_own_timeline(tmp_path):
    _seed(tmp_path, editorial=[_filing(), _news(matched_companies=("Samsung Electronics",))], issuer=[_release()])
    html = _html(_run("company_page.py", "company", tmp_path, issuer=_NVIDIA.issuer_id))

    assert "er-co-name" in html and _NVIDIA.legal_name in html
    assert "reinstated Jen-Hsun Huang" in html
    assert "On November 22, 2026" in html  # the filing's own words, quoted
    assert "Open original filing" in html
    # another company's items stay off this page
    assert "Samsung names new heads" not in html
    assert "SK hynix U.S.-traded" not in html


def test_company_page_lists_recent_filings_from_its_timeline(tmp_path):
    _seed(tmp_path, editorial=[_filing()])
    html = _html(_run("company_page.py", "company", tmp_path, issuer=_NVIDIA.issuer_id))

    assert "Recent filings" in html
    assert "https://www.sec.gov/Archives/edgar/data/1045810/x.htm" in html
    assert "All filings on EDGAR" in html


def test_company_page_shows_the_native_name_under_the_english_one(tmp_path):
    _seed(tmp_path, issuer=[_release()])
    html = _html(_run("company_page.py", "company", tmp_path, issuer=_SAMSUNG.issuer_id))

    assert html.index(_SAMSUNG.legal_name) < html.index(_SAMSUNG.native_name)


def test_company_page_states_unavailable_scan_status_rather_than_guessing(tmp_path):
    _seed(tmp_path, editorial=[_filing()])
    html = _html(_run("company_page.py", "company", tmp_path, issuer=_NVIDIA.issuer_id))

    assert "Source status" in html
    assert "not available here" in html


def test_an_unknown_issuer_gets_a_plain_not_found_state(tmp_path):
    at = _run("company_page.py", "company", tmp_path, issuer="edgar:NOT-A-REAL-ONE")
    html = _html(at)

    assert "Company not found" in html
    assert "Timeline" not in html


def test_company_page_has_no_watchlist_or_alert_control_that_does_nothing(tmp_path):
    _seed(tmp_path, editorial=[_filing()])
    at = _run("company_page.py", "company", tmp_path, issuer=_NVIDIA.issuer_id)
    labels = " ".join(b.label for b in at.button) + _html(at)

    assert "On watchlist" not in labels
    assert "Email alerts" not in labels


# --- Theme --------------------------------------------------------------------

def test_theme_page_lists_only_items_carrying_its_tag(tmp_path):
    _seed(tmp_path, editorial=[_filing(), _news()], issuer=[_release()])
    html = _html(_run("theme_page.py", "theme", tmp_path, slug="memory"))

    assert "SK hynix U.S.-traded" in html
    assert "Samsung names new heads" in html
    assert "reinstated Jen-Hsun Huang" not in html


def test_theme_page_lists_its_tracked_companies_with_links(tmp_path):
    _seed(tmp_path, issuer=[_release()])
    html = _html(_run("theme_page.py", "theme", tmp_path, slug="memory"))

    assert f'href="{feed_rows.company_href(_SAMSUNG)}"' in html
    assert "Active in view" in html


def test_an_unknown_theme_gets_a_plain_not_found_state(tmp_path):
    html = _html(_run("theme_page.py", "theme", tmp_path, slug="not-a-theme"))

    assert "Theme not found" in html


def test_theme_page_keeps_background_out_until_asked(tmp_path):
    _seed(tmp_path, editorial=[_news(id="bg", headline="Memory background chatter", materiality_tier=NewsMaterialityTier.BACKGROUND)])
    html = _html(_run("theme_page.py", "theme", tmp_path, slug="memory"))

    assert "Memory background chatter" not in html


# --- Today --------------------------------------------------------------------

def test_today_lists_high_signal_filings_and_releases_together(tmp_path):
    """The README's item-5 finding: "Latest signals" showed news only.
    The high-signal list now carries filings too."""
    _seed(tmp_path, editorial=[_filing(), _news()], issuer=[_release()])
    html = _html(_run("dashboard_page.py", "dashboard", tmp_path))

    assert "What matters today" in html
    assert "reinstated Jen-Hsun Huang" in html  # a filing
    assert "Samsung names new heads" in html  # a release
    assert "SK hynix U.S.-traded" not in html.split("More from tracked coverage")[0]  # Early, not High


def test_today_labels_a_filing_as_a_filing(tmp_path):
    _seed(tmp_path, editorial=[_filing()])
    html = _html(_run("dashboard_page.py", "dashboard", tmp_path))

    assert 'class="er-kind-chip">FILING<' in html


def test_today_counts_high_and_early_items_per_theme(tmp_path):
    _seed(tmp_path, editorial=[_filing(), _news()], issuer=[_release()])
    html = _html(_run("dashboard_page.py", "dashboard", tmp_path))

    assert "Themes" in html and "High + Early · 7d" in html
    assert f'href="{feed_rows.theme_href("memory")}"' in html


def test_today_coverage_health_says_unavailable_on_json_rather_than_guessing(tmp_path):
    html = _html(_run("dashboard_page.py", "dashboard", tmp_path))

    assert "Coverage health" in html
    assert "not available right now" in html


def test_today_keeps_the_earlier_sections_below_the_mockup_content(tmp_path):
    html = _html(_run("dashboard_page.py", "dashboard", tmp_path))

    assert "More from tracked coverage" in html
    assert html.index("What matters today") < html.index("More from tracked coverage")

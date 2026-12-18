"""G-H6 (design/EVIDENCE_RULES.md, R9): when a read fails, the Company,
Theme, Today and Theses pages say "unavailable", never 0 or "none". An
empty read ("we looked and found nothing") keeps its own wording."""
from __future__ import annotations

from types import SimpleNamespace

from src.ui.components import feed_rows
from src.ui.pages import company, dashboard


def _issuer():
    return next(iter(feed_rows._ISSUERS_BY_ID.values()))


def test_company_recent_filings_failed_read_is_unavailable_not_none():
    html = company._recent_filings_html(None, _issuer())
    assert "temporarily unavailable" in html
    assert "No filings" not in html


def test_company_recent_filings_empty_read_still_says_none():
    html = company._recent_filings_html([], _issuer())
    assert "No filings in the last 7 days." in html
    assert "unavailable" not in html


def test_today_themes_card_failed_read_shows_no_zeros():
    html = dashboard._themes_card_html(None)
    assert "Theme counts are temporarily unavailable." in html
    assert 'er-panel-value">0<' not in html


def test_today_thesis_card_failed_list_read_is_unavailable_not_no_thesis():
    html = dashboard._thesis_card_html(None, {})
    assert "Theses are temporarily unavailable." in html
    assert "No published research thesis yet." not in html


def test_today_thesis_card_empty_list_still_says_no_thesis():
    assert "No published research thesis yet." in dashboard._thesis_card_html([], {})


def test_today_thesis_card_failed_evidence_read_shows_no_zero_counts():
    theme = SimpleNamespace(id="t1", title="Memory capex", category="Semiconductors", updated_at="2026-12-01")
    html = dashboard._thesis_card_html([theme], {"t1": None})
    assert "Memory capex" in html
    assert "Evidence counts are temporarily unavailable." in html
    assert "0 supports" not in html


def test_published_theme_stats_fails_closed(monkeypatch):
    from src.data_access import backend_factory

    def _boom(_settings):
        raise RuntimeError("down")

    monkeypatch.setattr(backend_factory, "get_theme_repository", _boom)
    themes, details = dashboard._published_theme_stats(None)
    assert themes is None and details == {}

    class _Repo:
        def list_published_themes(self):
            return [SimpleNamespace(id="t1")]

        def evidence_for_theme(self, _id):
            raise RuntimeError("down")

        def company_map_for_theme(self, _id):
            return ()

    monkeypatch.setattr(backend_factory, "get_theme_repository", lambda _s: _Repo())
    themes, details = dashboard._published_theme_stats(None)
    assert [t.id for t in themes] == ["t1"]
    assert details == {"t1": None}


# --- Theme page and Theses index, rendered -------------------------------

from tests.test_company_theme_today_pages import _html, _run  # noqa: E402
from tests.test_themes_research_page import _FakeRepo, _run_with_repo, _theme  # noqa: E402


def test_theme_page_failed_activity_read_is_unavailable_not_zero(tmp_path, monkeypatch):
    from src.ui.pages import theme

    monkeypatch.setattr(theme, "_activity", lambda settings, slug: None)
    html = _html(_run("theme_page.py", "theme", tmp_path, slug="memory"))
    assert "High and Early items unavailable" in html
    assert "0 High and Early items" not in html


def test_theses_index_failed_count_read_is_unavailable_not_zero_items(monkeypatch):
    class _CountsFail(_FakeRepo):
        def evidence_for_theme(self, theme_id):
            raise RuntimeError("boom - must never reach the UI")

    at = _run_with_repo(monkeypatch, _CountsFail(themes=[_theme()]))
    assert not at.exception
    text = " ".join(m.value for m in at.markdown)
    assert "Evidence and company counts are temporarily unavailable." in text
    assert "0 items" not in text
    assert "boom" not in text

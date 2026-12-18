"""Dashboard speed pass (design/DECISIONS.md 2026-12-18).

Covers the five parts of the change:
  1. repository-read timing lines (names and counts only);
  2. the shared story reads: windowed editorial query, one read per
     rerun, a 60 s cross-user cache, and no caching of a failed read;
  3. paint first: page frames draw before the reads, the sidebar's
     data-backed parts are filled after the page body;
  4. Streamlit's chrome hidden from the first element of every run;
  5. one page title and favicon.
"""
from __future__ import annotations

import ast
import logging
import threading
import tomllib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src.config.settings import Settings
from src.data_access import backend_factory
from src.data_access.daily_news import daily_news_backend, editorial_story_store
from src.data_access.daily_news.story_window import (
    SQL_ISO_DATE_PREFIX_PATTERN,
    published_on_or_after_superset,
)
from src.data_access.postgres_state_db import editorial_story_repository as postgres_editorial
from src.models.daily_news_models import EditorialStory, NewsMaterialityTier
from src.ui import render_timing, rerun_memo, story_reads

REPO_ROOT = Path(__file__).parent.parent


# --- 1. repository-read timing ---------------------------------------------

def _timing_records(caplog):
    return [r.getMessage() for r in caplog.records if r.name == render_timing.LOGGER_NAME]


@pytest.fixture
def timing_caplog(caplog):
    logger = logging.getLogger(render_timing.LOGGER_NAME)
    logger.addHandler(caplog.handler)
    caplog.set_level(logging.INFO, logger=render_timing.LOGGER_NAME)
    yield caplog
    logger.removeHandler(caplog.handler)


def test_a_repository_read_logs_its_name_duration_and_row_count(timing_caplog):
    with render_timing.repository_read("editorial_stories.recent") as read:
        read.rows = 541

    [line] = [m for m in _timing_records(timing_caplog) if "repository_read_timing" in m]
    assert 'read="editorial_stories.recent"' in line
    assert "rows=541" in line
    assert 'outcome="completed"' in line
    assert 'route="none"' in line  # outside a page render
    assert "elapsed_ms=" in line


def test_a_failed_read_logs_the_exception_class_only_and_re_raises(timing_caplog):
    with pytest.raises(RuntimeError):
        with render_timing.repository_read("daily_news_stories.all"):
            raise RuntimeError("postgresql://user:secret@db.example.test/prod")

    [line] = [m for m in _timing_records(timing_caplog) if "repository_read_timing" in m]
    assert 'outcome="failed" failure_kind="RuntimeError"' in line
    assert "secret" not in line and "postgresql" not in line


def test_a_read_name_that_is_not_a_fixed_identifier_is_never_logged(timing_caplog):
    with render_timing.repository_read("Samsung Electronics; DROP"):
        pass

    [line] = [m for m in _timing_records(timing_caplog) if "repository_read_timing" in m]
    assert 'read="unnamed"' in line
    assert "Samsung" not in line


def test_reads_inside_a_render_are_counted_on_the_step_record(timing_caplog):
    with render_timing.page_render("dashboard"):
        render_timing.mark_setup_complete()
        with render_timing.repository_read("daily_news_stories.all"):
            pass
        with render_timing.repository_read("daily_news_stories.all"):
            pass

    messages = _timing_records(timing_caplog)
    assert any('route="dashboard" read="daily_news_stories.all"' in m for m in messages)
    [step_line] = [m for m in messages if 'event="dashboard_step_timing"' in m]
    assert 'counters="reads.daily_news_stories.all=2"' in step_line


# --- 2a. the read window ----------------------------------------------------

@pytest.mark.parametrize("published_at, expected", [
    ("2026-12-12T00:00:00+00:00", True),        # on the bound
    ("2026-12-18T13:17:57.877528+00:00", True),  # microseconds
    ("2026-12-18", True),                        # bare date
    ("2026-12-14T15:35:00", True),               # no offset
    ("2026-12-11T23:59:59+00:00", False),        # before the bound
    ("20260729", True),                          # compact shape: always kept
    ("", True),                                  # empty: always kept
    (None, True),                                # missing: always kept
])
def test_the_window_keeps_every_story_that_could_be_on_or_after_the_bound(published_at, expected):
    assert published_on_or_after_superset(published_at, date(2026, 12, 12)) is expected


def test_the_postgres_and_python_window_patterns_are_the_same_text():
    assert postgres_editorial._ISO_DATE_PREFIX_PATTERN == SQL_ISO_DATE_PREFIX_PATTERN


def test_the_postgres_windowed_query_keeps_odd_shapes_and_the_suppressed_rule():
    captured = {}

    class _Conn:
        def execute(self, sql, params):
            captured["sql"], captured["params"] = sql, params

            class _Rows:
                def fetchall(self_inner):
                    return []
            return _Rows()

    assert postgres_editorial.load_stories_published_since(_Conn(), date(2026, 12, 11)) == {}
    sql = captured["sql"]
    assert "status <> %s" in sql
    assert "published_at IS NULL OR published_at !~ %s OR published_at >= %s" in sql
    assert captured["params"] == (
        postgres_editorial.STATUS_SUPPRESSED, SQL_ISO_DATE_PREFIX_PATTERN, "2026-12-11",
    )


def _editorial(story_id: str, published_at: str) -> EditorialStory:
    return EditorialStory(
        id=story_id, headline=f"Headline {story_id}", publisher="Fictional Wire",
        source_url=f"https://example.test/{story_id}", published_at=published_at,
        retrieved_at=published_at, excerpt=None, matched_companies=("Global Co",),
        matched_themes=("ai-buildout",), source_feed_id="feed-1",
        materiality_tier=NewsMaterialityTier.WATCHLIST,
    )


def test_the_json_windowed_read_applies_the_same_superset_rule(tmp_path):
    editorial_story_store.upsert_new_stories(tmp_path, [
        _editorial("new", "2026-12-17T10:00:00+00:00"),
        _editorial("old", "2026-10-01T10:00:00+00:00"),
        _editorial("compact", "20260729"),
    ])
    repository = daily_news_backend.get_editorial_story_repository(Settings(db_backend="json", cache_dir=tmp_path))

    windowed = repository.load_stories_published_since(date(2026, 12, 11))

    assert set(windowed) == {"new", "compact"}
    assert set(repository.load_stories()) == {"new", "old", "compact"}


def test_the_window_is_a_superset_of_what_the_display_rules_show(tmp_path):
    """Every story the display rules would show from the full table is
    still shown from the windowed read — the window only drops stories
    the rules would drop anyway. High and Early show for 7 days (Signals
    selection fix, 2026-12-18), so the stories span 15 days."""
    from src.data_access.daily_news.editorial_pipeline import select_visible_editorial_stories

    now = datetime.now(timezone.utc)
    stories = [_editorial(f"s{i}", (now - timedelta(hours=6 * i)).isoformat()) for i in range(60)]
    editorial_story_store.upsert_new_stories(tmp_path, stories)
    settings = Settings(db_backend="json", cache_dir=tmp_path)
    repository = daily_news_backend.get_editorial_story_repository(settings)

    from_full = select_visible_editorial_stories(repository.load_stories(), now=now)
    from_window = select_visible_editorial_stories(story_reads.recent_editorial_stories(settings), now=now)

    assert [s.id for s in from_window] == [s.id for s in from_full]
    assert len(story_reads.recent_editorial_stories(settings)) < len(stories)


# --- 2b. one read per rerun, failures never remembered -----------------------

def test_the_rerun_memo_loads_once_inside_a_scope_and_every_time_outside():
    calls = []

    def _load():
        calls.append(1)
        return {"a": 1}

    rerun_memo.get_or_load("k", _load)
    rerun_memo.get_or_load("k", _load)
    assert len(calls) == 2  # no scope: no sharing

    with rerun_memo.scope():
        first = rerun_memo.get_or_load("k", _load)
        second = rerun_memo.get_or_load("k", _load)
    assert first is second
    assert len(calls) == 3


def test_the_rerun_memo_never_remembers_a_failure():
    attempts = []

    def _flaky():
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("read failed")
        return "value"

    with rerun_memo.scope():
        with pytest.raises(RuntimeError):
            rerun_memo.get_or_load("k", _flaky)
        assert rerun_memo.get_or_load("k", _flaky) == "value"
    assert len(attempts) == 2


def test_the_rerun_memo_is_dropped_when_the_scope_ends_and_is_per_thread():
    with rerun_memo.scope():
        rerun_memo.get_or_load("k", lambda: "outer")
        seen_in_other_thread = []
        thread = threading.Thread(target=lambda: seen_in_other_thread.append(rerun_memo.active()))
        thread.start()
        thread.join()
    assert seen_in_other_thread == [False]
    assert rerun_memo.active() is False


def test_the_sections_of_one_render_share_one_issuer_read(monkeypatch, tmp_path):
    loads = []

    class _Repo:
        def load_stories(self):
            loads.append(1)
            return {}

    monkeypatch.setattr(daily_news_backend, "get_daily_news_repository", lambda settings: _Repo())
    settings = Settings(db_backend="json", cache_dir=tmp_path)

    with rerun_memo.scope():
        story_reads.issuer_stories(settings)
        story_reads.issuer_stories(settings)
        story_reads.canonical_issuer_stories(settings)

    assert loads == [1]


_CACHE_PROBE_SCRIPT = '''
import streamlit as st
from src.config.settings import Settings
from src.ui import rerun_memo, story_reads

settings = Settings(db_backend="json", cache_dir=st.session_state.get("cache_dir"))
with rerun_memo.scope():
    try:
        stories = story_reads.issuer_stories(settings)
    except Exception:
        st.markdown("unavailable")
    else:
        st.markdown(f"stories={len(stories)}")
'''


def _probe(tmp_path) -> AppTest:
    at = AppTest.from_string(_CACHE_PROBE_SCRIPT, default_timeout=15)
    at.session_state["cache_dir"] = str(tmp_path)
    return at


def test_a_failed_read_is_not_cached_and_still_shows_unavailable(monkeypatch, tmp_path):
    state = {"fail": True, "loads": 0}

    class _Repo:
        def load_stories(self):
            state["loads"] += 1
            if state["fail"]:
                raise RuntimeError("store unreachable")
            return {"story-1": object()}

    monkeypatch.setattr(daily_news_backend, "get_daily_news_repository", lambda settings: _Repo())
    at = _probe(tmp_path)

    at.run()
    assert [m.value for m in at.markdown] == ["unavailable"]

    state["fail"] = False
    at.run()  # within the TTL: the failure must not have been cached
    assert [m.value for m in at.markdown] == ["stories=1"]
    assert state["loads"] == 2


def test_a_successful_read_is_shared_across_reruns_for_the_ttl(monkeypatch, tmp_path):
    loads = []

    class _Repo:
        def load_stories(self):
            loads.append(1)
            return {}

    monkeypatch.setattr(daily_news_backend, "get_daily_news_repository", lambda settings: _Repo())
    at = _probe(tmp_path)
    at.run()
    at.run()
    _probe(tmp_path).run()  # another session, same store

    assert loads == [1]
    assert story_reads.STORY_READ_CACHE_TTL_SECONDS == 60


def test_the_cache_key_never_holds_the_settings_object_or_a_url():
    """Only (backend, cache dir, URL-configured flag) identifies an entry;
    Settings goes in underscore-prefixed, which Streamlit never hashes."""
    settings = Settings(db_backend="postgres", cache_dir=Path("/tmp/x"), state_db_url="postgresql://u:p@h/db")
    identity = story_reads._identity(settings)
    assert identity == ("postgres", "/tmp/x", True)
    assert not any("postgresql" in str(part) for part in identity)


def test_the_story_read_module_holds_no_user_scoped_input():
    source = (REPO_ROOT / "src" / "ui" / "story_reads.py").read_text(encoding="utf-8")
    for user_scoped in ("st.user", "session_state", "email"):
        assert user_scoped not in source


# --- 2c. the daily-news factory migrates once per process --------------------

def test_the_daily_news_factories_migrate_once_per_process(monkeypatch):
    monkeypatch.setattr(backend_factory, "_MIGRATED_POSTGRES_IDENTITIES", set())
    monkeypatch.setattr(backend_factory, "_MIGRATION_ORDINALS", {})
    migrations = []

    class _Conn:
        def close(self):
            pass

    monkeypatch.setattr(daily_news_backend.postgres_state_db_connection, "connect", lambda dsn: _Conn())
    monkeypatch.setattr(backend_factory.postgres_schema, "migrate", lambda conn: migrations.append(conn))
    settings = Settings(db_backend="postgres", state_db_url="host=db.example.test dbname=eeva")

    daily_news_backend.get_daily_news_repository(settings)
    daily_news_backend.get_editorial_story_repository(settings)
    daily_news_backend.get_daily_news_repository(settings)

    assert len(migrations) == 1


def test_a_failed_migration_is_retried_on_the_next_call(monkeypatch):
    monkeypatch.setattr(backend_factory, "_MIGRATED_POSTGRES_IDENTITIES", set())
    monkeypatch.setattr(backend_factory, "_MIGRATION_ORDINALS", {})
    attempts = []

    def _migrate(conn):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("migration failed")

    monkeypatch.setattr(daily_news_backend.postgres_state_db_connection, "connect", lambda dsn: object())
    monkeypatch.setattr(backend_factory.postgres_schema, "migrate", _migrate)
    settings = Settings(db_backend="postgres", state_db_url="host=db.example.test dbname=eeva")

    with pytest.raises(RuntimeError):
        daily_news_backend.get_daily_news_repository(settings)
    daily_news_backend.get_daily_news_repository(settings)
    daily_news_backend.get_daily_news_repository(settings)

    assert len(attempts) == 2


# --- 3. paint first ----------------------------------------------------------

def test_the_chrome_fills_the_sidebar_data_only_after_the_page_body(monkeypatch):
    """Through app.py's real entry point (the only harness that
    registers the nav pages): the page body and footer run first, then
    the badge counts, then the refresh line — and the badge still lands.

    The footer marks "body done": with_chrome calls it right after the
    page function. (app.py's page set is a process-wide cache_resource,
    so patching a page's render function would not reach it.)"""
    import streamlit.user_info as user_info_module

    from src.ui import ui

    order = []
    monkeypatch.setattr(user_info_module, "_get_user_info", lambda: {"is_logged_in": True, "email": "reader@example.test"})
    monkeypatch.delenv("EDGE_PRIVATE_BETA_ALLOWED_EMAILS", raising=False)
    monkeypatch.setattr(ui, "_nav_badge_counts", lambda: order.append("badges") or {"daily_news": 3})
    monkeypatch.setattr(ui, "_latest_filings_refresh_label", lambda: order.append("refresh") or None)
    monkeypatch.setattr(ui, "render_footer", lambda nav_key: order.append(f"body_done:{nav_key}"))
    # Today's eyebrow imports the label function by name; pin its own
    # binding so this test does not depend on which test imported the
    # dashboard first.
    import src.ui.pages.dashboard as dashboard_page

    monkeypatch.setattr(dashboard_page, "_latest_filings_refresh_label", lambda: None)

    at = AppTest.from_file(str(REPO_ROOT / "app.py"), default_timeout=30)
    at.run()  # first visit: Home, no sidebar
    order.clear()
    at.run()  # Dashboard with the rail

    assert not at.exception
    assert order == ["body_done:dashboard", "badges", "refresh"]
    assert any("er-rail-count" in m.value and ">3<" in m.value for m in at.sidebar.markdown)


@pytest.mark.parametrize("module_path, frame_marker, read_marker", [
    ("src/ui/pages/dashboard.py", "subtitle_slot = _render_header_frame()", "feed = build_signals_feed("),
    ("src/ui/pages/daily_news.py", "feed_slot = loading_slot(", "feed = build_signals_feed("),
    ("src/ui/pages/company.py", "timeline_slot = loading_slot(", "entries = _timeline_entries("),
    ("src/ui/pages/radar_inbox.py", 'page_header("Filings", _PAGE_SUBTITLE)', "snapshot = _load_dashboard_snapshot("),
])
def test_each_page_draws_its_frame_before_its_read(module_path, frame_marker, read_marker):
    source = (REPO_ROOT / module_path).read_text(encoding="utf-8")
    render_body = source[source.index("\ndef render("):]
    assert render_body.index(frame_marker) < render_body.index(read_marker)


def test_the_loading_placeholder_carries_no_data_and_is_announced():
    from src.ui.components import skeletons

    at = AppTest.from_string("from src.ui.components.skeletons import loading_slot\nloading_slot(lines=2)\n")
    at.run()
    [html] = [m.value for m in at.markdown]
    assert 'role="status"' in html and 'aria-label="Loading"' in html
    assert html.count("er-skel-line") == 2
    assert skeletons.loading_slot  # public


# --- 4 and 5. chrome, title, favicon ----------------------------------------

def test_config_sets_the_minimal_toolbar_and_keeps_the_theme_sections():
    config = tomllib.loads((REPO_ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert config["client"]["toolbarMode"] == "minimal"
    assert {"theme", "server", "browser"} <= set(config)


def test_chrome_css_hides_every_piece_of_streamlit_chrome():
    css = (REPO_ROOT / "assets" / "chrome.css").read_text(encoding="utf-8")
    for selector in (
        '[data-testid="stStatusWidget"]', '[data-testid="stMainMenu"]', '[data-testid="stAppDeployButton"]',
        '[data-testid="stDecoration"]', "#MainMenu", "footer",
    ):
        assert selector in css
    # The sidebar expand button lives inside the toolbar: never hidden.
    assert '[data-testid="stToolbar"] {\n    display: none' not in css


def _module_statements():
    return ast.parse((REPO_ROOT / "app.py").read_text(encoding="utf-8")).body


def test_app_hides_the_chrome_immediately_after_set_page_config():
    calls = []
    for node in _module_statements():
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            func = node.value.func
            calls.append(func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None))
    assert calls[:2] == ["set_page_config", "hide_streamlit_chrome"]


def test_hide_streamlit_chrome_sends_the_stylesheet():
    at = AppTest.from_string("from src.ui.chrome import hide_streamlit_chrome\nhide_streamlit_chrome()\n")
    at.run()
    assert not at.exception
    sent = [str(node.proto) for node in at.get("html")]
    assert any("stStatusWidget" in body and "<style>" in body for body in sent)

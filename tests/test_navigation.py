"""Focused app-level routing regression tests, against app.py's real
`st.navigation` entry point — not the isolated per-page harnesses in
tests/apptest_pages/ (those prove a page renders in isolation; these prove
something about the *routing/registration* layer itself).

Context (see design/DECISIONS.md's navigation-bug-repair entry): a live
browser reproduction found that `st.Page` objects — and the
`with_chrome(...)` closures wrapped inside them — were rebuilt from scratch
on every single script rerun. That is directly observable here: two
consecutive `AppTest.run()` calls, both landing in the same "is dashboard
default" phase, used to hand back a *different* Python object for the same
logical page each time. `app.py`'s `_build_pages` is now wrapped in
`st.cache_resource`, keyed only on `dashboard_is_default`, specifically so
this is no longer true.

AppTest limitation (confirmed via `inspect.signature`/docstring on this
Streamlit version): `AppTest.switch_page()` only supports *file-based*
pages ("a path of the page to switch to, relative to the main script's
location"). This app's pages are registered as `st.Page(callable, ...)`
around ordinary Python functions, not separate page files, so
`switch_page()` does not apply here — AppTest has no way to simulate a
user clicking a specific `st.page_link` and landing on that target page.
What CAN be verified through the real entry point: that `app.py` runs
clean and lands on its expected default page, that every registered page's
`st.Page` object stays identical across reruns within the same
default-phase (the property the cache fix establishes), and — via the
existing tests/apptest_pages/*.py harnesses, which call the exact same
`with_chrome(render_fn, key)` callables app.py registers — that every
route's own render path is exception-free. Live click-through verification
(a real browser actually clicking each sidebar link) was performed
separately during development; it is out of reach for this repo's existing
AppTest-only convention and is not simulated here.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src.ui.ui import HIDDEN_FROM_NAV, PRIMARY_NAV, SYSTEM_NAV

APP_PATH = Path(__file__).parent.parent / "app.py"

_ALL_REGISTERED_KEYS = ["root", "home"] + [k for k, _ in PRIMARY_NAV + SYSTEM_NAV + HIDDEN_FROM_NAV] + [
    "disclaimer", "daily_news_admin", "research_cases", "theme_workspace", "company_discovery_admin",
    # Admin Users v1 (design/DECISIONS.md) — same hidden-but-reachable
    # pattern as the other admin pages above.
    "admin_users",
    # Open-beta feedback (design/DECISIONS.md) — same hidden-but-reachable
    # pattern as the pages above.
    "feedback",
    # Autonomous Research Agent — Verified Updates (design/AUTONOMOUS_
    # EVIDENCE_FIRST_RESEARCH_AGENT_DESIGN_2026_09_17.md, §9.2) — same
    # hidden-but-reachable pattern, gated inside the page by
    # settings.verified_updates_page_enabled (default off).
    "verified_updates",
    # UI redesign items 3 and 4 — the Company and Theme detail pages,
    # hidden from the rail and reached from company/theme cells.
    "company", "theme",
    # Agent Review (Agent Observability and Shadow Mode release) — same
    # hidden-but-reachable pattern, gated inside the page by both
    # settings.agent_review_page_enabled (default off) and is_admin().
    "agent_review",
]


@pytest.fixture(autouse=True)
def _guard_against_live_calls(monkeypatch):
    """Belt-and-suspenders: nothing in this file clicks a scan/process
    button (AppTest can't simulate the page_link click these tests are
    about anyway), but every live-call boundary is monkeypatched to raise
    if anything ever does reach it, so this suite can never make a real
    network call."""

    def _forbidden(*_args, **_kwargs):
        raise AssertionError("Test attempted a live call — this suite must stay network-free.")

    for module_path, attr in [
        ("src.data_access.dart.radar_service", "run_scan"),
        ("src.data_access.dart.radar_service", "process_candidate_now"),
        ("src.data_access.edgar.edgar_service", "run_scan"),
        ("src.data_access.edgar.edgar_service", "process_candidate_now"),
        ("src.data_access.edinet.edinet_service", "run_scan"),
        ("src.data_access.edinet.edinet_service", "process_candidate_now"),
    ]:
        monkeypatch.setattr(f"{module_path}.{attr}", _forbidden, raising=True)


def test_app_entry_point_runs_without_exception():
    at = AppTest.from_file(str(APP_PATH), default_timeout=15)
    at.run()
    assert not at.exception


def _sign_in_as(monkeypatch, email: str = "tester@example.test") -> None:
    """Simulates a real authenticated user for AppTest — mirrors
    tests/test_app_auth_gate.py's own technique (see that file's module
    docstring for why: AppTest has no public API for a logged-in st.user,
    so this monkeypatches the private streamlit.user_info._get_user_info
    seam every st.user access funnels through)."""
    import streamlit.user_info as user_info_module

    monkeypatch.setattr(user_info_module, "_get_user_info", lambda: {"is_logged_in": True, "email": email})
    monkeypatch.delenv("EDGE_PRIVATE_BETA_ALLOWED_EMAILS", raising=False)


def test_the_hidden_root_page_owns_the_root_on_every_visit(monkeypatch):
    """Replaces the retired first-visit-Home behaviour, and then the
    short-lived Dashboard-as-default that replaced it. Dashboard must NOT
    be the default page: Streamlit reports url_path "" for whichever page
    is, which cost Dashboard both its own route and every link aimed at
    it. The hidden root redirect carries default instead — see
    tests/test_root_route_redirect.py for the full contract.

    `st.Page` doesn't expose `default` publicly on this Streamlit version
    (only the private `_default`) — used here only to assert this app's
    own registration, not as a documented public API. The user-visible
    consequences are asserted through the public url_path and the
    rendered page_link protos in the routing test file."""
    _sign_in_as(monkeypatch)
    at = AppTest.from_file(str(APP_PATH), default_timeout=15)

    at.run()  # first-ever run of this session
    pages = at.session_state["_pages"]
    assert pages["root"]._default is True
    assert pages["dashboard"]._default is False
    assert pages["home"]._default is False
    assert pages["dashboard"].url_path == "dashboard"

    at.run()  # and every rerun after it — no per-session flip any more
    pages = at.session_state["_pages"]
    assert pages["root"]._default is True
    assert pages["dashboard"]._default is False
    assert pages["home"]._default is False
    assert pages["dashboard"].url_path == "dashboard"


def test_every_registered_page_key_present_with_no_change_to_labels_or_order(monkeypatch):
    """Regression guard for the exact nav tables app.py reads from — now
    the UI redesign's six-item rail (item 1): Today · Feed · Companies ·
    Themes · Theses · Coverage. Also asserts that everything taken out of
    the rail over successive passes is still a registered route, and that
    every expected dict key exists post-registration."""
    assert [k for k, _ in PRIMARY_NAV] == [
        "dashboard", "daily_news", "companies", "theme_index", "themes",
    ]
    # Display labels only — every route key above is the one it has
    # always been. "dashboard" -> "Today", "daily_news" -> "Feed"
    # (internally still Daily News), and "themes" -> "Theses" (the
    # curated research narratives, user-facing "Research Theses" since
    # that page was written, shortened to fit the rail).
    assert [label for _, label in PRIMARY_NAV] == [
        "Today", "Feed", "Companies", "Themes", "Theses",
    ]
    assert [k for k, _ in SYSTEM_NAV] == ["coverage"]
    assert [label for _, label in SYSTEM_NAV] == ["Coverage"]

    # The two route keys whose labels are one letter apart in meaning and
    # must never be swapped: "theme_index" is the content-theme TAG
    # TAXONOMY (src/ui/pages/theme_index.py, five slugs), "themes" is the
    # curated Research Theses (src/ui/pages/themes_research.py). See
    # src/logic/theme_taxonomy.py's docstring for the naming split.
    assert dict(PRIMARY_NAV)["theme_index"] == "Themes"
    assert dict(PRIMARY_NAV)["themes"] == "Theses"

    # Filings (radar_inbox) moved out of the rail in item 1 — the
    # six-item nav has no slot for it, and item 2 is what merges its
    # filings into the Feed. It stays a fully registered route reachable
    # by direct URL and by the command palette's "Open Filings" action.
    # If item 2 is ever abandoned, put it back in PRIMARY_NAV rather than
    # leaving the app with no path to the filing list.
    assert [k for k, _ in HIDDEN_FROM_NAV] == ["radar_inbox", "signals", "methodology", "about"]
    assert [label for k, label in HIDDEN_FROM_NAV if k == "radar_inbox"] == ["Filings"]
    # Product-naming separation (design/DECISIONS.md): "Signals" (the
    # Radar-derived concept, route key "signals") renamed to "Radar
    # Signals" once Daily News claimed the bare "Signals" label. That
    # label is now "Feed", and "Radar Signals" is unchanged.
    assert [label for k, label in HIDDEN_FROM_NAV if k == "signals"] == ["Radar Signals"]

    _sign_in_as(monkeypatch)
    at = AppTest.from_file(str(APP_PATH), default_timeout=15)
    at.run()
    pages = at.session_state["_pages"]
    assert set(pages.keys()) == set(_ALL_REGISTERED_KEYS)


def test_page_objects_stay_identical_across_reruns_within_the_same_default_phase(monkeypatch):
    """The actual regression test for the navigation-bug-repair fix: before
    it, `app.py` rebuilt a brand-new `st.Page` (and a brand-new wrapped
    callable) on every single rerun. `st.cache_resource` now makes
    `_build_pages` hand back the *same* objects for the same
    `dashboard_is_default` value — this asserts that stays true two reruns
    in a row, once the session is past its first visit."""
    _sign_in_as(monkeypatch)
    at = AppTest.from_file(str(APP_PATH), default_timeout=15)
    at.run()  # first visit — dashboard_is_default=False phase
    at.run()  # now stably in the dashboard_is_default=True phase
    pages_a = at.session_state["_pages"]

    at.run()  # another rerun, same phase (dashboard already the default)
    pages_b = at.session_state["_pages"]

    for key in _ALL_REGISTERED_KEYS:
        assert pages_a[key] is pages_b[key], f"'{key}' page object was rebuilt across reruns in the same phase"


@pytest.mark.parametrize("harness_file", ["dashboard_page.py", "radar_inbox_page.py", "daily_news_page.py", "coverage_page.py", "coverage_admin_page.py", "signals_page.py", "methodology_page.py", "about_page.py"])
def test_every_visible_route_renders_through_its_registered_render_callable(harness_file):
    """Every harness here calls the exact same `with_chrome(render_fn, key)`
    callable app.py registers as that route's `st.Page` — not a
    reimplementation. This is the practical substitute for AppTest's
    unavailable page_link-click simulation (see module docstring): it
    confirms each route's own render path is exception-free, even though it
    can't simulate a user clicking there from another page."""
    harness_dir = Path(__file__).parent / "apptest_pages"
    at = AppTest.from_file(str(harness_dir / harness_file), default_timeout=15)
    at.run()
    assert not at.exception, f"{harness_file} raised: {at.exception}"

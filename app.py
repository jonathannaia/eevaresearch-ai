"""EevaResearch AI — foundation-phase entry point.

Run with: streamlit run app.py

Registers Home (first-visit landing, no sidebar), the WORKSPACE routes
(Dashboard, Radar, Themes, Signals — product-naming separation, design/
DECISIONS.md: "Signals" is Daily News's own selective, cross-source
disclosure feed, route key "daily_news"), the SYSTEM route (Methodology &
Coverage, reusing the Coverage page/route), and routes that stay fully
reachable but are no longer linked from any visible sidebar group —
Coverage/Radar Signals/Methodology/About (direct URL, the command
palette, in-page cross-links; "Radar Signals" is the renamed, unrelated,
Radar-filing-derived concept, route key "signals" — unchanged from
before) and Disclaimer (Methodology's cross-link and the
page footer) — see design/eevaresearch-brief.md §4 for the original
route table and design/DECISIONS.md for the navigation-cleanup pass that
reorganized it. Watchlists, Research (canned-demo-answer chat), and
Company (a single fictional ticker) were removed entirely in the
reader-facing data-integrity pass (design/DECISIONS.md) — none had any
live real data of its own. src/ui/ui.render_sidebar is the persistent
left-rail nav widget.

Admin Users v1 (design/DECISIONS.md) adds one more hidden-but-reachable
route, admin_users — see that page's own module docstring and
src/ui/ui.py's is_admin() for its authorization design.
"""
from __future__ import annotations

import dataclasses
from datetime import datetime, timezone
from pathlib import Path

import streamlit as st

from src.config.settings import get_settings
from src.data_access import backend_factory
from src.logic import account_access
from src.ui import access_screens, today_warmup
from src.ui.beta_gate import BetaGateReason, evaluate_beta_gate
from src.ui.session_bookkeeping import record_sign_in_in_background
from src.ui.pages import (
    about,
    admin_users,
    agent_review,
    companies,
    company,
    company_discovery_admin,
    coverage,
    daily_news,
    daily_news_admin,
    dashboard,
    disclaimer,
    feedback,
    home,
    methodology,
    radar_inbox,
    research_cases,
    root,
    signals,
    theme_index,
    theme_workspace,
    theme,
    themes_research,
    verified_updates,
)
from src.ui.chrome import hide_streamlit_chrome
from src.ui.ui import HIDDEN_FROM_NAV, PRIMARY_NAV, READ_IDS_KEY, SYSTEM_NAV, with_chrome

# Streamlit favicon fix: a dedicated, square (128x128, transparent-
# background) favicon asset — assets/eeva-logo.png is a real EevaResearch
# mark but is a non-square 116x128 canvas, kept as-is here since it's
# also used at a larger, non-favicon size by src/ui/ui.py's sidebar brand
# mark. page_icon falls back to None (Streamlit's own default) rather
# than raising if this asset is ever missing from a deployment — never a
# hard crash over a cosmetic asset.
_FAVICON_PATH = Path(__file__).resolve().parent / "assets" / "favicon.png"

# One browser-tab title and one favicon on every page (dashboard speed
# pass, design/DECISIONS.md 2026-12-18): "EevaResearch". Set here, in the
# entrypoint, it holds for every routed page: checked in a browser on
# Streamlit 1.68, the tab keeps this title after a full load of any
# url_path and after an in-app st.page_link navigation, so the st.Page
# titles below (used for breadcrumbs, not for the tab) stay as they are.
st.set_page_config(
    page_title="EevaResearch",
    page_icon=str(_FAVICON_PATH) if _FAVICON_PATH.exists() else None,
    layout="wide",
    initial_sidebar_state="expanded",
)
# The first element of every run, before the sign-in gate and any read:
# hides Streamlit's running indicator, menu, deploy button, footer and
# header decoration from the first paint (src/ui/chrome.py).
hide_streamlit_chrome()

_RENDER_FNS = {
    "dashboard": dashboard.render,
    "radar_inbox": radar_inbox.render,
    "daily_news": daily_news.render,
    "companies": companies.render,
    "theme_index": theme_index.render,
    "coverage": coverage.render,
    "themes": themes_research.render,
    "signals": signals.render,
    "methodology": methodology.render,
    "about": about.render,
}

# UI redesign item 1 — the one url_path change in this table:
#
#   "theme_index" (the content-theme TAG TAXONOMY, new page) takes
#   /themes, and "themes" (the curated Research Theses, unchanged page)
#   moves from /themes to /theses.
#
# Both labels now match their own URL, which they could not both do: a
# Streamlit url_path belongs to exactly one page. The cost is that an
# existing /themes bookmark lands on the Themes index instead of the
# Theses list — the closest page there is, one nav click from where it
# used to go, and the one visible place the word "Themes" now points.
# Every in-code reference goes through get_page("themes") and is
# unaffected by the path move; nothing in the app hardcodes either URL
# except src/ui/theme.py's path list, updated alongside this.
_URL_PATHS = {
    "dashboard": "dashboard",
    "radar_inbox": "radar-inbox",
    "daily_news": "daily-news",
    "companies": "companies",
    "theme_index": "themes",
    "coverage": "coverage",
    "themes": "theses",
    "signals": "signals",
    "methodology": "methodology",
    "about": "about",
}

# Navigation-cleanup pass (design/DECISIONS.md): Coverage/Signals/
# Methodology/About stay fully registered routes (direct URL, command
# palette, in-page cross-links) — only visibility="hidden" changes,
# since none of them are linked from any visible sidebar group any more.
_HIDDEN_KEYS = {key for key, _ in HIDDEN_FROM_NAV}

# Navigation-bug repair (design/DECISIONS.md): `st.Page` objects — and the
# `with_chrome(...)` closures wrapped inside them — used to be rebuilt from
# scratch on every single rerun (this whole module re-executes on every
# navigation). Live reproduction confirmed that broke click-driven sidebar
# navigation: after a couple of reruns, `st.page_link` clicks silently
# stopped changing the page (a hard URL reload always still worked, proving
# server-side url_path routing itself was fine — only the client-side
# page-identity tracking that `st.page_link` clicks depend on had gone
# stale). `st.cache_resource` makes each distinct page set a stable,
# singleton set of Python objects reused across reruns instead of fresh
# ones every time — the officially-recommended fix for exactly this class
# of `st.navigation` instability.
@st.cache_resource(show_spinner=False)
def _build_pages() -> dict[str, st.Page]:
    # Two hidden redirect-only routes, neither of them linked from
    # anywhere. Both render nothing and switch straight to Dashboard --
    # see src/ui/pages/root.py and src/ui/pages/home.py.
    #
    # "root" is the one page carrying default=True, and it exists
    # precisely so that Dashboard does not have to. Streamlit's
    # Page.url_path returns "" for whichever page is the default, and an
    # empty url_path costs that page its route (no /dashboard) and turns
    # every st.page_link aimed at it into href="" -- an inert link that
    # resolves to whatever page the reader is already on. Dashboard held
    # default=True briefly and paid exactly that: a "Page not found"
    # toast on /dashboard, plus a dead sidebar item and wordmark. So the
    # empty url_path belongs to a page nothing links to. url_path="" is
    # legal here only because this page is the default; Streamlit rejects
    # it on any other page.
    #
    # "home" is the older compatibility route, kept so an existing /home
    # bookmark redirects instead of 404ing.
    pages = {
        "root": st.Page(
            with_chrome(root.render, "dashboard"),
            title="Root", url_path="", default=True, visibility="hidden",
        ),
        "home": st.Page(
            with_chrome(home.render, "home", show_sidebar=False),
            title="Home", url_path="home", visibility="hidden",
        ),
    }
    for key, _label in PRIMARY_NAV + SYSTEM_NAV + HIDDEN_FROM_NAV:
        pages[key] = st.Page(
            with_chrome(_RENDER_FNS[key], key),
            title=_label,
            url_path=_URL_PATHS.get(key),
            visibility="hidden" if key in _HIDDEN_KEYS else "visible",
        )
    # Disclaimer is no longer a primary sidebar item, but stays a real
    # reachable route via Methodology's cross-link and the page footer.
    pages["disclaimer"] = st.Page(
        with_chrome(disclaimer.render, "disclaimer"), title="Disclaimer", url_path="disclaimer", visibility="hidden",
    )
    # Daily News admin/status (Slice 1) — same hidden-but-reachable pattern
    # as disclaimer above: not linked in the sidebar, reachable only by
    # direct URL, for controlled pilot verification. Also gated a second
    # way by settings.daily_news_admin_enabled (checked inside the page
    # itself, default disabled — reader-facing data-integrity pass).
    pages["daily_news_admin"] = st.Page(
        with_chrome(daily_news_admin.render, "daily_news_admin"),
        title="Daily News — Admin", url_path="daily-news-admin", visibility="hidden",
    )
    # Research Cases (Phase 4, Step 3C) — same hidden-but-reachable
    # pattern as disclaimer/daily_news_admin above: not linked in the
    # sidebar or any nav group, reachable only by direct URL, for
    # invited-tester review of manually curated research cases. Also
    # gated a second way by settings.research_cases_enabled (default
    # disabled — reader-facing data-integrity pass).
    pages["research_cases"] = st.Page(
        with_chrome(research_cases.render, "research_cases"),
        title="Research Cases", url_path="research-cases", visibility="hidden",
    )
    # Constraint Research Workspace (Citrini-style Theme research
    # workspace vertical slice, design/DECISIONS.md) — same hidden-but-
    # reachable pattern as disclaimer/daily_news_admin/research_cases
    # above: never linked in the sidebar, any nav group, or the command
    # palette. Internal-only; also gated a second way by
    # settings.theme_workspace_enabled (checked inside the page itself,
    # default disabled).
    pages["theme_workspace"] = st.Page(
        with_chrome(theme_workspace.render, "theme_workspace"),
        title="Constraint Research Workspace", url_path="theme-workspace", visibility="hidden",
    )
    # Company Discovery — Phase 2 admin/status (design/DECISIONS.md) —
    # same hidden-but-reachable pattern as disclaimer/daily_news_admin/
    # research_cases/theme_workspace above: never linked in the sidebar,
    # any nav group, or the command palette. Internal-only, strictly
    # read-only (no promotion action exists in Phase 2); also gated a
    # second way by settings.company_discovery_admin_enabled (checked
    # inside the page itself, default disabled).
    pages["company_discovery_admin"] = st.Page(
        with_chrome(company_discovery_admin.render, "company_discovery_admin"),
        title="Company Discovery — Admin", url_path="company-discovery-admin", visibility="hidden",
    )
    # Autonomous Research Agent — Verified Updates (design/AUTONOMOUS_
    # EVIDENCE_FIRST_RESEARCH_AGENT_DESIGN_2026_09_17.md, §9.2). The
    # public surface for AUTO_PUBLISHED VerifiedUpdate records — a
    # separate, narrower card than the Signal Board, never a repurposed
    # Signal. Same hidden-but-reachable pattern as the admin pages above
    # (nav placement is deferred per §15), and gated a second way by
    # settings.verified_updates_page_enabled (checked inside the page
    # itself, default disabled). Read-only: the page only ever reads
    # verified_update_store; nothing here imports the agent package.
    pages["verified_updates"] = st.Page(
        with_chrome(verified_updates.render, "verified_updates"),
        title="Verified Updates", url_path="verified-updates", visibility="hidden",
    )
    # Admin Users v1 (design/DECISIONS.md) — same hidden-but-reachable
    # pattern as the admin pages above: `visibility="hidden"` keeps it out
    # of Streamlit's own nav; src/ui/ui.py:render_sidebar() adds the one
    # manual, conditional st.page_link only when is_admin() is true — the
    # page's own authorization check (before any repository access) is
    # the real boundary, not the link's visibility.
    # Agent Review (Agent Observability and Shadow Mode release) — same
    # hidden-but-reachable pattern as the admin pages above, and gated
    # twice inside the page itself: EDGE_AGENT_REVIEW_PAGE_ENABLED
    # (default off) and is_admin(), both checked before any repository is
    # constructed or any row is read. Read-only: the page shows what the
    # agent decided and what it was allowed to do, and exposes no control
    # that changes either. It imports no agent runtime — see
    # tests/test_agent_review_scope_guard.py.
    pages["agent_review"] = st.Page(
        with_chrome(agent_review.render, "agent_review"),
        title="Agent Review", url_path="agent-review", visibility="hidden",
    )
    pages["admin_users"] = st.Page(
        with_chrome(admin_users.render, "admin_users"),
        title="Admin — Users", url_path="admin-users", visibility="hidden",
    )
    # Open-beta feedback (design/DECISIONS.md) — same hidden-but-reachable
    # pattern as the pages above: not in PRIMARY_NAV/SYSTEM_NAV/
    # HIDDEN_FROM_NAV or any sidebar group. Reached only via the small
    # secondary link src/ui/pages/dashboard.py adds, or a direct/deep
    # URL — both still pass through this same mandatory sign-in gate
    # first, since no page is ever reached without it. No second,
    # feature-flag or is_admin() guard of its own: any signed-in user is
    # allowed, per the open-beta access model this file already
    # implements above.
    # Company and Theme detail pages (UI redesign items 3 and 4). Hidden
    # from the rail — they are reached from a company or theme cell in
    # the Feed, Today, the Companies index or the Themes index — and
    # rendered under their index's nav key so the rail keeps
    # "Companies"/"Themes" selected while one is open.
    pages["company"] = st.Page(
        with_chrome(company.render, "companies"),
        title="Company", url_path="company", visibility="hidden",
    )
    pages["theme"] = st.Page(
        with_chrome(theme.render, "theme_index"),
        title="Theme", url_path="theme", visibility="hidden",
    )
    pages["feedback"] = st.Page(
        with_chrome(feedback.render, "feedback"),
        title="Feedback", url_path="feedback", visibility="hidden",
    )
    return pages


# Mandatory Google sign-in gate (design/DECISIONS.md) — runs before
# _build_pages(), any session-state seeding, any repository access, or
# st.navigation, so an unauthenticated visitor never triggers a protected
# data read or sees any page, nav, or dashboard content. Every visitor
# must authenticate; there is no flag that reopens this.
_beta_settings = get_settings()

# Launch speed pass (design/DECISIONS.md 2026-12-19): Today's shared reads
# are kept warm by a background thread (src/ui/today_warmup.py). serve.py
# starts it at boot; this is the fallback for `streamlit run app.py`, a
# no-op after the first run of the process. It reads only shared data,
# never anything about this visitor, so it may run before the gate.
today_warmup.start_from_page_run(_beta_settings)

_beta_is_logged_in = getattr(st.user, "is_logged_in", False)

if not _beta_is_logged_in:
    st.title("Sign in to EevaResearch AI")
    st.write("EevaResearch is available as an open beta.")
    st.write("Sign in with your Google account to explore the platform.")
    st.button("Continue with Google", on_click=st.login, args=("google",))
    st.stop()

_beta_email = st.user.get("email")

# EevaResearch runs as an open beta: EDGE_PRIVATE_BETA_ALLOWED_EMAILS is
# an optional, secondary access-restriction list, empty by default — with
# today's empty allowlist, any authenticated Google account is allowed
# through. evaluate_beta_gate() itself is unchanged (src/ui/beta_gate.py)
# and keeps its own standalone contract — including EMPTY_ALLOWLIST
# meaning "deny" — because that contract is exercised directly by
# tests/test_beta_gate.py. Forcing private_beta_auth_enabled=True for
# just this call routes the decision into evaluate_beta_gate's real
# allowlist-comparison branches (ALLOWED_EMAIL/INVITE_REQUIRED) instead of
# the now-stale AUTH_DISABLED shortcut, and this call site — not the
# shared function — is what treats EMPTY_ALLOWLIST as "allow," per the
# deliberate open-beta product decision that an empty allowlist must
# never lock out an authenticated user. Populating the allowlist remains
# available if access ever needs to be restricted later.
_beta_gate_decision = evaluate_beta_gate(
    dataclasses.replace(_beta_settings, private_beta_auth_enabled=True), email=_beta_email
)
_beta_allowed = _beta_gate_decision.allowed or _beta_gate_decision.reason is BetaGateReason.EMPTY_ALLOWLIST

if not _beta_allowed:
    st.title("Access restricted")
    st.error("This Google account does not have access to EevaResearch AI.")
    st.button("Sign out", on_click=st.logout)
    st.stop()

# Paid professional access, phase 1 — entitlement gate
# (src/logic/account_access.py). DORMANT by default: with
# EDGE_ACCESS_ENFORCEMENT_ENABLED unset, evaluate_account_access()
# returns ENFORCEMENT_DISABLED for everyone and this block changes
# nothing, which is what lets the migration that creates the table
# deploy without locking out every existing open-beta user. Enabling it
# before real accounts have entitlement rows would do exactly that, so
# the order is migrate, backfill, verify, then enable.
#
# Runs AFTER the mandatory sign-in gate and the open-beta allowlist gate
# above — both of those still apply unchanged — and BEFORE any page,
# nav or repository access, so a non-entitled visitor never triggers a
# protected data read.
#
# The repository is constructed here and nowhere else in this file,
# directly rather than via get_repositories()/AppContext, for the same
# reason the user-account hook below does it: no other page should
# connect to a table it does not need. It is read at most once per
# browser session and the decision cached in session state, so this is
# not a query per rerun.
#
# A read failure is NOT silently treated as "no entitlement". Those are
# different facts and the person is told different things: one means
# their request was never received, the other that we could not check.
# Administrators are decided before the store is consulted at all, so
# an entitlement-store outage can never lock the operator out of the
# admin page that repairs it.
if _beta_settings.access_enforcement_enabled:
    _ACCESS_DECISION_KEY = "_account_access_decision"
    _beta_is_admin = (_beta_email or "").strip().lower() in _beta_settings.admin_emails
    if _ACCESS_DECISION_KEY not in st.session_state:
        _entitlement = None
        _entitlement_read_failed = False
        if not _beta_is_admin:
            # Skipped entirely for an administrator: evaluate_account_access
            # decides ADMIN before it looks at any entitlement, so reading
            # the store first would be a query whose result cannot change
            # the answer — and, during an outage, a logged failure for the
            # one person who must still get in.
            try:
                _entitlement = backend_factory.get_account_entitlement_repository(
                    _beta_settings
                ).get_entitlement(_beta_email)
            except Exception:  # noqa: BLE001 — never leak a connection/config error, never fail open
                # Exactly one sanitized line: event type only, never the
                # email, the exception text, the backend or any connection
                # detail. Same discipline as the sign-in hook below.
                print("[app] Account entitlement read failed.")
                _entitlement_read_failed = True
        st.session_state[_ACCESS_DECISION_KEY] = account_access.evaluate_account_access(
            _beta_settings,
            email=_beta_email,
            entitlement=_entitlement,
            now=datetime.now(timezone.utc).isoformat(),
            entitlement_read_failed=_entitlement_read_failed,
        )

    _access_decision = st.session_state[_ACCESS_DECISION_KEY]

    if not _access_decision.allowed:
        access_screens.render_status_message(_access_decision)
        if _access_decision.reason in access_screens.REQUESTABLE_REASONS:
            _already_submitted = st.session_state.get("_access_request_submitted", False)
            _submitted_request = access_screens.render_request_form(
                _beta_email, submitted_already=_already_submitted
            )
            if _submitted_request is not None:
                try:
                    backend_factory.get_account_entitlement_repository(_beta_settings).request_access(
                        email=_beta_email,
                        request=_submitted_request,
                        now=datetime.now(timezone.utc).isoformat(),
                    )
                    st.session_state["_access_request_submitted"] = True
                    # Drop the cached decision so the next rerun reflects
                    # the row that now exists, rather than showing the
                    # form again over a pending request.
                    st.session_state.pop(_ACCESS_DECISION_KEY, None)
                    st.rerun()
                except Exception:  # noqa: BLE001 — never leak a storage error into the UI
                    print("[app] Account access request write failed.")
                    st.error("We could not record that request. Please try again shortly.")
        st.button("Sign out", on_click=st.logout, key="access_denied_sign_out")
        st.stop()


# Admin Users v1 (design/DECISIONS.md) — records this authenticated,
# allowed visitor's sign-in at most once per Streamlit browser session
# (the same one-shot session_state guard pattern used for
# "_user_account_recorded" just below), never on every rerun. Runs only
# after both the mandatory
# sign-in gate and the optional allowlist gate above have already
# passed, and before any protected page/nav content builds. Calls
# backend_factory.get_user_account_repository(...) directly — not via
# get_repositories()/AppContext — so that every other page's ordinary
# get_repositories() call (dashboard, Radar, Daily News, Themes, ...)
# never constructs, connects, or migration-checks a UserAccount
# repository it doesn't need; only this block and
# src/ui/pages/admin_users.py's own is_admin()-gated render() ever do. A
# write failure — including the repository construction itself, e.g. a
# misconfigured sqlite/postgres backend — must never block a legitimate
# user or retry every rerun — the guard flag is set regardless of
# outcome — but must not be completely silent either: exactly one
# sanitized, non-sensitive line identifying only the event type, never
# the email, exception text, backend, or any connection detail.
#
# Launch speed pass (design/DECISIONS.md 2026-12-19): the write runs on a
# background thread, so the first page of a session no longer waits for
# a connection and a write (about 150 ms) that nothing on the page reads.
# Same once-per-session guard, same values (taken here, on the script
# thread), same sanitized failure line.
if not st.session_state.get("_user_account_recorded", False):
    record_sign_in_in_background(
        _beta_settings,
        email=_beta_email,
        display_name=st.user.get("name"),
        now=datetime.now(timezone.utc).isoformat(),
    )
    st.session_state["_user_account_recorded"] = True

# Every request reaches the research app, from the very first one: "/" is
# the hidden root redirect, which renders nothing and switches to
# Dashboard, so the address bar settles on "/dashboard". Dashboard itself
# is an ordinary page and keeps its own url_path -- a page marked
# default=True reports url_path "" and loses both its route and its
# links, which is why the default is root's job and not Dashboard's.
# The per-session first-visit flip that used to show Home once is gone,
# which also makes the cache-stability fix above stronger rather than
# weaker: `_build_pages` now has exactly ONE cache entry instead of two,
# so every rerun in every session reuses the same singleton page set.
pages = _build_pages()
st.session_state["_pages"] = pages

# The unread/last-seen seed (brief §10) is no longer read here for every
# new session (a full signal read, about 200 ms, before any page drew):
# the two pages that show unread state seed it from the signals they
# already hold (src/ui/session_bookkeeping.py, ensure_last_seen_seeded). Launch speed
# pass, design/DECISIONS.md 2026-12-19.
st.session_state.setdefault(READ_IDS_KEY, set())

selected = st.navigation(list(pages.values()), position="hidden")
selected.run()

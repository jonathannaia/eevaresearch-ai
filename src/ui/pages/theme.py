"""Theme — one content-theme tag's page (UI redesign item 4).

One of the five tags on Issuer.themes / EditorialStory.matched_themes
(src/logic/theme_taxonomy.py) — NOT a curated research thesis, which the
Theses page owns. Reached as `theme?slug=<slug>` from every theme cell
in the Feed and Today, from a Company page's theme tags, and from the
Themes index.

There is no mockup for this page; it uses the Feed and Company pages'
vocabulary so it reads as the same product:
  * Latest activity — the Feed's compact table, narrowed to items that
    carry this tag, High and Early by default. Same build_signals_feed()
    selection as the Feed; this page only filters by the tag.
  * Companies — the tracked companies tagged with it, by market, each
    linking to its Company page, with how many items each has in view.
  * Theses — published research theses that name any of those
    companies (an exact name match, as on the Company page).

NO DESCRIPTION. The theme registry YAML describes 13 registry themes,
whose ids do not map one-to-one onto these five tags; borrowing one of
its descriptions would mean inventing that mapping. The page says only
what it can count.
"""
from __future__ import annotations

from collections import Counter
from urllib.parse import quote

import streamlit as st

from src.config.settings import get_settings
from src.logic.theme_taxonomy import companies_for_theme, known_theme_slugs, theme_display_name
from src.models.daily_news_models import NewsMaterialityTier
from src.ui import render_timing
from src.ui.components.empty_state import empty_state
from src.ui.components.feed_rows import (
    REGION_LABELS,
    company_href,
    display_ticker,
    entries_for_buckets,
    feed_table_html,
    region_for,
)
from src.ui.components.primitives import esc, theme_dot_html
from src.ui.ui import get_page

SLUG_QUERY_PARAM = "slug"
_SHOW_BACKGROUND_KEY = "theme-show-background"
_THESES_LIMIT = 5
_REGION_ORDER = ("US", "JP", "KR")


def _back_link() -> None:
    themes_page = get_page("theme_index")
    if themes_page is not None:
        with st.container(key="cta-tertiary-theme-back"):
            st.page_link(themes_page, label="← Themes")


def _tagged(items, slug: str, tier: NewsMaterialityTier):
    from src.ui.components.feed_rows import build_entry

    return tuple((kind, item) for kind, item in items if slug in build_entry(kind, item, tier).themes)


def _activity(settings, slug: str):
    from src.ui.pages.daily_news import _ALL_COMPANIES_OPTION, build_signals_feed

    try:
        with render_timing.data_load():
            feed = build_signals_feed(settings, _ALL_COMPANIES_OPTION)
    except Exception:  # noqa: BLE001 — a Signals-backend problem must not take down the page
        return None
    return {
        NewsMaterialityTier.HIGH_SIGNAL: _tagged(feed.high_signal, slug, NewsMaterialityTier.HIGH_SIGNAL),
        NewsMaterialityTier.WATCHLIST: _tagged(feed.watchlist, slug, NewsMaterialityTier.WATCHLIST),
        NewsMaterialityTier.BACKGROUND: _tagged(feed.background, slug, NewsMaterialityTier.BACKGROUND),
    }


def _company_row_html(issuer, count: int) -> str:
    return (
        '<div class="er-tp-company">'
        f'<a href="{esc(company_href(issuer))}" target="_self" title="{esc(issuer.legal_name)}">{esc(issuer.legal_name)}</a>'
        f'<span class="er-panel-value">{esc(display_ticker(issuer))}' + (f" · {count}" if count else "") + "</span></div>"
    )


def _companies_html(slug: str, counts: Counter) -> str:
    """Companies with items in view first (most items first) — the ones
    a reader came here for — then every tagged company by market, folded
    away: a theme can carry ninety names."""
    companies = companies_for_theme(slug)
    active = sorted((i for i in companies if counts.get(i.issuer_id)), key=lambda i: -counts[i.issuer_id])
    parts = []
    if active:
        parts.append('<div class="er-panel-meta" style="margin-top:var(--space-2);">Active in view</div>')
        parts.append('<div class="er-tp-companies">' + "".join(_company_row_html(i, counts[i.issuer_id]) for i in active) + "</div>")
    by_region: dict[str, list] = {}
    for issuer in companies:
        by_region.setdefault(region_for(issuer) or "Other", []).append(issuer)
    sections = []
    for region in [r for r in _REGION_ORDER if r in by_region] + sorted(set(by_region) - set(_REGION_ORDER)):
        issuers = by_region[region]
        sections.append(
            f'<div class="er-panel-meta" style="margin-top:var(--space-3);">{esc(REGION_LABELS.get(region, region))} · {len(issuers)}</div>'
            '<div class="er-tp-companies">' + "".join(_company_row_html(i, 0) for i in issuers) + "</div>"
        )
    parts.append(
        f'<details class="er-tp-all"><summary>All {len(companies)} companies by market</summary>{"".join(sections)}</details>'
    )
    return "".join(parts)


def _theses_html(settings, slug: str) -> str:
    names = set()
    for issuer in companies_for_theme(slug):
        names |= {n.strip().lower() for n in (issuer.legal_name, issuer.primary_ticker or "", *issuer.aliases) if n}
    try:
        from src.data_access import backend_factory

        repository = backend_factory.get_theme_repository(settings)
        matched = []
        for theme in repository.list_published_themes():
            mentioned = {(item.company or "").strip().lower() for item in repository.evidence_for_theme(theme.id)}
            mentioned |= {(entry.company_name or "").strip().lower() for entry in repository.company_map_for_theme(theme.id)}
            if names & mentioned:
                matched.append(theme)
    except Exception:  # noqa: BLE001 — supplementary panel, never a raw error
        return '<div class="er-panel-note">Theses are temporarily unavailable.</div>'
    if not matched:
        return '<div class="er-panel-note">No published thesis names a company in this theme yet.</div>'
    return "".join(
        f'<div class="er-panel-row"><a href="theses?theme_id={esc(quote(theme.id, safe=""))}" target="_self">{esc(theme.title)}</a></div>'
        for theme in matched[:_THESES_LIMIT]
    )


def render() -> None:
    settings = get_settings()
    slug = st.query_params.get(SLUG_QUERY_PARAM, "").strip()
    if slug not in known_theme_slugs():
        _back_link()
        empty_state("Theme not found", "Browse every theme on the Themes page.")
        return

    _back_link()
    companies = companies_for_theme(slug)
    activity = _activity(settings, slug)
    # A failed read is "unavailable", never 0 (R9, G-H6).
    if activity is None:
        activity_line = "High and Early items unavailable"
    else:
        visible = len(activity[NewsMaterialityTier.HIGH_SIGNAL]) + len(activity[NewsMaterialityTier.WATCHLIST])
        activity_line = f"{visible} High and Early items in the last 7 days"
    st.markdown(
        f'<div class="er-co-head"><span class="er-co-name">{theme_dot_html(slug)}{esc(theme_display_name(slug))}</span></div>',
        unsafe_allow_html=True,
    )
    st.markdown(
        f'<div class="er-page-subtitle">{len(companies)} tracked companies · {activity_line}</div>',
        unsafe_allow_html=True,
    )

    main_col, side_col = st.columns([2.8, 1], gap="large")
    counts: Counter = Counter()
    with main_col:
        st.markdown('<div class="er-panel-title" style="font-size:1.1rem;margin-bottom:0.6rem;">Latest activity</div>', unsafe_allow_html=True)
        if activity is None:
            empty_state("Activity is temporarily unavailable.")
        else:
            show_background = st.toggle("Include Background", key=_SHOW_BACKGROUND_KEY)
            tiers = [NewsMaterialityTier.HIGH_SIGNAL, NewsMaterialityTier.WATCHLIST]
            if show_background:
                tiers.append(NewsMaterialityTier.BACKGROUND)
            entries = entries_for_buckets([(tier, activity[tier]) for tier in tiers])
            for entry in entries:
                if entry.issuer is not None:
                    counts[entry.issuer.issuer_id] += 1
            if entries:
                st.markdown(feed_table_html(entries, show_theme=False), unsafe_allow_html=True)
            else:
                empty_state(
                    f"Nothing tagged {theme_display_name(slug)} in the last 7 days",
                    "Filings and news about these companies appear here as the scanners find them.",
                )
    with side_col:
        st.markdown(
            '<div class="er-panel"><div class="er-panel-head"><span class="er-panel-title">Companies</span>'
            f'<span class="er-panel-meta">{len(companies)} tracked</span></div>{_companies_html(slug, counts)}</div>',
            unsafe_allow_html=True,
        )
        st.markdown(
            '<div class="er-panel"><div class="er-panel-head"><span class="er-panel-title">Theses</span></div>'
            f"{_theses_html(settings, slug)}</div>",
            unsafe_allow_html=True,
        )

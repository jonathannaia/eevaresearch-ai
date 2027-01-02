"""Company — one tracked issuer's page (UI redesign item 3,
design/ui-redesign/company-nvidia.html).

Reached from every company cell in the Feed, Today and Theme pages and
from the Companies index, as `company?issuer=<issuer_id>`. The issuer
comes from the seed registry only — an unknown or discovery-stub id
gets a plain "not tracked" state, never a page that implies coverage.

WHAT IS ON IT, AND WHERE EACH PART COMES FROM
  * Header — the registry: legal name, native name underneath (only
    when the registry holds one), ticker · exchange, theme tags, venue.
  * Timeline — build_signals_feed(settings, legal_name): exactly the
    items the Feed shows when this company is selected there, all three
    tiers, newest first, with the same per-lane freshness and stale-feed
    fallback rules. Nothing here re-tiers or re-filters.
  * Recent filings — the filing rows of that same timeline.
  * Theses — published research theses whose own evidence or company
    map names this company (exact name, ticker or registered alias).
  * Source status — measured scan coverage for this issuer, per lane;
    unavailable rather than guessed when it cannot be read.

WHAT IS DELIBERATELY NOT ON IT. The mockup's "On watchlist" and "Email
alerts" controls belong to the watchlist + alerts tracker item, which
does not exist yet; its supply-chain panel needs the evidence-backed
relationship data, which is not on main. A control that did nothing, or
a panel of relationships nobody has verified, would be worse than none.
"""
from __future__ import annotations

from urllib.parse import quote

import streamlit as st

from src.config.issuer_registry import source_name_for_seed_issuer
from src.config.settings import get_settings
from src.logic import customer_coverage
from src.logic.theme_taxonomy import theme_display_name
from src.models.issuer import Issuer
from src.ui import render_timing
from src.ui.components import coverage_health
from src.ui.components.empty_state import empty_state
from src.ui.components.feed_rows import (
    KIND_FILING,
    KIND_LABELS,
    display_ticker,
    entries_for_buckets,
    issuer_for_id,
    short_date,
    theme_href,
    timeline_html,
)
from src.ui.components.primitives import cjk_html, esc, venue_badge_html
from src.ui.components.skeletons import loading_slot
from src.ui.ui import get_page, is_admin

ISSUER_QUERY_PARAM = "issuer"

_FILTER_ALL = "All"
_FILTER_FILINGS = "Filings"
_FILTER_NEWS = "News"
_TIMELINE_FILTERS = (_FILTER_ALL, _FILTER_FILINGS, _FILTER_NEWS)
_RECENT_FILINGS_LIMIT = 5
_THESES_LIMIT = 4

#: EDGAR's own company browse page accepts a ticker in its CIK field,
#: so every EDGAR issuer gets a link without a resolved CIK.
_EDGAR_BROWSE = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&type=&dateb=&owner=include&count=40&CIK="


def _back_link() -> None:
    companies_page = get_page("companies")
    if companies_page is not None:
        with st.container(key="cta-tertiary-company-back"):
            st.page_link(companies_page, label="← Companies")


def _not_tracked(issuer_id: str) -> None:
    _back_link()
    empty_state(
        "Company not found",
        "This link does not match a tracked company. Browse the full list on the Companies page."
        if issuer_id else "No company was named in this link.",
    )


def _header_html(issuer: Issuer) -> str:
    venue = source_name_for_seed_issuer(issuer)
    ticker = display_ticker(issuer)
    exchange = issuer.primary_exchange or ""
    ticker_line = " · ".join(part for part in (ticker if ticker != issuer.legal_name else "", exchange) if part)
    native = f'<div class="er-co-native">{cjk_html(issuer.native_name)}</div>' if issuer.native_name else ""
    tags = "".join(
        f'<a class="er-pill-link" href="{esc(theme_href(slug))}" target="_self">{esc(theme_display_name(slug))}</a>'
        for slug in issuer.themes
    )
    identifiers = " · ".join(f"{esc(source)} {esc(value)}" for source, value in sorted(issuer.identifiers.items()))
    ids = f'<span class="er-co-ids">{identifiers}</span>' if identifiers else ""
    return (
        '<div class="er-co-head">'
        f'<span class="er-co-name">{esc(issuer.legal_name)}</span>'
        f'<span class="er-co-ticker">{esc(ticker_line)}</span></div>'
        f"{native}"
        f'<div class="er-co-tags">{tags}{venue_badge_html(venue)}{ids}</div>'
    )


def _timeline_entries(settings, issuer: Issuer):
    from src.ui.pages.daily_news import build_signals_feed

    try:
        with render_timing.data_load():
            feed = build_signals_feed(settings, issuer.legal_name)
    except Exception:  # noqa: BLE001 — a Signals-backend problem must not take down the page
        return None
    from src.models.daily_news_models import NewsMaterialityTier

    buckets = [
        (NewsMaterialityTier.HIGH_SIGNAL, feed.high_signal),
        (NewsMaterialityTier.WATCHLIST, feed.watchlist),
        (NewsMaterialityTier.BACKGROUND, feed.background),
    ]
    return entries_for_buckets(buckets, historical_releases=feed.issuer_items_are_historical)


def _render_timeline(entries, issuer: Issuer) -> None:
    head_col, filter_col = st.columns([3, 1.25], vertical_alignment="center")
    with head_col:
        st.markdown('<div class="er-panel-title" style="font-size:1.1rem;">Timeline</div>', unsafe_allow_html=True)
    with filter_col:
        choice = st.segmented_control(
            "Timeline filter", options=list(_TIMELINE_FILTERS), default=_FILTER_ALL,
            key="company-timeline-filter", label_visibility="collapsed",
        ) or _FILTER_ALL

    if entries is None:
        empty_state("The timeline is temporarily unavailable.")
        return
    if choice == _FILTER_FILINGS:
        shown = [entry for entry in entries if entry.kind == KIND_FILING]
    elif choice == _FILTER_NEWS:
        shown = [entry for entry in entries if entry.kind != KIND_FILING]
    else:
        shown = entries
    if not shown:
        empty_state(
            "Nothing in the last 7 days" if choice == _FILTER_ALL else f"No {choice.lower()} in the last 7 days",
            "Filings and news for this company appear here as the scanners find them.",
        )
        return
    st.markdown(timeline_html(shown, issuer_id=issuer.issuer_id), unsafe_allow_html=True)


def _recent_filings_html(entries, issuer: Issuer) -> str:
    """entries is None when the timeline read failed: that is
    "unavailable", never "no filings" (R9, G-H6)."""
    if entries is None:
        rows = '<div class="er-panel-note">Recent filings are temporarily unavailable.</div>'
    else:
        filings = [entry for entry in entries if entry.kind == KIND_FILING][:_RECENT_FILINGS_LIMIT]
        rows = "".join(
            f'<div class="er-panel-row"><a href="{esc(entry.url)}" target="_blank" rel="noopener noreferrer">'
            f"{esc(entry.source_label)}</a><span class=\"er-panel-value\">{esc(short_date(entry.day))}</span></div>"
            for entry in filings
        ) or '<div class="er-panel-note">No filings in the last 7 days.</div>'
    venue = source_name_for_seed_issuer(issuer)
    link = ""
    if venue == "SEC EDGAR" and issuer.primary_ticker:
        link = (
            f'<div class="er-panel-note"><a href="{esc(_EDGAR_BROWSE + quote(issuer.primary_ticker))}" '
            'target="_blank" rel="noopener noreferrer">All filings on EDGAR ↗</a></div>'
        )
    return f'<div class="er-panel"><div class="er-panel-head"><span class="er-panel-title">Recent filings</span></div>{rows}{link}</div>'


def _names_for(issuer: Issuer) -> set[str]:
    names = {issuer.legal_name, issuer.primary_ticker or "", issuer.native_name or "", *issuer.aliases}
    return {name.strip().lower() for name in names if name and name.strip()}


def _theses_for(settings, issuer: Issuer):
    """Published theses whose own evidence or company map names this
    company. Exact (case-insensitive) match on the registry's names for
    it — never a substring, so "Coherent" cannot claim "Coherent Corp"'s
    thesis. None when theses cannot be read."""
    try:
        from src.data_access import backend_factory

        repository = backend_factory.get_theme_repository(settings)
        themes = repository.list_published_themes()
        names = _names_for(issuer)
        matched = []
        for theme in themes:
            evidence = repository.evidence_for_theme(theme.id)
            company_map = repository.company_map_for_theme(theme.id)
            mentioned = {(item.company or "").strip().lower() for item in evidence}
            mentioned |= {(entry.company_name or "").strip().lower() for entry in company_map}
            if names & mentioned:
                matched.append(theme)
        return matched
    except Exception:  # noqa: BLE001 — supplementary panel, never a raw error
        return None


def _theses_html(theses, issuer: Issuer) -> str:
    if theses is None:
        body = '<div class="er-panel-note">Theses are temporarily unavailable.</div>'
    elif not theses:
        body = f'<div class="er-panel-note">No published thesis includes {esc(issuer.legal_name)} yet.</div>'
    else:
        body = "".join(
            f'<div class="er-panel-row"><a href="theses?theme_id={esc(quote(theme.id, safe=""))}" target="_self">'
            f"{esc(theme.title)}</a></div>"
            for theme in theses[:_THESES_LIMIT]
        )
    return f'<div class="er-panel"><div class="er-panel-head"><span class="er-panel-title">Theses</span></div>{body}</div>'


def _customer_source_status_body(issuer: Issuer, rows) -> str:
    """What a non-admin sees (2027-01-01): the Coverage page's customer
    wording from the same helpers (customer_coverage, coverage_health.
    last_scan_text). "Live" plus the last successful scan, or "Being
    added" alone; never a coverage state, blocking reason or consent note."""
    status = customer_coverage.company_source_status(issuer, rows)
    if status is None:
        return '<div class="er-panel-note">Measured scan status is not available here.</div>'
    tone = "er-panel-value-good" if status.status == customer_coverage.LIVE else "er-panel-value-warn"
    row = (
        f'<div class="er-panel-row"><span>{esc(status.source)}</span>'
        f'<span class="er-panel-value {tone}">{esc(status.status)}</span></div>'
    )
    if status.status == customer_coverage.BEING_ADDED:
        # "Being added" is the whole answer: no last-scan line (2027-01-01).
        return row
    return row + f'<div class="er-panel-note">Last successful scan: {esc(coverage_health.last_scan_text(status.scan))}</div>'


def _source_status_html(settings, issuer: Issuer) -> str:
    rows = coverage_health.load_rows(settings)
    if rows is None:
        body = '<div class="er-panel-note">Measured scan status is not available here.</div>'
    elif not is_admin(settings):
        body = _customer_source_status_body(issuer, rows)
    else:
        statuses = coverage_health.instrument_status(rows, issuer.issuer_id, settings)
        if not statuses:
            body = '<div class="er-panel-note">This company has not been scanned yet.</div>'
        else:
            body = "".join(
                f'<div class="er-panel-row"><span>{esc(status.label)}</span>'
                f'<span class="er-panel-value {"er-panel-value-good" if coverage_health.is_healthy(status.state) else "er-panel-value-warn"}">'
                f"{esc('Live' if coverage_health.is_healthy(status.state) else status.state)} · "
                f"{esc(coverage_health.relative_age(status.last_success_at))}</span></div>"
                for status in statuses
            )
    return f'<div class="er-panel"><div class="er-panel-head"><span class="er-panel-title">Source status</span></div>{body}</div>'


def render() -> None:
    settings = get_settings()
    issuer_id = st.query_params.get(ISSUER_QUERY_PARAM, "").strip()
    issuer = issuer_for_id(issuer_id)
    if issuer is None:
        _not_tracked(issuer_id)
        return

    _back_link()
    st.markdown(_header_html(issuer), unsafe_allow_html=True)

    # Paint first (dashboard speed pass): the company header draws from
    # the static registry at once; a quiet placeholder holds the place
    # of the timeline while the feed is read.
    timeline_slot = loading_slot(lines=5)
    entries = _timeline_entries(settings, issuer)
    timeline_slot.empty()
    main_col, side_col = st.columns([2.6, 1], gap="large")
    with main_col:
        _render_timeline(entries, issuer)
    with side_col:
        st.markdown(_recent_filings_html(entries, issuer), unsafe_allow_html=True)
        st.markdown(_theses_html(_theses_for(settings, issuer), issuer), unsafe_allow_html=True)
        st.markdown(_source_status_html(settings, issuer), unsafe_allow_html=True)

    st.markdown(
        f'<div class="er-panel-note" style="margin-top:var(--space-5);">{esc(KIND_LABELS[KIND_FILING])}s, '
        "company releases and qualified news from the last 7 days. "
        "Every item links to its original source.</div>",
        unsafe_allow_html=True,
    )

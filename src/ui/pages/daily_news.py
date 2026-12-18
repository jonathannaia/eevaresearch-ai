"""Signals (renamed from "Daily News", product-naming separation, design/
DECISIONS.md — user-facing label only; internal route key/url_path stay
"daily_news"/"daily-news") — an independent, autonomous discovery
surface, entirely separate from Radar Inbox (see design/DECISIONS.md for
the product clarification this follows). Not to be confused with "Radar
Signals" (src/ui/pages/signals.py), the renamed, unrelated, Radar-
filing-derived concept this page's name previously collided with. Reads
NewsStory records via
src.data_access.daily_news.daily_news_backend.get_daily_news_repository()
(JSON by default, unless EDGE_DB_BACKEND selects sqlite/postgres — see
the Daily News durability workstream) and EditorialStory records via
src.ui.components.editorial_coverage.get_visible_editorial_stories() —
never CandidateSignal/FilingEvent or any Radar-owned file.

Unified feed presentation (design/DECISIONS.md): issuer and editorial
stories render as one reverse-chronological feed, newest published_at
first, each card carrying a compact "Company news"/"Market news" label
so provenance stays visible without a separate large section heading.
This is a presentation-only merge — the two repositories, their own
matching/freshness/cap/dedup rules, and their own persisted data stay
completely separate and untouched; _merge_feed_items() below only ever
combines two already-independently-filtered lists in memory, at render
time, for display order.

Cross-lane grouping (src/logic/daily_news_grouping.py) is layered on top
of that merge, and is presentation-only in the same sense. An issuer
release and an editorial write-up of the SAME announcement occupy one
feed slot instead of two, with both publishers, both source links, both
timestamps and both excerpts preserved on the card. Grouping happens
after the tier partition, within one tier bucket, so a grouped card can
never surface a member the active tier filter excluded; it moves no item
between tiers and changes no item count. See that module for the full
matching and ranking contracts.

The issuer card shows exactly six fields, per the approved scope:
company name; publisher; a visible source-type label (design/
DECISIONS.md, source-attribution pass — see _SOURCE_CLASS_LABELS below)
resolved from the story's own already-typed NewsSourceReference.
source_class, never inferred or guessed; local publication time;
headline; a short Eeva-authored summary (or nothing, for an original-
language story — see below); and a direct "Read original source" link.
Every story produced by this pipeline today is still
SourceClass.OFFICIAL_COMPANY (see daily_news_pipeline.py — no non-
official source is wired in by this pass), so the source-type label
reads "Official company source" on every currently-real card; the label
itself is what keeps this honest once/if that ever changes. Deliberately
still excluded from this page: ranking/dedup data, internal status,
technical failures, and any Radar terminology — that detail lives only
in daily_news_admin.py.

One deliberate exception, added by the reader-facing truthfulness pass:
a single muted ingestion-status line (src.ui.components.
daily_news_status), because an empty feed and stopped ingestion were
previously indistinguishable to a reader. It states only whether what
they are looking at is current, partly updated, failed, stale, or
unknown — never a failure code, per-feed name, item count, HTTP status,
or any other operator detail, so the exclusion above otherwise stands.
It changes no ingestion, admission, ranking, or publication behavior: it
reads already-persisted worker status and renders one sentence.

The public page shows only issuer stories published within a rolling,
inclusive 7*24-hour window (compared in UTC; naive timestamps treated as
UTC, matching src.logic.formatting.days_ago()'s own convention) in the
default "All companies" view. Older stories stay in the underlying store
untouched; this page only ever hides them, never deletes anything.
Editorial stories (filings included) apply their own selection
(editorial_pipeline.select_visible_editorial_stories(), Signals selection
fix, design/DECISIONS.md 2026-12-18): High and Early for the same 7 days
with no per-source or total cap; Background for 72 hours with the
per-source and total caps, which may only ever drop Background. See
_merge_feed_items() for how the two independently-filtered lists are
combined, and src/logic/signal_events.py for how they become one card
per event (display only).

Company selector and universe (system-wide company-matched-news fix,
design/DECISIONS.md): the selector lists every company in the Daily News
company universe (company_aliases.daily_news_company_names() — every
active tracked company plus every Daily-News-provenance
issuer_registry.DISCOVERY_STUBS company not already tracked), not only
companies with an existing persisted issuer story. Most tracked
companies have no official IR/newsroom feed at all and depend entirely
on qualified editorial matching for any coverage; hiding them from the
selector would make them permanently unreachable regardless of how good
that matching is. This universe is automatically inclusive of any future
company added via either supported mechanism — no per-company code
change is ever required here.

When a specific company is selected: issuer stories are those whose
company_name matches; editorial stories are queried fresh from the FULL
persisted editorial store via
editorial_coverage.get_editorial_stories_for_company() — never from
visible_editorial, the "All companies" view's own cross-company
Background-capped list — so a story correctly matched to this company
but ranked outside that shared list by other companies'/themes' newer
coverage still appears here. Same windows and Background per-source cap
as the "All companies" editorial list; no cross-company total cap, since
that cap exists only to bound the shared list's own length. A
theme-only editorial story with no matched company is only ever visible
in the default "All companies" view.

Per-company stale-feed fallback (design/DECISIONS.md): the default "All
companies" view stays strictly limited to the 7-day window for issuer
stories — it never shows an older issuer story. But selecting one
specific company whose own persisted issuer stories are all older than 7
days (e.g. right after a previously-broken feed's first successful
ingestion) no longer shows an empty state indistinguishable from "this
company has never published anything" — it shows that company's own
latest available official stories instead, each still carrying its
real, publisher-provided `published_at` date (never `created_at`/
`retrieved_at`/discovery time) and an explicit, unmistakable
"Historical" label on every such card (system-wide company-matched-news
fix, requirement 6 — see _render_card()'s own `is_historical` handling).
The page-level "no official updates" notice is shown only when there is
also no fresh qualified editorial coverage to display alongside it
(requirement 5) — a quiet official IR feed is never allowed to imply
"no company news" when real, current editorial coverage exists. This
fallback is issuer-only: it is never triggered or satisfied by editorial
stories, and activating it never waives editorial stories' own
independent freshness windows. A company with zero persisted
PUBLISHED issuer stories and zero qualified editorial stories still gets
the original, true, honest empty state — reachable now for any company
in the universe, not only ones that already have a persisted issuer
story.
"""
from __future__ import annotations

import html
from dataclasses import dataclass
from datetime import datetime, timezone

import streamlit as st

from src.config.settings import Settings, get_settings
from src.data_access.daily_news import daily_news_backend, daily_news_pipeline, editorial_pipeline
from src.data_access.daily_news.company_aliases import daily_news_company_names
from src.data_access.translation import translation_service
from src.data_access.translation.deepl_provider import DeepLProvider
from src.logic import evidence_labels
from src.logic.evidence_labels import SOURCE_MACHINE_TRANSLATION_LABEL
from src.logic.daily_news_freshness import empty_feed_explanation
from src.logic.daily_news_grouping import FeedSlot, group_feed_slots
from src.logic.signal_events import SignalEvent, date_only, events_of_tier, group_signal_events
from src.logic.theme_taxonomy import known_theme_slugs, theme_display_name
from src.logic.formatting import fmt_datetime_local, fmt_day_label, fmt_time_local, local_date, today_local
from src.ui.components.tier_labels import tier_display_label
from src.models.daily_news_models import EditorialStory, NewsMaterialityTier, NewsStory, NewsStoryStatus, SourceClass
from src.models.published_date import published_instant
from src.ui import render_timing, story_reads
from src.ui.components.editorial_coverage import (
    get_editorial_stories_for_company,
    get_visible_editorial_stories,
    render_editorial_card,
)
from src.ui.components.daily_news_status import render_ingestion_status
from src.ui.components.empty_state import empty_state
from src.ui.components.feed_rows import (
    FeedEntry,
    build_entry,
    entries_for_buckets,
    entries_for_events,
    feed_table_html,
    issuer_for_name,
    region_for,
)
from src.ui.components.primitives import chip_html, cjk_html, esc, page_header
from src.ui.components.section import section_header
from src.ui.components.skeletons import loading_slot

_FRESHNESS_WINDOW_DAYS = 7
_ALL_COMPANIES_OPTION = "All companies"

# Source-attribution pass (design/DECISIONS.md): exact, approved
# user-facing labels for each existing SourceClass value — no new
# category invented, no wording beyond what was explicitly approved.
_SOURCE_CLASS_LABELS: dict[SourceClass, str] = {
    SourceClass.OFFICIAL_COMPANY: "Official company source",
    SourceClass.REGULATORY_FILING: "Regulatory filing",
    SourceClass.PRESS_RELEASE_WIRE: "Press-release wire",
    SourceClass.INDEPENDENT_JOURNALISM: "Independent journalism",
}
# UI redesign item 2 (design/ui-redesign/feed.html): the page is "Feed",
# and its one fixed subtitle says what it is. Still one fixed sentence
# regardless of source mix — each row's own source column carries that.
_PAGE_TITLE = "Feed"
_SUBTITLE = "Filings and news in one list, ranked by what changed."

# Signals materiality classification (design/DECISIONS.md) — tier-based
# presentation. Reuses the existing er-status-tag/er-tag-* badge system;
# tier badges use the status classes (er-tag-high-signal / -watchlist),
# never the evidence-direction ones Research Theses reserves.
_TIER_BADGE_CLASS: dict[NewsMaterialityTier, str] = {
    NewsMaterialityTier.HIGH_SIGNAL: "er-tag-high-signal",
    NewsMaterialityTier.WATCHLIST: "er-tag-watchlist",
    NewsMaterialityTier.BACKGROUND: "er-tag-neutral",
}
_NO_HIGH_SIGNAL_EMPTY_STATE = "No High Signals match the current filters."
_NO_WATCHLIST_EMPTY_STATE = "No Early items match the current filters."
_NO_ITEMS_EMPTY_STATE = "Nothing matches the current filters."

# Tier selection (UI redesign item 2). The `tier` query parameter is
# still the single source of truth, and it is still the URL's own
# vocabulary rather than NewsMaterialityTier.value. What changed is that
# it now names a SET of tiers, comma-separated in a fixed canonical
# order: the mockup opens with High and Early both on, in one list, and
# Background off. A single value — every link that existed before this
# change — still means exactly that one tier.
#
# Background stays opt-in: it is never part of the default and is shown
# only when the reader turns its pill on, which is the same "explicit
# control, never by default" rule the old in-Watchlist expander enforced.
_TIER_QUERY_PARAM = "tier"
_HIGH_SIGNALS_QUERY_VALUE = "high_signal"
_WATCHLIST_QUERY_VALUE = "watchlist"
_BACKGROUND_QUERY_VALUE = "background"
_VALID_TIER_QUERY_VALUES = (_HIGH_SIGNALS_QUERY_VALUE, _WATCHLIST_QUERY_VALUE, _BACKGROUND_QUERY_VALUE)
_DEFAULT_TIERS: tuple[str, ...] = (_HIGH_SIGNALS_QUERY_VALUE, _WATCHLIST_QUERY_VALUE)
_DEFAULT_TIER_QUERY_VALUE = ",".join(_DEFAULT_TIERS)
_TIER_BY_QUERY_VALUE: dict[str, NewsMaterialityTier] = {
    _HIGH_SIGNALS_QUERY_VALUE: NewsMaterialityTier.HIGH_SIGNAL,
    _WATCHLIST_QUERY_VALUE: NewsMaterialityTier.WATCHLIST,
    _BACKGROUND_QUERY_VALUE: NewsMaterialityTier.BACKGROUND,
}
#: Section headings in the Cards view, one per selected tier.
_CARD_SECTION_LABELS: dict[NewsMaterialityTier, str] = {
    NewsMaterialityTier.HIGH_SIGNAL: "High Signals",
    NewsMaterialityTier.WATCHLIST: "Early",
    NewsMaterialityTier.BACKGROUND: "Background",
}
_TIER_PILL_LABELS: dict[str, str] = {
    _HIGH_SIGNALS_QUERY_VALUE: "High", _WATCHLIST_QUERY_VALUE: "Early", _BACKGROUND_QUERY_VALUE: "Background",
}

# Compact (the mockup's table) or Cards (the full per-item card this
# page has always drawn — translation control, historical label and all).
_VIEW_QUERY_PARAM = "view"
_VIEW_COMPACT = "compact"
_VIEW_CARDS = "cards"
_VIEW_LABELS: dict[str, str] = {_VIEW_COMPACT: "Compact", _VIEW_CARDS: "Cards"}
_VIEW_BY_LABEL: dict[str, str] = {label: value for value, label in _VIEW_LABELS.items()}

# Source / theme / region filters. Each narrows what the tier selection
# already admitted; none of them can surface an item the feed's own
# rules excluded.
_ALL_FILTER = "all"
_SOURCE_FILTERS: dict[str, str] = {
    _ALL_FILTER: "Source: All", "filing": "Filings", "release": "Company releases", "news": "News",
}
_REGION_FILTERS: dict[str, str] = {
    _ALL_FILTER: "Region: US · KR · JP", "US": "United States", "KR": "South Korea", "JP": "Japan",
}


def _canonical_tiers(values) -> tuple[str, ...]:
    chosen = {value for value in values if value in _VALID_TIER_QUERY_VALUES}
    return tuple(value for value in _VALID_TIER_QUERY_VALUES if value in chosen)


def _resolve_active_tier_view() -> tuple[str, ...]:
    """Reads, validates, and (only when necessary) normalizes the
    canonical `tier` query parameter — the single source of truth for
    which tiers are listed. Unknown values are dropped; a missing or
    entirely-invalid value falls back to the default (High + Early).
    The URL is rewritten only when its raw value differs from the
    canonical spelling, so the very next rerun reads it back unchanged
    and never loops. Every OTHER query parameter is left untouched."""
    raw = st.query_params.get(_TIER_QUERY_PARAM, "").strip()
    tiers = _canonical_tiers(part.strip() for part in raw.split(","))
    if not tiers:
        tiers = _DEFAULT_TIERS
    canonical = ",".join(tiers)
    if raw != canonical:
        st.query_params[_TIER_QUERY_PARAM] = canonical
    return tiers


def _handle_tier_pills_change(widget_key: str) -> None:
    """Writes the pills' new selection back to the URL. Deselecting
    every pill returns to the default rather than to an empty feed."""
    tiers = _canonical_tiers(st.session_state.get(widget_key) or ()) or _DEFAULT_TIERS
    canonical = ",".join(tiers)
    if st.query_params.get(_TIER_QUERY_PARAM, "") != canonical:
        st.query_params[_TIER_QUERY_PARAM] = canonical


def _render_tier_pills(active_tiers: tuple[str, ...], counts: dict[str, int] | None) -> None:
    """Keyed off the resolved selection itself, like the control it
    replaces, so a URL edited by hand always wins over a stale widget.
    `counts` are cards (events); None (a partial feed) shows no counts."""
    widget_key = f"feed-tier-pills-{'-'.join(active_tiers)}"
    st.pills(
        "Tier", options=list(_VALID_TIER_QUERY_VALUES), selection_mode="multi",
        default=list(active_tiers),
        format_func=lambda value: (
            f"{_TIER_PILL_LABELS[value]} · {counts[value]}" if value != _BACKGROUND_QUERY_VALUE and counts is not None
            else _TIER_PILL_LABELS[value]
        ),
        key=widget_key, on_change=_handle_tier_pills_change, args=(widget_key,),
        label_visibility="collapsed",
    )


def _resolve_view() -> str:
    raw = st.query_params.get(_VIEW_QUERY_PARAM, "").strip()
    return raw if raw in _VIEW_LABELS else _VIEW_COMPACT


def _handle_view_change(widget_key: str) -> None:
    value = _VIEW_BY_LABEL.get(st.session_state.get(widget_key) or "", _VIEW_COMPACT)
    if value == _VIEW_COMPACT:
        if _VIEW_QUERY_PARAM in st.query_params:
            del st.query_params[_VIEW_QUERY_PARAM]
    else:
        st.query_params[_VIEW_QUERY_PARAM] = value


def _render_view_switch(active_view: str) -> None:
    widget_key = f"feed-view-switch-{active_view}"
    st.segmented_control(
        "View", options=list(_VIEW_LABELS.values()), default=_VIEW_LABELS[active_view],
        key=widget_key, on_change=_handle_view_change, args=(widget_key,), label_visibility="collapsed",
    )


#: Lane names a reader sees when that lane's read failed (fail closed).
ISSUER_LANE_LABEL = "Company releases"
EDITORIAL_LANE_LABEL = "Filings and news"


@dataclass(frozen=True)
class SignalsFeed:
    """The already-decided, already-ordered Signals feed for one company
    selection. Built by build_signals_feed(); shared with the sidebar
    count badge, the Dashboard's High list and its subtitle, so every
    surface shows the same events.

    `high_signal` / `watchlist` / `background` are the selected ITEMS,
    each under its own stored tier (what theme counts and per-company
    views read). `events` are the CARDS (src/logic/signal_events.py):
    one per event, under the event's tier; Today's High list, its
    subtitle count, the Feed's rows and pill counts, and the sidebar
    badge all read these.

    `unavailable_lanes` names any lane whose read failed (only when the
    caller asked for a partial feed): the other lane's items are then
    NOT complete, and every surface must say so."""
    high_signal: tuple[tuple[str, NewsStory | EditorialStory], ...]
    watchlist: tuple[tuple[str, NewsStory | EditorialStory], ...]
    background: tuple[tuple[str, NewsStory | EditorialStory], ...]
    fallback_notice: str | None
    issuer_items_are_historical: bool
    events: tuple[SignalEvent, ...] = ()
    unavailable_lanes: tuple[str, ...] = ()

    @property
    def high_events(self) -> tuple[SignalEvent, ...]:
        return events_of_tier(self.events, NewsMaterialityTier.HIGH_SIGNAL)

    @property
    def early_events(self) -> tuple[SignalEvent, ...]:
        return events_of_tier(self.events, NewsMaterialityTier.WATCHLIST)

    @property
    def background_events(self) -> tuple[SignalEvent, ...]:
        return events_of_tier(self.events, NewsMaterialityTier.BACKGROUND)

    @property
    def is_complete(self) -> bool:
        return not self.unavailable_lanes


def _region_for_company(name: str) -> str | None:
    return region_for(issuer_for_name(name))


def build_signals_feed(settings: Settings, selected_company: str, *, allow_partial: bool = False) -> SignalsFeed:
    """See _build_signals_feed. Built once per rerun per company (Today
    speed pass): Today's sections and the sidebar's High Signals badge
    share one feed instead of grouping every story twice. Only a complete
    feed is remembered, and a complete feed is the same whether or not
    the caller allowed a partial one, so a lane that failed for one
    caller is read again for the next, exactly as before."""
    from src.ui import rerun_memo, story_reads

    def _build() -> SignalsFeed:
        return _build_signals_feed(settings, selected_company, allow_partial=allow_partial)

    return rerun_memo.get_or_load(
        ("signals_feed", story_reads._identity(settings), selected_company), _build,
        remember=lambda feed: feed.is_complete,
    )


def _build_signals_feed(settings: Settings, selected_company: str, *, allow_partial: bool = False) -> SignalsFeed:
    """Each lane applies its own inclusion rules first (issuer: 7-day
    window + per-company stale-feed fallback; editorial: High and Early
    for 7 days uncapped, Background for 72 hours with the per-source and
    total caps — editorial_pipeline.select_visible_editorial_stories()),
    the two lists are merged via _merge_feed_items(), partitioned by
    _effective_tier(), and grouped into one-card events
    (src/logic/signal_events.py).

    A lane read that fails raises, as before, unless `allow_partial`:
    then the failed lane is named in `unavailable_lanes` and the feed
    holds the other lane only, which callers must present as
    incomplete (fail closed: never the other lane alone as if
    complete)."""
    unavailable: list[str] = []
    try:
        all_stories = _published_stories(settings)
    except Exception:  # noqa: BLE001 — named below, never shown as text
        if not allow_partial:
            raise
        all_stories = None
        unavailable.append(ISSUER_LANE_LABEL)

    fallback_notice: str | None = None
    issuer_items_are_historical = False

    def _editorial(read):
        try:
            return read()
        except Exception:  # noqa: BLE001 — named below, never shown as text
            if not allow_partial:
                raise
            unavailable.append(EDITORIAL_LANE_LABEL)
            return ()

    if selected_company == _ALL_COMPANIES_OPTION:
        issuer_items = _recent_stories(all_stories) if all_stories is not None else []
        editorial_items: list[EditorialStory] | tuple[EditorialStory, ...] = _editorial(
            lambda: get_visible_editorial_stories(settings),
        )
    else:
        company_stories = _stories_for_company(all_stories, selected_company) if all_stories is not None else []
        recent = _recent_stories(company_stories)
        editorial_items = _editorial(lambda: get_editorial_stories_for_company(settings, selected_company))
        if recent:
            issuer_items = recent
        elif company_stories:
            issuer_items = company_stories
            issuer_items_are_historical = True
            if not editorial_items:
                fallback_notice = (
                    f'<div class="er-muted">No {selected_company} official updates were published in the last 7 days. '
                    "Showing the latest available official updates.</div>"
                )
        else:
            issuer_items = []

    merged = _merge_feed_items(issuer_items, editorial_items)

    high_signal_items: list[tuple[str, NewsStory | EditorialStory]] = []
    watchlist_items: list[tuple[str, NewsStory | EditorialStory]] = []
    background_items: list[tuple[str, NewsStory | EditorialStory]] = []
    tiered: list[tuple[str, NewsStory | EditorialStory, NewsMaterialityTier]] = []
    for kind, item in merged:
        tier = _effective_tier(item)
        tiered.append((kind, item, tier))
        if tier == NewsMaterialityTier.HIGH_SIGNAL:
            high_signal_items.append((kind, item))
        elif tier == NewsMaterialityTier.BACKGROUND:
            background_items.append((kind, item))
        else:
            watchlist_items.append((kind, item))
    return SignalsFeed(
        high_signal=tuple(high_signal_items), watchlist=tuple(watchlist_items), background=tuple(background_items),
        fallback_notice=fallback_notice, issuer_items_are_historical=issuer_items_are_historical,
        events=group_signal_events(tiered, _region_for_company),
        unavailable_lanes=tuple(unavailable),
    )


_HIGH_SIGNAL_COUNT_CACHE_TTL_SECONDS = 60


@st.cache_data(ttl=_HIGH_SIGNAL_COUNT_CACHE_TTL_SECONDS, show_spinner=False)
def _high_signal_count_cached(cache_dir: str, backend: str, _settings: Settings) -> int:
    # `_settings` is underscore-prefixed (never hashed — it can carry a DSN);
    # cache_dir/backend are the only cache-identity inputs, mirroring
    # radar_inbox._load_dashboard_snapshot's own convention.
    feed = build_signals_feed(_settings, _ALL_COMPANIES_OPTION, allow_partial=True)
    # A partial feed has no true count: the badge shows nothing.
    return len(feed.high_events) if feed.is_complete else 0


def high_signal_count(settings: Settings) -> int:
    """Count of High Signal EVENTS ("All companies" view): the same cards
    Today's High list, its subtitle and the Feed's High rows show, for
    the sidebar badge. Cached 60s (this runs on every page load
    site-wide); fails closed to 0 (no badge) when either lane's read
    fails, so global chrome never raises and never shows a partial
    count."""
    try:
        return _high_signal_count_cached(str(settings.cache_dir), (settings.db_backend or "json"), settings)
    except Exception:  # noqa: BLE001 — fail closed, see docstring
        return 0


def _effective_tier(item: NewsStory | EditorialStory) -> NewsMaterialityTier:
    """A stored tier always wins. None (persisted before materiality_tier
    existed) is classified at read time with the current rules (Signals
    quality pass, legacy-tier option (a)) — display-only; the stored
    record is never written back to or modified here."""
    if isinstance(item, EditorialStory):
        return editorial_pipeline.effective_editorial_tier(item)
    return daily_news_pipeline.effective_issuer_tier(item)


def _tier_badge_html(tier: NewsMaterialityTier) -> str:
    css_class = _TIER_BADGE_CLASS.get(tier, "er-tag-neutral")
    return f'<span class="er-status-tag {css_class}">{tier_display_label(tier)}</span>'


def _published_stories(settings: Settings) -> list[NewsStory]:
    # Dashboard speed pass: one shared, cached read per rerun, reconciled
    # once per rerun (src/ui/story_reads.py), instead of a full-table load
    # each time this is called.
    # Dashboard/Signals quality fix (design/
    # DASHBOARD_SIGNAL_QUALITY_FIX_DESIGN.md): read-time reconciliation
    # — collapses a cross-language localized-duplicate pair (e.g. an
    # English/French pair for the same company event) down to its one
    # preferred (English/global) card. Every story this excludes stays
    # fully intact in the underlying store; only what this page renders
    # changes. A no-op whenever no such pair exists in `stories`.
    # select_canonical_stories() takes no TranslationProvider — it only
    # ever reads an already-cached translation (translation_service.
    # get_cached_translation), never triggers a live translation request
    # during render; see that function's own docstring.
    canonical = story_reads.canonical_issuer_stories(settings)
    published = [s for s in canonical.values() if s.status == NewsStoryStatus.PUBLISHED]
    return sorted(published, key=lambda s: s.sources[0].published_at if s.sources else "", reverse=True)


def _company_options() -> list[str]:
    """System-wide company-matched-news fix (design/DECISIONS.md): every
    company in the Daily News company universe is selectable — not only
    companies that already happen to have a persisted issuer story.
    Most tracked companies have no official IR/newsroom feed at all and
    depend entirely on qualified editorial matching for any coverage;
    this selector must offer them too, or they can never be viewed
    regardless of how good that matching is. See
    company_aliases.daily_news_company_names()'s own docstring for the
    exact, data-driven universe definition."""
    return [_ALL_COMPANIES_OPTION] + list(daily_news_company_names())


def _stories_for_company(stories: list[NewsStory], company_name: str) -> list[NewsStory]:
    return [s for s in stories if s.company_name == company_name]


def _feed_sort_key(kind: str, item: NewsStory | EditorialStory) -> str:
    if kind == "issuer":
        return item.sources[0].published_at if item.sources else ""
    return item.published_at


def _merge_feed_items(
    issuer_items: list[NewsStory], editorial_items: list[EditorialStory] | tuple[EditorialStory, ...],
) -> list[tuple[str, NewsStory | EditorialStory]]:
    """Presentation-only merge (design/DECISIONS.md, unified Daily News
    feed) — combines two already-independently-filtered lists (issuer's
    own 7-day/fallback rules already applied; editorial's own windows and
    Background caps already applied) into one reverse-chronological list, by
    each item's own type-appropriate published_at field. Never re-derives
    or waives either lane's own freshness/cap decision — this function
    only ever reorders items both lanes already decided to show."""
    tagged: list[tuple[str, NewsStory | EditorialStory]] = (
        [("issuer", s) for s in issuer_items] + [("editorial", s) for s in editorial_items]
    )
    tagged.sort(key=lambda pair: _feed_sort_key(*pair), reverse=True)
    return tagged


def _elapsed_seconds(published_at: str, now: datetime) -> float | None:
    dt = published_instant(published_at)
    return None if dt is None else (now - dt).total_seconds()


def _is_recent(story: NewsStory, now: datetime, window_days: int = _FRESHNESS_WINDOW_DAYS) -> bool:
    """Rolling, inclusive window compared in UTC — a story exactly
    window_days*24 hours old is included; anything older is not. Uses
    exact elapsed seconds rather than formatting.days_ago()'s own
    floor-to-integer-days rounding, which would otherwise let a story
    up to nearly window_days+1 calendar days old slip through."""
    if not story.sources or not story.sources[0].published_at:
        return False
    elapsed = _elapsed_seconds(story.sources[0].published_at, now)
    return elapsed is not None and elapsed <= window_days * 86400


def _recent_stories(stories: list[NewsStory], now: datetime | None = None) -> list[NewsStory]:
    now = now or datetime.now(timezone.utc)
    return [s for s in stories if _is_recent(s, now)]


# Dashboard/Signals quality fix (design/
# DASHBOARD_SIGNAL_QUALITY_FIX_DESIGN.md) — reuses the exact same
# on-demand, cached, click-triggered translate pattern already proven
# end-to-end for Dashboard filing rows (recently_updated.py's own
# _do_translate/_can_translate/session-state convention), extended to
# this page's issuer-lane headline. Kept as this page's own small,
# local copy (French added) rather than importing recently_updated.py's
# private constant — matches this codebase's own established precedent
# of each component keeping its own copy of a small shared helper (see
# that module's own docstring for why).
_LANGUAGE_CODE_BY_ORIGINAL_LANGUAGE: dict[str, str] = {"Korean": "KO", "Japanese": "JA", "French": "FR"}


def _can_translate_headline(original_language: str) -> bool:
    return original_language in _LANGUAGE_CODE_BY_ORIGINAL_LANGUAGE


def _translated_headline_key(story_id: str) -> str:
    return f"signals-translated-headline-{story_id}"


def _translate_failed_key(story_id: str) -> str:
    return f"signals-translate-failed-{story_id}"


def _show_translation_key(story_id: str) -> str:
    return f"signals-show-translation-{story_id}"


def _do_translate_headline(story: NewsStory, settings: Settings) -> None:
    """The one and only place this page ever calls the translation
    provider — inside a button's on_click handler, never on page load.
    Translates ONLY the headline/title text (story.headline) — never
    eeva_summary, never any generated "why it matters" text; a failure
    is recorded as a concise, non-blocking flag, never raised into the
    page."""
    source = story.sources[0]
    provider = DeepLProvider(settings.translation_api_key)
    lang_code = _LANGUAGE_CODE_BY_ORIGINAL_LANGUAGE[source.original_language]
    attempt = translation_service.translate_cached_with_outcome(
        provider, document_id=f"signals-headline:{story.id}", text=story.headline,
        cache_dir=settings.cache_dir, source_lang=lang_code,
    )
    if attempt.translation is not None:
        st.session_state[_translated_headline_key(story.id)] = attempt.translation.translated_text
        st.session_state[_show_translation_key(story.id)] = True
    else:
        st.session_state[_translate_failed_key(story.id)] = True


def _toggle_show_translation(story_id: str) -> None:
    key = _show_translation_key(story_id)
    st.session_state[key] = not st.session_state.get(key, False)


def _render_card(
    story: NewsStory, settings: Settings, is_historical: bool = False, tier: NewsMaterialityTier | None = None,
) -> None:
    """Redesign v2 density for the issuer card — the same six approved
    fields (company; publisher; source-type label; local time; headline;
    summary-or-nothing; "Read original source" link), the same
    "Company news" / tier / "Historical" labels, only laid out as a
    time-cell + content row. Text-only, as before (optional source-image
    rendering stays disabled)."""
    source = story.sources[0]
    clock, zone = fmt_time_local(source.published_at) if source.published_at else ("", "")
    source_type_label = _SOURCE_CLASS_LABELS.get(source.source_class, source.source_class.value)

    with st.container(key=f"card-issuer-{story.id}"):
        time_col, body_col = st.columns([1, 11])
        with time_col:
            st.markdown(f'<div class="er-time-cell">{esc(clock)}<span class="er-time-zone">{esc(zone)}</span></div>', unsafe_allow_html=True)
        with body_col:
            tier_badge = f" {_tier_badge_html(tier)}" if tier is not None else ""
            historical = (
                '<span class="er-chip er-chip-uncertainty" style="margin-left:0.4rem;">Historical — not from the last 7 days</span>'
                if is_historical else ""
            )
            st.markdown(f'<span class="er-status-tag er-tag-neutral">Company news</span>{tier_badge}{historical}', unsafe_allow_html=True)
            local_time = fmt_datetime_local(source.published_at) if source.published_at else ""
            st.markdown(
                f'<div class="er-muted" style="margin-top:0.3rem;">{esc(story.company_name)} · {esc(source.publisher)} · {esc(source_type_label)} · {esc(local_time)}</div>',
                unsafe_allow_html=True,
            )
            headline = story.original_title if story.translation_unavailable else story.headline
            st.markdown(f'<div class="er-signal-headline">{cjk_html(headline, source.original_language)}</div>', unsafe_allow_html=True)

            if story.translation_unavailable:
                st.caption("Translation unavailable — original text shown above.")
            elif summary := evidence_labels.publisher_summary_text(story.eeva_summary, story.is_fallback_summary):
                # Only a real excerpt of the publisher's text, never the
                # legacy fallback sentence (G-H1).
                st.markdown(
                    f'<div class="er-inset"><div class="er-inset-label">'
                    f'{esc(evidence_labels.publisher_summary_label(source.publisher))}</div>'
                    f'<div class="er-excerpt">{esc(summary)}</div></div>',
                    unsafe_allow_html=True,
                )

            if _can_translate_headline(source.original_language):
                st.caption(f"Source language: {source.original_language}")
                translated_headline = st.session_state.get(_translated_headline_key(story.id))
                show_translation = st.session_state.get(_show_translation_key(story.id), False)
                if translated_headline:
                    if show_translation:
                        st.markdown(
                            f'<div class="er-muted" style="font-size:0.82rem;">'
                            f'Title — {html.escape(SOURCE_MACHINE_TRANSLATION_LABEL, quote=False)}: '
                            f'{html.escape(translated_headline)}</div>',
                            unsafe_allow_html=True,
                        )
                    label = "Hide translation" if show_translation else "Show translation"
                    st.button(label, key=f"signals-toggle-translation-{story.id}", on_click=_toggle_show_translation, args=(story.id,))
                elif st.session_state.get(_translate_failed_key(story.id)):
                    st.markdown('<div class="er-muted" style="font-size:0.76rem;">Translation unavailable</div>', unsafe_allow_html=True)
                else:
                    st.button("Translate", key=f"signals-translate-{story.id}", on_click=_do_translate_headline, args=(story, settings))

            st.markdown(
                f'<div class="er-signal-foot">{chip_html(story.company_name, "theme")}'
                f'<a class="er-feed-link" href="{esc(source.url)}" target="_blank" rel="noopener noreferrer">Read original source →</a></div>',
                unsafe_allow_html=True,
            )


def _date_group_label(day, today) -> str:
    if day == today:
        return f"Today · {fmt_day_label(day)}"
    if (today - day).days == 1:
        return f"Yesterday · {fmt_day_label(day)}"
    return fmt_day_label(day)


def _item_published_at(kind: str, item: NewsStory | EditorialStory) -> str:
    if kind == "issuer":
        return item.sources[0].published_at if item.sources else ""
    return item.published_at or ""


_ALSO_COVERED_PREFIX = "Also covered by"
_LATEST_COVERAGE_PREFIX = "Listed by latest coverage"


def _grouping_note(events) -> str | None:
    """States the two different numbers plainly when they differ: how
    many cards (events) are drawn — what the pills, section headers and
    the meta line count — and how many source items those cards hold."""
    items = sum(len(event.members) for event in events)
    if items == len(events):
        return None
    cards = "card" if len(events) == 1 else "cards"
    return (
        f"Showing {len(events)} {cards} for {items} source items — one company's releases "
        "issued together, and reports of the same event, are grouped."
    )


def _primary_supplies_latest(slot: FeedSlot) -> bool:
    """Whether the primary item is itself the group's newest member, so
    its own card already shows the timestamp the group is positioned by.
    Compared as the raw ISO strings the page's own `_feed_sort_key` and
    the grouping module's slot ordering already compare, so this can
    never disagree with where the slot actually sits. A tie counts as
    the primary supplying it."""
    primary_at = _item_published_at(*slot.primary)
    return primary_at >= max(_item_published_at(kind, item) for kind, item in slot.members)


def _render_group_position(slot: FeedSlot) -> None:
    """Where the group (a FeedSlot or a SignalEvent) sits, and why — rendered ONLY when a grouped
    member is newer than the primary release.

    When the primary is itself the newest member, the card above already
    shows that exact timestamp, and repeating it under a "latest
    coverage" label would attribute third-party coverage to the
    release's own publication moment. In that case nothing is rendered:
    the position needs no disclosure, because it is the primary's own
    time.

    When a member IS newer, this states the position explicitly. It is
    not a claim that the release was published then — the primary card
    keeps its own timestamp, unchanged, and this line is about the
    coverage."""
    if _primary_supplies_latest(slot):
        return
    newest = max(_item_published_at(kind, item) for kind, item in slot.members)
    clock, zone = fmt_time_local(newest)
    st.markdown(
        f'<div class="er-muted">{esc(_LATEST_COVERAGE_PREFIX)} · {esc(clock)} {esc(zone)}</div>',
        unsafe_allow_html=True,
    )


_RELATED_RELEASE_PREFIX = "Related release"


def _render_companion(kind: str, item, tier: NewsMaterialityTier | None, render_item) -> None:
    """The grouped member, under the primary card. A company's own
    release (same issuer, one batch) is a "Related release"; anyone
    else's report is "Also covered by" its publisher. Attribution and the
    outbound link are stated inline — visible, not hidden behind the
    control — and the member's full card (its own excerpt, timestamp,
    chips and link) is one expander away, so nothing about it becomes
    unreachable by being grouped.

    Deliberately NOT called corroboration or verification: a group means
    these records name the same announcement, never that one confirms
    the other."""
    clock, zone = fmt_time_local(_item_published_at(kind, item))
    if kind == "editorial":
        publisher, source_url = item.publisher, item.source_url
        prefix, link_text = f"{_ALSO_COVERED_PREFIX} {publisher}", "Read their report"
    else:
        source_url = item.sources[0].url if item.sources else ""
        prefix, link_text = f"{_RELATED_RELEASE_PREFIX} · {item.headline}", "Open release"
    st.markdown(
        f'<div class="er-muted">{esc(prefix)} · '
        f'{esc(clock)} {esc(zone)} · '
        f'<a href="{esc(source_url)}" target="_blank" rel="noopener noreferrer">{esc(link_text)}</a></div>',
        unsafe_allow_html=True,
    )
    with st.expander(prefix[:120]):
        render_item(kind, item, tier)


def _render_event(event: SignalEvent, render_item) -> None:
    """One card: the lead under the event's tier, the position note when
    a member is newer than the lead, then each member under its own
    tier."""
    lead_kind, lead = event.primary
    render_item(lead_kind, lead, event.tier)
    if event.is_group:
        _render_event_position(event)
    for kind, item in event.secondary:
        _render_companion(kind, item, event.tier_of(item), render_item)


def _render_event_position(event: SignalEvent) -> None:
    """Where the card sits, stated only when a member other than the lead
    places it (the card's newest member). A member dated with no time
    shows its date only: its retrieval time orders the feed but is never
    shown."""
    if event.position_member is event.primary:
        return
    raw = _item_published_at(*event.position_member)
    day = date_only(raw)
    when = fmt_day_label(day) if day is not None else " ".join(fmt_time_local(raw))
    st.markdown(
        f'<div class="er-muted">{esc(_LATEST_COVERAGE_PREFIX)} · {esc(when)}</div>',
        unsafe_allow_html=True,
    )


def _render_events(events, render_item) -> None:
    """A mono date-group rule whenever the Eastern-time calendar date of
    the card's position (its newest member) changes; an unparseable
    timestamp renders under no divider rather than an invented one."""
    today = today_local()
    current = object()
    for event in events:
        day = local_date(event.published_at)
        if day is not None and day != current:
            current = day
            st.markdown(f'<div class="er-date-group">{esc(_date_group_label(day, today))}</div>', unsafe_allow_html=True)
        _render_event(event, render_item)


def _render_slot(slot: FeedSlot, render_item, tier_for) -> None:
    """The primary first — for an issuer/editorial group that is always
    the issuer's own release, per the preserve-sources contract — then
    the ordering disclosure and each grouped member. The primary card
    renders its own publication time, unchanged, so grouping never makes
    the release look more recent than it is."""
    primary_kind, primary_item = slot.primary
    render_item(primary_kind, primary_item, tier_for(primary_item))
    if slot.is_group:
        _render_group_position(slot)
    for kind, item in slot.secondary:
        _render_companion(kind, item, tier_for(item), render_item)


def _render_grouped(items, render_item, tier_for) -> None:
    """Emits a mono date-group rule whenever the Eastern-time calendar
    date changes — never a render-time date. An item with an unparseable
    timestamp renders under no divider rather than an invented one.

    `items` is one tier bucket's own (kind, item) pairs; cross-lane
    grouping is applied here, so the divider now follows each SLOT's
    position timestamp (its newest member's), which is the same value
    that decided where the slot sits."""
    today = today_local()
    current = object()
    slots = group_feed_slots(tuple(items))
    note = _grouping_note(tuple(items), slots)
    if note is not None:
        st.markdown(f'<div class="er-muted">{esc(note)}</div>', unsafe_allow_html=True)
    for slot in slots:
        day = local_date(max(_item_published_at(kind, item) for kind, item in slot.members))
        if day is not None and day != current:
            current = day
            st.markdown(f'<div class="er-date-group">{esc(_date_group_label(day, today))}</div>', unsafe_allow_html=True)
        _render_slot(slot, render_item, tier_for)

def _entry_for(kind: str, item: NewsStory | EditorialStory, tier: NewsMaterialityTier) -> FeedEntry:
    return build_entry(kind, item, tier)


def _passes_filters(entry: FeedEntry, source: str, theme: str, region: str) -> bool:
    if source != _ALL_FILTER and entry.kind != source:
        return False
    if theme != _ALL_FILTER and theme not in entry.themes:
        return False
    if region != _ALL_FILTER and entry.region != region:
        return False
    return True


def _filtered_bucket(items, tier: NewsMaterialityTier, source: str, theme: str, region: str):
    return tuple(
        (kind, item) for kind, item in items
        if _passes_filters(_entry_for(kind, item, tier), source, theme, region)
    )


def _filtered_events(events, source: str, theme: str, region: str) -> tuple[SignalEvent, ...]:
    """An event stays when any of its members passes the filters, so a
    filter never splits a card or hides the event a member belongs to."""
    if source == theme == region == _ALL_FILTER:
        return tuple(events)
    return tuple(
        event for event in events
        if any(
            _passes_filters(_entry_for(kind, item, tier), source, theme, region)
            for (kind, item), tier in zip(event.members, event.tiers)
        )
    )


#: The Feed's window, by tier (editorial_pipeline.SIGNAL_WINDOW_DAYS).
_WINDOW_NOTE = "High and Early: past 7 days. Background news: past 72 hours."


def unavailable_lanes_notice(lanes) -> str:
    """Names each failed lane and says the rest is incomplete. No count
    is shown beside it anywhere (fail closed)."""
    names = " and ".join(lanes)
    verb = "is" if len(lanes) == 1 else "are"
    return f"{names} {verb} temporarily unavailable, so this list is incomplete and no counts are shown."


def render() -> None:
    """The Feed (UI redesign item 2, design/ui-redesign/feed.html):
    filings and news in one list. Each lane still applies its own
    existing, unmodified rules first (issuer: 7-day window + per-company
    stale-feed fallback; editorial — filings included — High and Early
    for 7 days uncapped, Background for 72 hours with per-source/total
    caps), via build_signals_feed(); this function only chooses which of
    the already-decided tier buckets of events (one card each) to show,
    narrows them by the reader's filters, and lays them out. Every count
    on the page counts cards."""
    settings = get_settings()

    active_tiers = _resolve_active_tier_view()
    active_view = _resolve_view()

    head_col, view_col = st.columns([4, 1], vertical_alignment="center")
    with head_col:
        page_header(_PAGE_TITLE, _SUBTITLE)
    with view_col:
        _render_view_switch(active_view)

    pills_slot = st.container()
    filter_cols = st.columns([2.2, 1.4, 1.4, 1.6], vertical_alignment="center")
    with filter_cols[0]:
        selected_company = st.selectbox(
            "Companies", options=_company_options(), index=0, label_visibility="collapsed",
        )
    with filter_cols[1]:
        source_filter = st.selectbox(
            "Source", options=list(_SOURCE_FILTERS), format_func=_SOURCE_FILTERS.get,
            key="feed-filter-source", label_visibility="collapsed",
        )
    with filter_cols[2]:
        theme_filter = st.selectbox(
            "Theme", options=[_ALL_FILTER, *known_theme_slugs()],
            format_func=lambda slug: "Theme: All" if slug == _ALL_FILTER else theme_display_name(slug),
            key="feed-filter-theme", label_visibility="collapsed",
        )
    with filter_cols[3]:
        region_filter = st.selectbox(
            "Region", options=list(_REGION_FILTERS), format_func=_REGION_FILTERS.get,
            key="feed-filter-region", label_visibility="collapsed",
        )

    count_slot = st.empty()
    st.markdown(f'<div class="er-muted">Showing tracked coverage. {esc(_WINDOW_NOTE)}</div>', unsafe_allow_html=True)
    # Rendered before the feed itself, and above the early return below,
    # so it is present on an empty feed too — that is the case it exists
    # for.
    ingestion_status = render_ingestion_status(settings)

    # Paint first (dashboard speed pass): everything above — title, view
    # switch, filters, the window note — is already on screen; a quiet
    # placeholder holds the feed's place while the stores are read.
    feed_slot = loading_slot(lines=6)
    with render_timing.data_load():
        feed = build_signals_feed(settings, selected_company, allow_partial=True)
    feed_slot.empty()
    issuer_items_are_historical = feed.issuer_items_are_historical

    if len(feed.unavailable_lanes) == 2:
        with pills_slot:
            _render_tier_pills(active_tiers, None)
        empty_state("The feed is temporarily unavailable.")
        return

    buckets_by_value = {
        _HIGH_SIGNALS_QUERY_VALUE: _filtered_events(feed.high_events, source_filter, theme_filter, region_filter),
        _WATCHLIST_QUERY_VALUE: _filtered_events(feed.early_events, source_filter, theme_filter, region_filter),
        _BACKGROUND_QUERY_VALUE: _filtered_events(feed.background_events, source_filter, theme_filter, region_filter),
    }
    # Fail closed: a partial feed shows no counts at all.
    counts = {value: len(events) for value, events in buckets_by_value.items()} if feed.is_complete else None
    with pills_slot:
        _render_tier_pills(active_tiers, counts)
    if not feed.is_complete:
        st.warning(unavailable_lanes_notice(feed.unavailable_lanes))

    if not feed.events and feed.is_complete:
        # No persisted PUBLISHED story and no qualified editorial
        # coverage at all for this company — a true, honest empty
        # state, never implying older coverage exists. Two statements,
        # deliberately separate: what is VISIBLE, then what ingestion
        # recorded (see empty_feed_explanation()).
        if selected_company == _ALL_COMPANIES_OPTION:
            empty_state("No recent company updates in the last 7 days.")
        else:
            empty_state(f"No recent official or qualified market coverage for {selected_company} right now.")
        st.markdown(
            f'<div class="er-muted">{html.escape(empty_feed_explanation(ingestion_status))}</div>',
            unsafe_allow_html=True,
        )
        return

    if feed.fallback_notice:
        st.markdown(feed.fallback_notice, unsafe_allow_html=True)

    selected_buckets = [
        (_TIER_BY_QUERY_VALUE[value], buckets_by_value[value]) for value in active_tiers
    ]
    shown_count = sum(len(events) for _, events in selected_buckets)
    if feed.is_complete:
        count_slot.markdown(
            f'<div class="er-split-meta">{shown_count} shown · tracked coverage</div>',
            unsafe_allow_html=True,
        )

    if shown_count == 0:
        if active_tiers == (_HIGH_SIGNALS_QUERY_VALUE,):
            empty_state(_NO_HIGH_SIGNAL_EMPTY_STATE)
        elif active_tiers == (_WATCHLIST_QUERY_VALUE,):
            empty_state(_NO_WATCHLIST_EMPTY_STATE)
        else:
            empty_state(_NO_ITEMS_EMPTY_STATE)
    elif active_view == _VIEW_COMPACT:
        # One newest-first list across the selected tiers, as before.
        selected_events = tuple(sorted(
            (event for _, events in selected_buckets for event in events),
            key=lambda event: (event.published_at, event.lead.id), reverse=True,
        ))
        entries = entries_for_events(selected_events, historical_releases=issuer_items_are_historical)
        note = _grouping_note(selected_events)
        if note is not None:
            st.markdown(f'<div class="er-muted">{esc(note)}</div>', unsafe_allow_html=True)
        st.markdown(feed_table_html(entries), unsafe_allow_html=True)
    else:
        def _render_item(kind: str, item: NewsStory | EditorialStory, tier: NewsMaterialityTier) -> None:
            if kind == "issuer":
                _render_card(item, settings, is_historical=issuer_items_are_historical, tier=tier)
            else:
                render_editorial_card(item, tier=tier)

        for tier, events in selected_buckets:
            section_header(
                f"{_CARD_SECTION_LABELS[tier]} ({len(events)})" if feed.is_complete else _CARD_SECTION_LABELS[tier]
            )
            if events:
                note = _grouping_note(events)
                if note is not None:
                    st.markdown(f'<div class="er-muted">{esc(note)}</div>', unsafe_allow_html=True)
                _render_events(events, _render_item)
            else:
                empty_state(
                    _NO_HIGH_SIGNAL_EMPTY_STATE if tier == NewsMaterialityTier.HIGH_SIGNAL
                    else _NO_WATCHLIST_EMPTY_STATE if tier == NewsMaterialityTier.WATCHLIST
                    else _NO_ITEMS_EMPTY_STATE
                )

    hidden_background = counts[_BACKGROUND_QUERY_VALUE] if counts is not None else 0
    if _BACKGROUND_QUERY_VALUE not in active_tiers and hidden_background:
        noun = "card" if hidden_background == 1 else "cards"
        st.markdown(
            f'<div class="er-ft-footer">{hidden_background} background {noun} hidden · '
            "turn on Background above to show them</div>",
            unsafe_allow_html=True,
        )

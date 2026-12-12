"""Filtering the Feed: tier, source, theme and region (UI redesign
item 2).

Pure and Streamlit-free so each rule can be tested on its own. The page
renders the controls and passes the chosen values in; nothing here
knows about widgets, query parameters or session state.

WHAT THESE FILTERS ARE NOT. They narrow what is already on the Feed.
They never widen it: each lane's own inclusion rules (the issuer lane's
7-day window, the editorial lane's 72-hour window and per-source caps)
have already decided what is eligible, and a filter set to "All" shows
exactly that set and no more. A filter that could surface an item the
lane excluded would be a second, hidden admission policy.

WATCHLIST-ONLY IS ABSENT ON PURPOSE. The brief lists five filters; this
is four. There is no personal watchlist in the system — the earlier
reader-facing data-integrity pass removed the Watchlists page because
it had no live data, and starring a company is UI redesign item 6. A
control that cannot filter anything would be worse than its absence.

UNKNOWN IS NOT EXCLUDED. An item whose source, theme or region cannot
be determined still shows under "All". Only an explicit choice narrows,
so a gap in our own derivation never silently hides a real filing — the
reader would have no way to tell the difference between "nothing
matched" and "we could not classify it".
"""
from __future__ import annotations

from dataclasses import dataclass

from src.config.issuer_registry import SEED_ISSUERS
from src.logic.theme_taxonomy import theme_display_name

#: The value every filter uses for "do not narrow on this".
ALL = "All"

#: source_feed_id prefix -> the label a reader sees. Filing lanes carry
#: the ids filing_signal_bridge assigns; everything else is news.
_FILING_SOURCE_LABELS: dict[str, str] = {
    "filing-sec-edgar": "SEC EDGAR",
    "filing-opendart": "OpenDART / DART",
    "filing-edinet": "EDINET",
}
NEWS_SOURCE_LABEL = "News"

#: Jurisdiction string on Issuer -> short region label, matching the
#: Companies index so the two pages name markets the same way.
_REGION_BY_JURISDICTION: dict[str, str] = {
    "United States (listing exchange)": "United States",
    "Japan (listing exchange)": "Japan",
    "South Korea (listing exchange)": "South Korea",
}


def _region_index() -> dict[str, str]:
    """Company legal name -> region. Built from the registry, which is
    the same source the Companies index uses."""
    index: dict[str, str] = {}
    for issuer in SEED_ISSUERS:
        region = _REGION_BY_JURISDICTION.get(issuer.country_or_jurisdiction or "")
        if not region:
            continue
        index[issuer.legal_name] = region
        for alias in issuer.aliases:
            index.setdefault(alias, region)
    return index


_REGION_BY_COMPANY = _region_index()


@dataclass(frozen=True)
class FeedFilters:
    """One filter selection. Every field defaults to ALL, so an
    unfiltered Feed is the zero value."""

    source: str = ALL
    theme: str = ALL
    region: str = ALL

    @property
    def is_narrowing(self) -> bool:
        return any(v != ALL for v in (self.source, self.theme, self.region))


def source_label(kind: str, item) -> str:
    """The reader-facing source for one feed item. Filing stories carry
    a known feed id; everything else is news, named by that rather than
    by its publisher — the filter is about WHICH LANE a story came
    from, and a publisher list would be long and unstable."""
    if kind == "issuer":
        return NEWS_SOURCE_LABEL
    return _FILING_SOURCE_LABELS.get(getattr(item, "source_feed_id", ""), NEWS_SOURCE_LABEL)


def themes_of(kind: str, item) -> tuple[str, ...]:
    """Theme slugs on an item. The issuer lane carries a single
    theme_slug; the editorial lane carries matched_themes, which filing
    stories gained when the bridge started tagging them."""
    if kind == "issuer":
        slug = getattr(item, "theme_slug", "") or ""
        return (slug,) if slug else ()
    return tuple(getattr(item, "matched_themes", ()) or ())


def companies_of(kind: str, item) -> tuple[str, ...]:
    if kind == "issuer":
        name = getattr(item, "company_name", "") or ""
        return (name,) if name else ()
    return tuple(getattr(item, "matched_companies", ()) or ())


def regions_of(kind: str, item) -> tuple[str, ...]:
    """Regions an item touches, via its companies. Empty when none of
    them is a tracked issuer — which is a real case for news about a
    company we do not track, and must not be mistaken for a region."""
    seen = []
    for company in companies_of(kind, item):
        region = _REGION_BY_COMPANY.get(company)
        if region and region not in seen:
            seen.append(region)
    return tuple(seen)


def matches(kind: str, item, filters: FeedFilters) -> bool:
    """Whether one item survives the filter selection. Each dimension is
    independent and ALL always passes."""
    if filters.source != ALL and source_label(kind, item) != filters.source:
        return False
    if filters.theme != ALL and filters.theme not in themes_of(kind, item):
        return False
    if filters.region != ALL and filters.region not in regions_of(kind, item):
        return False
    return True


def apply_feed_filters(items, filters: FeedFilters) -> list:
    """`items` is a list of (kind, item) pairs, in the order the feed
    already decided. Order is preserved: filtering never reorders, and
    the reverse-chronological sort the merge established still holds."""
    return [pair for pair in items if matches(pair[0], pair[1], filters)]


def available_sources(items) -> list[str]:
    """Source options for the control, ALL first, then only sources
    actually present. Offering a source with nothing behind it invites
    a reader to select it and conclude the feed is broken."""
    present = []
    for kind, item in items:
        label = source_label(kind, item)
        if label not in present:
            present.append(label)
    return [ALL] + sorted(present)


def available_themes(items) -> list[tuple[str, str]]:
    """(slug, display name) pairs for themes present, ALL first."""
    present = []
    for kind, item in items:
        for slug in themes_of(kind, item):
            if slug not in present:
                present.append(slug)
    return [(ALL, ALL)] + sorted(((s, theme_display_name(s)) for s in present), key=lambda p: p[1])


def available_regions(items) -> list[str]:
    present = []
    for kind, item in items:
        for region in regions_of(kind, item):
            if region not in present:
                present.append(region)
    return [ALL] + sorted(present)

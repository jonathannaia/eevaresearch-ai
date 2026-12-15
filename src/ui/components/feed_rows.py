"""One reader-facing row shape for every list in the UI redesign.

The Feed, a Company page's timeline, a Theme page and Today all list
the same three kinds of thing — a regulatory filing projected into the
Signals store, an issuer's own release, and an editorial news story —
and the mockups (design/ui-redesign/) show them with one vocabulary:
date, tier, event, company, source, theme, and on expansion the
source's own words. This module turns the two stored shapes
(`NewsStory`, `EditorialStory`) into that one `FeedEntry`, and renders
entries as the compact table (Feed, Theme page), the vertical timeline
(Company page) and the headline list (Today).

PRESENTATION ONLY. Nothing here decides what is shown: every caller
passes items that its own selection rules (build_signals_feed() and the
per-lane freshness/cap rules behind it) already admitted, with the tier
those rules assigned. This module never re-tiers, re-filters, re-ranks
or rewrites an item. Headlines are rendered exactly as stored — the
filing bridge's deletion-only headline included — and the quoted text
under a row is the stored excerpt, verbatim.

WHAT A ROW SAYS ABOUT ITS SOURCE. A filing's excerpt is the filing's
own text and is labelled as such. An editorial story's excerpt is what
the publisher's feed supplied, labelled with the publisher. An issuer
release carries an Eeva summary, labelled "Summary" — never presented
as a quotation. These three labels are the whole point of the
expansion, so they are decided here once rather than per page.

LINKS. Company and theme cells link to the detail pages with plain
anchors (`company?issuer=…`, `theme?slug=…`) because they sit inside
one HTML block, where st.page_link cannot go. That is a full page load
rather than a client-side switch; the session's sign-in survives it
(it is cookie-backed), per-session widget state does not.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from urllib.parse import quote

from src.config.issuer_registry import SEED_ISSUERS
from src.logic.formatting import local_date
from src.logic.theme_taxonomy import theme_display_name
from src.models.daily_news_models import EditorialStory, NewsMaterialityTier, NewsStory
from src.models.issuer import Issuer
from src.ui.components.primitives import cjk_html, esc
from src.ui.components.tier_labels import tier_display_label

KIND_FILING = "filing"
KIND_RELEASE = "release"
KIND_NEWS = "news"

#: The mockups' source-type chip text, per kind.
KIND_LABELS: dict[str, str] = {
    KIND_FILING: "Filing",
    KIND_RELEASE: "Company release",
    KIND_NEWS: "News",
}

#: Feed ids the filing bridge writes (filing_signal_bridge._FEED_ID_BY_SOURCE).
_FILING_FEED_PREFIX = "filing-"
_FILING_LABEL_REASON = "filing_label:"

REGION_US = "US"
REGION_KR = "KR"
REGION_JP = "JP"
REGION_LABELS: dict[str, str] = {REGION_US: "United States", REGION_KR: "South Korea", REGION_JP: "Japan"}
_REGION_BY_JURISDICTION: dict[str, str] = {
    "United States (listing exchange)": REGION_US,
    "South Korea (listing exchange)": REGION_KR,
    "Japan (listing exchange)": REGION_JP,
}

#: The compact row's one-word tier, as the Feed mockup prints it. The
#: full reader-facing names stay in tier_labels.py; this is the same
#: vocabulary, shortened only where a 76px column has no room for it.
TIER_SHORT_LABELS: dict[NewsMaterialityTier, str] = {
    NewsMaterialityTier.HIGH_SIGNAL: "High",
    NewsMaterialityTier.WATCHLIST: "Early",
    NewsMaterialityTier.BACKGROUND: "Background",
}

_TIER_CLASS: dict[NewsMaterialityTier, str] = {
    NewsMaterialityTier.HIGH_SIGNAL: "high",
    NewsMaterialityTier.WATCHLIST: "early",
    NewsMaterialityTier.BACKGROUND: "background",
}


# --- issuer lookup ---------------------------------------------------------

def _issuer_index() -> dict[str, Issuer]:
    """Exact legal name first, then registered aliases that do not
    collide — the same rule theme_taxonomy._company_theme_map() uses, so
    a story resolves to an issuer here exactly when it resolves to that
    issuer's themes there. No fuzzy matching: two companies with similar
    names are different companies."""
    index: dict[str, Issuer] = {}
    for issuer in SEED_ISSUERS:
        if issuer.legal_name:
            index[issuer.legal_name] = issuer
    for issuer in SEED_ISSUERS:
        for alias in issuer.aliases:
            if alias and alias not in index:
                index[alias] = issuer
    return index


_ISSUERS_BY_NAME = _issuer_index()
_ISSUERS_BY_ID = {issuer.issuer_id: issuer for issuer in SEED_ISSUERS}


def issuer_for_name(name: str | None) -> Issuer | None:
    return _ISSUERS_BY_NAME.get((name or "").strip())


def issuer_for_id(issuer_id: str | None) -> Issuer | None:
    return _ISSUERS_BY_ID.get((issuer_id or "").strip())


def region_for(issuer: Issuer | None) -> str | None:
    if issuer is None:
        return None
    return _REGION_BY_JURISDICTION.get(issuer.country_or_jurisdiction or "")


def company_href(issuer: Issuer) -> str:
    return f"company?issuer={quote(issuer.issuer_id, safe='')}"


def theme_href(slug: str) -> str:
    return f"theme?slug={quote(slug, safe='')}"


# --- the row model ---------------------------------------------------------

@dataclass(frozen=True)
class FeedEntry:
    key: str
    kind: str
    tier: NewsMaterialityTier
    published_at: str
    headline: str
    headline_language: str | None
    company_names: tuple[str, ...]
    issuer: Issuer | None
    publisher: str
    source_label: str
    themes: tuple[str, ...]
    quote_label: str | None
    quote_text: str | None
    quote_language: str | None
    url: str
    related: tuple["FeedEntry", ...] = field(default=())

    @property
    def region(self) -> str | None:
        return region_for(self.issuer)

    @property
    def day(self) -> date | None:
        return local_date(self.published_at) if self.published_at else None

    @property
    def is_filing(self) -> bool:
        return self.kind == KIND_FILING


def _filing_label(story: EditorialStory) -> str | None:
    for reason in story.materiality_reasons or ():
        if reason.startswith(_FILING_LABEL_REASON):
            return reason[len(_FILING_LABEL_REASON):] or None
    return None


def is_filing_story(item: NewsStory | EditorialStory) -> bool:
    return isinstance(item, EditorialStory) and (item.source_feed_id or "").startswith(_FILING_FEED_PREFIX)


def kind_of(kind: str, item: NewsStory | EditorialStory) -> str:
    """`kind` is the feed lane ("issuer"/"editorial") build_signals_feed
    tags every item with; a filing rides the editorial lane, so it is
    told apart by the feed id the bridge stamps on it."""
    if kind == "issuer":
        return KIND_RELEASE
    return KIND_FILING if is_filing_story(item) else KIND_NEWS


def build_entry(
    kind: str,
    item: NewsStory | EditorialStory,
    tier: NewsMaterialityTier,
    related: tuple["FeedEntry", ...] = (),
) -> FeedEntry:
    row_kind = kind_of(kind, item)
    if row_kind == KIND_RELEASE:
        source = item.sources[0] if item.sources else None
        language = source.original_language if source else None
        headline = item.original_title if item.translation_unavailable and item.original_title else item.headline
        issuer = issuer_for_name(item.company_name)
        themes = issuer.themes if issuer is not None else ((item.theme_slug,) if item.theme_slug else ())
        return FeedEntry(
            key=item.id, kind=row_kind, tier=tier,
            published_at=(source.published_at if source else "") or "",
            headline=headline, headline_language=language,
            company_names=(item.company_name,), issuer=issuer,
            publisher=source.publisher if source else "",
            source_label=KIND_LABELS[KIND_RELEASE],
            themes=tuple(themes),
            quote_label=f"Summary · {source.publisher}" if (source and item.eeva_summary) else None,
            quote_text=item.eeva_summary or None, quote_language=None,
            url=source.url if source else "",
            related=related,
        )

    companies = tuple(item.matched_companies or ())
    issuer = next((found for found in (issuer_for_name(name) for name in companies) if found is not None), None)
    if row_kind == KIND_FILING:
        label = _filing_label(item)
        source_label = f"{item.publisher} · {label}" if label else item.publisher
        quote_label = f"Fact · verbatim from {item.publisher} filing"
    else:
        source_label = item.publisher
        quote_label = f"Excerpt · provided by {item.publisher}"
    return FeedEntry(
        key=item.id, kind=row_kind, tier=tier,
        published_at=item.published_at or "",
        headline=item.headline, headline_language=None,
        company_names=companies, issuer=issuer,
        publisher=item.publisher, source_label=source_label,
        themes=tuple(item.matched_themes or ()),
        quote_label=quote_label if item.excerpt else None,
        quote_text=item.excerpt or None, quote_language=None,
        url=item.source_url or "",
        related=related,
    )


def entries_from_slots(slots, tier_for) -> list[FeedEntry]:
    """FeedSlots (src/logic/daily_news_grouping.py) -> entries. A grouped
    slot becomes one entry whose `related` holds the other members, so a
    release and the press account of it still occupy one row."""
    entries: list[FeedEntry] = []
    for slot in slots:
        primary_kind, primary_item = slot.primary
        others = tuple(
            build_entry(kind, item, tier_for(item))
            for kind, item in slot.members
            if item is not primary_item
        )
        entries.append(build_entry(primary_kind, primary_item, tier_for(primary_item), related=others))
    return entries


# --- small html pieces -----------------------------------------------------

def short_date(value: date | None) -> str:
    return f"{value:%b} {value.day}" if value is not None else ""


def tier_dot_html(tier: NewsMaterialityTier) -> str:
    css = _TIER_CLASS.get(tier, "background")
    label = TIER_SHORT_LABELS.get(tier, tier_display_label(tier))
    return f'<span class="er-tier er-tier-{css}"><span class="er-tier-dot"></span>{esc(label)}</span>'


def tier_chip_html(tier: NewsMaterialityTier) -> str:
    css = _TIER_CLASS.get(tier, "background")
    label = TIER_SHORT_LABELS.get(tier, tier_display_label(tier))
    return f'<span class="er-tier-chip er-tier-chip-{css}">{esc(label)}</span>'


def company_cell_html(entry: FeedEntry) -> str:
    if entry.issuer is not None:
        label = entry.issuer.primary_ticker or entry.issuer.legal_name
        return (
            f'<a class="er-row-company" href="{esc(company_href(entry.issuer))}" target="_self" '
            f'title="{esc(entry.issuer.legal_name)}">{esc(label)}</a>'
        )
    name = entry.company_names[0] if entry.company_names else ""
    return f'<span class="er-row-company er-row-company-plain">{esc(name)}</span>'


def theme_cell_html(entry: FeedEntry) -> str:
    if not entry.themes:
        return '<span class="er-row-theme er-row-muted">—</span>'
    slug = entry.themes[0]
    return f'<a class="er-row-theme" href="{esc(theme_href(slug))}" target="_self">{esc(theme_display_name(slug))}</a>'


def _native_suffix_html(entry: FeedEntry) -> str:
    """English first, the native name smaller after it — the redesign's
    cross-cutting rule. Only a name the registry holds; nothing is
    romanised or translated here."""
    native = entry.issuer.native_name if entry.issuer is not None else None
    if not native or entry.kind == KIND_NEWS:
        return ""
    return f'<span class="er-row-native"> · {cjk_html(native)}</span>'


def _quote_html(entry: FeedEntry) -> str:
    if not entry.quote_text:
        return ""
    quote_class = "er-row-quote er-row-quote-serif" if entry.kind != KIND_RELEASE else "er-row-quote"
    return (
        f'<div class="{quote_class}"><div class="er-row-quote-label">{esc(entry.quote_label or "")}</div>'
        f'<div class="er-row-quote-text">{cjk_html(entry.quote_text, entry.quote_language)}</div></div>'
    )


def _related_html(entry: FeedEntry) -> str:
    if not entry.related:
        return ""
    links = " · ".join(
        f'<a href="{esc(other.url)}" target="_blank" rel="noopener noreferrer">{esc(other.headline)}</a>'
        f' <span class="er-row-muted">({esc(other.publisher)})</span>'
        for other in entry.related
    )
    return f'<div class="er-row-related">Related: {links}</div>'


def _also_on_html(entry: FeedEntry, exclude_issuer_id: str | None) -> str:
    others = [
        issuer for issuer in (issuer_for_name(name) for name in entry.company_names)
        if issuer is not None and issuer.issuer_id != exclude_issuer_id
    ]
    if not others:
        return ""
    links = ", ".join(
        f'<a href="{esc(company_href(issuer))}" target="_self">{esc(issuer.legal_name)}</a>' for issuer in others
    )
    return f'<div class="er-row-related">Also on: {links}</div>'


def _actions_html(entry: FeedEntry) -> str:
    if not entry.url:
        return ""
    label = "Open original filing" if entry.is_filing else "Open original source"
    provenance = " · ".join(part for part in (entry.publisher, f"Published {short_date(entry.day)}") if part)
    return (
        '<div class="er-row-actions">'
        f'<a class="er-row-button" href="{esc(entry.url)}" target="_blank" rel="noopener noreferrer">{label} ↗</a>'
        f'<span class="er-row-provenance">{esc(provenance)}</span></div>'
    )


# --- compact table (Feed, Theme page) --------------------------------------

def feed_table_html(entries: list[FeedEntry], *, show_company: bool = True, show_theme: bool = True) -> str:
    """The Feed mockup's compact list. Each row is a <details> element:
    the summary line is the scannable row and expanding it shows the
    source's own words, related coverage and the outbound link — no
    rerun, no widget per row."""
    columns = ["Date", "Tier", "Event"] + (["Company"] if show_company else []) + ["Source"] + (["Theme"] if show_theme else [])
    grid = "er-ft-grid" + ("" if show_company else " er-ft-no-company") + ("" if show_theme else " er-ft-no-theme")
    head = "".join(f"<span>{esc(column)}</span>" for column in columns)
    rows = []
    for entry in entries:
        cells = [
            f'<span class="er-row-date">{esc(short_date(entry.day))}</span>',
            tier_dot_html(entry.tier),
            f'<span class="er-row-event">{cjk_html(entry.headline, entry.headline_language)}{_native_suffix_html(entry)}</span>',
        ]
        if show_company:
            cells.append(company_cell_html(entry))
        cells.append(f'<span class="er-row-source">{esc(entry.source_label)}</span>')
        if show_theme:
            cells.append(theme_cell_html(entry))
        detail = _quote_html(entry) + _related_html(entry) + _actions_html(entry)
        rows.append(
            f'<details class="er-ft-row er-ft-row-{esc(entry.kind)}" data-entry="{esc(entry.key)}">'
            f'<summary class="{grid}">{"".join(cells)}</summary>'
            f'<div class="er-ft-detail">{detail}</div></details>'
        )
    return f'<div class="er-ft"><div class="er-ft-head {grid}">{head}</div>{"".join(rows)}</div>'


# --- timeline (Company page) -----------------------------------------------

def timeline_html(entries: list[FeedEntry], *, issuer_id: str | None = None) -> str:
    items = []
    for entry in entries:
        css = _TIER_CLASS.get(entry.tier, "background")
        meta = " ".join([
            f'<span class="er-tl-date">{esc(short_date(entry.day).upper())}</span>',
            f'<span class="er-tl-tier er-tl-tier-{css}">{esc(TIER_SHORT_LABELS.get(entry.tier, "").upper())}</span>',
            f'<span class="er-tl-source">{esc(KIND_LABELS[entry.kind].upper())} · {esc(entry.source_label.upper())}</span>'
            if entry.kind != KIND_RELEASE else
            f'<span class="er-tl-source">{esc(KIND_LABELS[entry.kind].upper())} · {esc(entry.publisher.upper())}</span>',
        ])
        link = ""
        if entry.url:
            label = "Open original filing" if entry.is_filing else "Open original source"
            link = f'<a class="er-tl-link" href="{esc(entry.url)}" target="_blank" rel="noopener noreferrer">{label} ↗</a>'
        quote = ""
        if entry.quote_text and entry.kind != KIND_RELEASE:
            quote = f'<blockquote class="er-tl-quote">{cjk_html(entry.quote_text, entry.quote_language)}</blockquote>'
        items.append(
            f'<div class="er-tl-item er-tl-item-{css}"><span class="er-tl-dot"></span>'
            f'<div class="er-tl-meta">{meta}</div>'
            f'<div class="er-tl-headline">{cjk_html(entry.headline, entry.headline_language)}</div>'
            f"{quote}{_also_on_html(entry, issuer_id)}{link}</div>"
        )
    return f'<div class="er-tl">{"".join(items)}</div>'


# --- headline list (Today) -------------------------------------------------

def headline_list_html(entries: list[FeedEntry]) -> str:
    rows = []
    for entry in entries:
        kind_text = entry.source_label if entry.kind == KIND_FILING else KIND_LABELS[entry.kind]
        chips = tier_chip_html(entry.tier) + f'<span class="er-kind-chip">{esc(kind_text.upper())}</span>'
        if entry.themes:
            chips += f'<a class="er-hl-theme" href="{esc(theme_href(entry.themes[0]))}" target="_self">{esc(theme_display_name(entry.themes[0]))}</a>'
        if entry.issuer is not None:
            ticker = (
                f'<a class="er-hl-ticker" href="{esc(company_href(entry.issuer))}" target="_self">'
                f"{esc(entry.issuer.primary_ticker or entry.issuer.legal_name)}</a>"
            )
        else:
            ticker = f'<span class="er-hl-ticker">{esc(entry.company_names[0] if entry.company_names else "")}</span>'
        venue = entry.publisher if entry.kind != KIND_RELEASE else (entry.publisher or KIND_LABELS[KIND_RELEASE])
        target = esc(entry.url) if entry.url else ""
        headline = cjk_html(entry.headline, entry.headline_language)
        headline_html = (
            f'<a class="er-hl-headline" href="{target}" target="_blank" rel="noopener noreferrer">{headline}</a>'
            if target else f'<span class="er-hl-headline">{headline}</span>'
        )
        rows.append(
            '<div class="er-hl-row">'
            f'<div class="er-hl-date">{esc(short_date(entry.day).upper())}</div>'
            f'<div class="er-hl-body"><div class="er-hl-chips">{chips}</div>{headline_html}</div>'
            f'<div class="er-hl-side">{ticker}<span class="er-hl-venue">{esc(venue)}</span></div>'
            "</div>"
        )
    return f'<div class="er-hl">{"".join(rows)}</div>'

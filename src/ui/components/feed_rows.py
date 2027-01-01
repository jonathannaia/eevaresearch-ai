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

WHAT A ROW SAYS ABOUT ITS SOURCE (design/EVIDENCE_RULES.md). An EDGAR
filing's excerpt is the filing's own text and is labelled "Fact ·
verbatim". A DART or EDINET filing's excerpt is a DeepL translation and
is labelled "Machine translation (DeepL) · not the filing's own words",
with the original language and a way to the original filing; it is
never called verbatim. The exact filed figure Eeva composes from a
filing's field table is its own line, "From the filing's field table",
never inside the quote. An editorial story's excerpt is what the
publisher's feed supplied, labelled with the publisher. An issuer
release carries an Eeva summary, labelled "Summary" — never presented
as a quotation. These labels are the whole point of the expansion, so
they are decided here once rather than per page.

LINKS. Company and theme cells link to the detail pages with plain
anchors (`company?issuer=…`, `theme?slug=…`) because they sit inside
one HTML block, where st.page_link cannot go. That is a full page load
rather than a client-side switch; the session's sign-in survives it
(it is cookie-backed), per-session widget state does not.
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import quote

from src.config.issuer_registry import SEED_ISSUERS, source_name_for_seed_issuer
from src.logic import evidence_labels
from src.logic.daily_news_grouping import FeedSlot, group_feed_slots, published_at_of
from src.logic.formatting import local_date
from src.logic.source_link import public_source_url
from src.logic.theme_taxonomy import theme_display_name
from src.models.daily_news_models import (
    EXCERPT_ORIGIN_MACHINE_TRANSLATION,
    EditorialStory,
    NewsMaterialityTier,
    NewsStory,
)
from src.models.issuer import Issuer
from src.ui.components.primitives import cjk_html, esc, field_note_html as _field_note_lines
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


def display_ticker(issuer: Issuer) -> str:
    """The public code a reader would recognise: EDINET's 5-character
    securities code in its 4-digit public form (80350 -> 8035), exactly
    as the Theses page shows it; every other venue's ticker as held."""
    from src.logic import filing_display

    code = issuer.primary_ticker or ""
    if code and source_name_for_seed_issuer(issuer) == filing_display.EDINET_SOURCE_NAME:
        code = filing_display.edinet_display_securities_code(code) or code
    return code or issuer.legal_name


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
    #: The bridge's own card label for a filing ("Amendment", "Financing"),
    #: when it gave one. None for news and releases.
    filing_label: str | None = None
    #: True when quote_text is a machine translation (a DART or EDINET
    #: filing). The quote is then labelled as one and never as verbatim.
    quote_is_machine_translation: bool = False
    #: The language the original filing is in ("Korean", "Japanese")
    #: when quote_text is a translation of it.
    original_language: str | None = None
    #: How to find the original when the link cannot open the document
    #: itself (EDINET: "EDINET document ID S100XXXX").
    original_locator: str | None = None
    #: Text Eeva composed from the filing's field table (the exact filed
    #: figure), shown as its own line, never inside the quote.
    field_note: str | None = None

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
        # Only a real excerpt of the publisher's own text goes under the
        # publisher's name; a fallback row shows no summary (G-H1).
        summary = evidence_labels.publisher_summary_text(item.eeva_summary, item.is_fallback_summary)
        return FeedEntry(
            key=item.id, kind=row_kind, tier=tier,
            published_at=(source.published_at if source else "") or "",
            headline=headline, headline_language=language,
            company_names=(item.company_name,), issuer=issuer,
            publisher=source.publisher if source else "",
            source_label=KIND_LABELS[KIND_RELEASE],
            themes=tuple(themes),
            quote_label=evidence_labels.publisher_summary_label(source.publisher) if (source and summary) else None,
            quote_text=summary if source else None, quote_language=None,
            url=source.url if source else "",
            related=related,
        )

    companies = tuple(item.matched_companies or ())
    issuer = next((found for found in (issuer_for_name(name) for name in companies) if found is not None), None)
    translated = False
    original_language = None
    original_locator = None
    field_note = None
    url = item.source_url or ""
    if row_kind == KIND_FILING:
        label = _filing_label(item)
        source_label = f"{item.publisher} · {label}" if label else item.publisher
        translated = evidence_labels.filing_excerpt_origin(item) == EXCERPT_ORIGIN_MACHINE_TRANSLATION
        if translated:
            quote_label = evidence_labels.FILING_MACHINE_TRANSLATION_LABEL
            original_language = evidence_labels.filing_original_language(item.source_feed_id)
        else:
            quote_label = evidence_labels.verbatim_filing_label(item.publisher)
        if item.source_feed_id == evidence_labels.EDINET_FEED_ID:
            doc_id = evidence_labels.edinet_document_id(item.source_url)
            original_locator = f"EDINET document ID {doc_id}" if doc_id else None
        field_note = item.field_note or None
        # EDINET's stored link is its key-required API host, which a
        # browser cannot open (design/EVIDENCE_RULES.md, G-H9).
        url = public_source_url(url) or ""
    else:
        label = None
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
        url=url,
        related=related,
        filing_label=label,
        quote_is_machine_translation=translated and bool(item.excerpt),
        original_language=original_language if item.excerpt else None,
        original_locator=original_locator,
        field_note=field_note,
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


def entries_for_events(events, *, historical_releases: bool = False) -> list[FeedEntry]:
    """One row per event (src/logic/signal_events.py), in the order
    given: the lead is the row, under the event's tier; every other
    member is a related link under it, with its own tier. The Feed's
    rows, Today's High list and their counts all come from here."""
    entries: list[FeedEntry] = []
    for event in events:
        lead_kind, lead = event.primary
        others = tuple(build_entry(kind, item, event.tier_of(item)) for kind, item in event.secondary)
        entries.append(build_entry(lead_kind, lead, event.tier, related=others))
    if historical_releases:
        entries = [
            dataclasses.replace(entry, source_label=f"{entry.source_label} · Historical")
            if entry.kind == KIND_RELEASE else entry
            for entry in entries
        ]
    return entries


def related_label(entry: FeedEntry) -> str:
    """"+N related releases" for one issuer's batch of releases, "+N more
    reports" for one event's other coverage, "Related" otherwise."""
    count = len(entry.related)
    if entry.kind == KIND_RELEASE and all(other.kind == KIND_RELEASE for other in entry.related):
        return f"+{count} related release" + ("" if count == 1 else "s")
    if entry.kind != KIND_RELEASE and all(other.kind != KIND_RELEASE for other in entry.related):
        return f"+{count} more report" + ("" if count == 1 else "s")
    return "Related"


def _slot_time(slot: FeedSlot) -> str:
    return max(published_at_of(kind, item) for kind, item in slot.members)


def entries_for_buckets(buckets, *, historical_releases: bool = False) -> list[FeedEntry]:
    """One newest-first list across tier buckets, each bucket being the
    (kind, item) pairs build_signals_feed() already admitted at that
    tier. Grouping happens inside each bucket — exactly where the Feed
    has always grouped — so a grouped row can never pull in a member
    from a tier that was not selected; the slots are then interleaved
    by time. `historical_releases` marks issuer rows that came from the
    per-company stale-feed fallback, as the Cards view's badge does."""
    tier_by_id: dict[int, NewsMaterialityTier] = {}
    slots: list[FeedSlot] = []
    for tier, items in buckets:
        for _, item in items:
            tier_by_id[id(item)] = tier
        slots.extend(group_feed_slots(tuple(items)))
    slots.sort(key=_slot_time, reverse=True)
    entries = entries_from_slots(slots, lambda item: tier_by_id[id(item)])
    if historical_releases:
        entries = [
            dataclasses.replace(entry, source_label=f"{entry.source_label} · Historical")
            if entry.kind == KIND_RELEASE else entry
            for entry in entries
        ]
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
        label = display_ticker(entry.issuer)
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


def original_filing_html(entry: FeedEntry) -> str:
    """Under a machine-translated quote: the original's language and the
    way to it — a link to the filing, plus the document id where the
    link can only reach the portal (EDINET). Empty for anything else."""
    if not entry.quote_is_machine_translation:
        return ""
    language = f" ({esc(entry.original_language)})" if entry.original_language else ""
    parts = []
    if entry.url:
        parts.append(
            f'<a href="{esc(entry.url)}" target="_blank" rel="noopener noreferrer">Open the original filing ↗</a>'
        )
    if entry.original_locator:
        parts.append(esc(entry.original_locator))
    if not parts:
        return f'<div class="er-row-original">Original{language}: link unavailable</div>'
    return f'<div class="er-row-original">Original{language}: {" · ".join(parts)}</div>'


def field_note_html(entry: FeedEntry) -> str:
    """The figure Eeva composed from the filing's field table, on its
    own line and under its own label — never inside the quote."""
    if not entry.field_note:
        return ""
    return (
        f'<div class="er-row-field-note"><div class="er-row-quote-label">{esc(evidence_labels.FIELD_TABLE_LABEL)}</div>'
        f'<div class="er-row-field-note-text">{_field_note_lines(entry.field_note)}</div></div>'
    )


def _quote_html(entry: FeedEntry) -> str:
    if not entry.quote_text:
        return field_note_html(entry)
    if entry.quote_is_machine_translation:
        # Not the serif "quotation" face: this is not the filing's words.
        quote_class = "er-row-quote er-row-quote-translation"
    elif entry.kind != KIND_RELEASE:
        quote_class = "er-row-quote er-row-quote-serif"
    else:
        quote_class = "er-row-quote"
    return (
        f'<div class="{quote_class}"><div class="er-row-quote-label">{esc(entry.quote_label or "")}</div>'
        f'<div class="er-row-quote-text">{cjk_html(entry.quote_text, entry.quote_language)}</div>'
        f"{original_filing_html(entry)}</div>"
        f"{field_note_html(entry)}"
    )


def _related_html(entry: FeedEntry) -> str:
    if not entry.related:
        return ""
    links = " · ".join(
        f'<a href="{esc(other.url)}" target="_blank" rel="noopener noreferrer">{esc(other.headline)}</a>'
        f' <span class="er-row-muted">({esc(other.publisher)})</span>'
        for other in entry.related
    )
    return f'<div class="er-row-related">{esc(related_label(entry))}: {links}</div>'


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
        if entry.quote_text and entry.kind == KIND_FILING:
            if entry.quote_is_machine_translation:
                # A translation is not a quotation: no blockquote.
                quote = (
                    f'<div class="er-tl-translation"><div class="er-tl-label">{esc(entry.quote_label or "")}</div>'
                    f'<div class="er-tl-translation-text">{cjk_html(entry.quote_text, entry.quote_language)}</div>'
                    f"{original_filing_html(entry)}</div>"
                )
            else:
                quote = (
                    f'<div class="er-tl-label">{esc(entry.quote_label or "")}</div>'
                    f'<blockquote class="er-tl-quote">{cjk_html(entry.quote_text, entry.quote_language)}</blockquote>'
                )
        if entry.kind == KIND_FILING and entry.field_note:
            quote += (
                f'<div class="er-tl-field-note"><div class="er-tl-label">{esc(evidence_labels.FIELD_TABLE_LABEL)}</div>'
                f"{_field_note_lines(entry.field_note)}</div>"
            )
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
        kind_text = KIND_LABELS[entry.kind] + (f" · {entry.filing_label}" if entry.filing_label else "")
        chips = tier_chip_html(entry.tier) + f'<span class="er-kind-chip">{esc(kind_text.upper())}</span>'
        if entry.themes:
            chips += f'<a class="er-hl-theme" href="{esc(theme_href(entry.themes[0]))}" target="_self">{esc(theme_display_name(entry.themes[0]))}</a>'
        if entry.issuer is not None:
            ticker = (
                f'<a class="er-hl-ticker" href="{esc(company_href(entry.issuer))}" target="_self">'
                f"{esc(display_ticker(entry.issuer))}</a>"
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
            f'<div class="er-hl-body"><div class="er-hl-chips">{chips}</div>{headline_html}{_related_html(entry)}</div>'
            f'<div class="er-hl-side">{ticker}<span class="er-hl-venue">{esc(venue)}</span></div>'
            "</div>"
        )
    return f'<div class="er-hl">{"".join(rows)}</div>'

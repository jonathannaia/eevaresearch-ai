"""One event = one card (Signals selection fix, design/DECISIONS.md
2026-12-18). Pure, Streamlit-free, display only: nothing here reads or
writes a store, changes a tier or drops an item.

Input: every (kind, item, tier) the feed selected, kind being "issuer"
(a company's own release) or "editorial" (news and filings). Output:
SignalEvents, each one card, newest first. Every input item is in
exactly one event.

Every grouping is deliberately conservative ("when unsure, don't
group"), and every lead follows one rule: the highest-tier member first,
then a filing, then the earliest published, so a card never leads with a
headline from a lower tier than its own.

1. Issuer lane, one batch. Releases from the same company published
   within ISSUER_BATCH_MINUTES (30) of each other are one card:
   production's Nidec earnings batch of 2026-12-16. Releases further
   apart on the same day stay separate cards. A batch never spans more
   than 30 minutes, so no chain of releases can stretch it. Among
   releases of the top tier, the most specific leads (a timely-disclosure
   notice over the results deck over the financial statements summary,
   read from the release's own materiality reasons), then the earliest.
   The others are "related releases" on the card.

2. Editorial lane, a cross-outlet cluster. Two stories are one event
   only when ALL of these hold:
     - the same tracked companies (identical, non-empty matched sets:
       items from different tracked companies are never merged);
     - published within CLUSTER_WINDOW_HOURS (48) of each other;
     - their headlines share a money figure after normalising
       ($133bn = $133 billion = $133B = $133 bil.; ₩504.0bn = 504
       billion won). Only amounts stated with a magnitude (million or
       more) count: "$5 per GPU-hour" is a price, not an event figure.
   A cluster grows only while every member still shares one figure with
   every other member and the whole cluster spans at most 48 hours, so
   A-B-C chains through different figures never form. Two filings never
   cluster with each other: each is its own disclosure (two contract
   amendments can share the amount one of them replaced).
   Stored duplicate_of_story_id links are untouched: the caller never
   passes a linked duplicate, and the card still lists them as related
   coverage.

3. Cross-lane: a release and a write-up of the same announcement, by
   src/logic/daily_news_grouping.describes_same_announcement (unchanged),
   applied to the two events' leads when both events have the same
   tier. One editorial event per release, closest in time. The release
   leads.

An event's tier is its highest member's tier. Events are ordered by
their newest member, then the lead's id.

The clock (ordering_instant): an item's own published_at when it has a
time. An item with a date but no time (a DART or EDGAR filing, a
Japanese issuer's dated notice) is placed at the time Eeva first
retrieved it, capped at the end of that date in the source's home time
zone. That instant is used ONLY to order, batch and cluster; the date
shown on the card stays the item's own date, and no time is ever shown
for it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from decimal import Decimal, InvalidOperation
from typing import Callable
from zoneinfo import ZoneInfo

from src.logic.daily_news_grouping import describes_same_announcement
from src.models.daily_news_models import EditorialStory, NewsMaterialityTier, NewsStory
from src.models.published_date import published_instant

ISSUER_KIND = "issuer"
EDITORIAL_KIND = "editorial"

GROUP_ISSUER_BATCH = "issuer_batch"
GROUP_EDITORIAL_MONEY = "editorial_money_figure"
GROUP_CROSS_LANE = "release_and_coverage"
GROUP_SINGLE = "single"

CLUSTER_WINDOW_HOURS = 48
ISSUER_BATCH_MINUTES = 30

_TIER_RANK = {
    NewsMaterialityTier.HIGH_SIGNAL: 2,
    NewsMaterialityTier.WATCHLIST: 1,
    NewsMaterialityTier.BACKGROUND: 0,
}

#: An issuer's home market time zone, for the end of a date-only release's day.
REGION_TIMEZONES: dict[str, str] = {"US": "America/New_York", "KR": "Asia/Seoul", "JP": "Asia/Tokyo"}
#: A filing system's time zone, for the end of a date-only filing's day.
FILING_FEED_TIMEZONES: dict[str, str] = {
    "filing-opendart": "Asia/Seoul", "filing-edinet": "Asia/Tokyo", "filing-sec-edgar": "America/New_York",
}

_FILING_FEED_PREFIX = "filing"

Item = NewsStory | EditorialStory
_NEVER = datetime.min.replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class SignalEvent:
    """One card. `members` is (kind, item) pairs, lead first; `tiers`
    holds each member's own tier and `instants` its ordering instant
    (ordering_instant()), in the same order."""

    tier: NewsMaterialityTier
    members: tuple[tuple[str, Item], ...]
    tiers: tuple[NewsMaterialityTier, ...]
    grouping: str = GROUP_SINGLE
    #: The shared normalised money figure of an editorial cluster.
    figure: str | None = None
    instants: tuple[datetime | None, ...] = ()

    @property
    def primary(self) -> tuple[str, Item]:
        return self.members[0]

    @property
    def lead(self) -> Item:
        return self.members[0][1]

    @property
    def secondary(self) -> tuple[tuple[str, Item], ...]:
        return self.members[1:]

    @property
    def is_group(self) -> bool:
        return len(self.members) > 1

    def tier_of(self, item: Item) -> NewsMaterialityTier:
        for (_, member), tier in zip(self.members, self.tiers):
            if member is item:
                return tier
        raise KeyError(getattr(item, "id", item))

    @property
    def sort_instant(self) -> datetime:
        """Where the card sits: its newest member's ordering instant."""
        return max((at for at in self.instants if at is not None), default=_NEVER)

    @property
    def position_member(self) -> tuple[str, Item]:
        """The member whose instant places the card."""
        if not self.instants:
            return self.primary
        index = max(range(len(self.members)), key=lambda i: self.instants[i] or _NEVER)
        return self.members[index]

    @property
    def published_at(self) -> str:
        """The position member's OWN published_at, as stored (a date
        stays a date): what the card's date divider shows."""
        return published_at_of(*self.position_member)


def published_at_of(kind: str, item: Item) -> str:
    if kind == ISSUER_KIND:
        return item.sources[0].published_at if item.sources else ""
    return item.published_at or ""


def retrieved_at_of(kind: str, item: Item) -> str:
    if kind == ISSUER_KIND:
        return item.sources[0].retrieved_at if item.sources else ""
    return item.retrieved_at or ""


def is_filing(kind: str, item: Item) -> bool:
    return kind == EDITORIAL_KIND and (getattr(item, "source_feed_id", "") or "").startswith(_FILING_FEED_PREFIX)


_BARE_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_COMPACT_DATE = re.compile(r"^\d{8}$")


def date_only(value: str | None) -> date | None:
    """The date of a published_at that carries a date and no time."""
    text = (value or "").strip()
    try:
        if _BARE_DATE.match(text):
            return date.fromisoformat(text)
        if _COMPACT_DATE.match(text):
            return date(int(text[:4]), int(text[4:6]), int(text[6:]))
    except ValueError:
        return None
    return None


def ordering_instant(published_at: str | None, retrieved_at: str | None, zone: tzinfo | None) -> datetime | None:
    """The instant an item is ordered, batched and clustered by. Never
    displayed.

    A timestamp is itself (naive = UTC). A date with no time is the
    moment Eeva first retrieved the item, capped at the end of that date
    in `zone` (UTC when unknown); with no readable retrieval time, the
    start of that date. None when nothing can be read."""
    day = date_only(published_at)
    if day is None:
        return published_instant(published_at)
    zone = zone or timezone.utc
    start = datetime.combine(day, time.min, tzinfo=zone)
    end = start + timedelta(days=1) - timedelta(microseconds=1)
    retrieved = published_instant(retrieved_at) if date_only(retrieved_at) is None else None
    if retrieved is None:
        return start.astimezone(timezone.utc)
    return min(retrieved, end).astimezone(timezone.utc)


def _zone_for(kind: str, item: Item, region_for_company: Callable[[str], str | None]) -> tzinfo | None:
    if kind == ISSUER_KIND:
        region = region_for_company(item.company_name) if item.company_name else None
        name = REGION_TIMEZONES.get(region or "")
    else:
        name = FILING_FEED_TIMEZONES.get(getattr(item, "source_feed_id", "") or "")
    return ZoneInfo(name) if name else None


# --- money figures -----------------------------------------------------------

_CURRENCY_BY_TOKEN = {
    "$": "USD", "us$": "USD", "usd": "USD", "dollar": "USD", "dollars": "USD",
    "₩": "KRW", "krw": "KRW", "won": "KRW",
    "¥": "JPY", "jpy": "JPY", "yen": "JPY",
    "€": "EUR", "eur": "EUR", "euro": "EUR", "euros": "EUR",
    "£": "GBP", "gbp": "GBP",
}
_MAGNITUDES = {
    "trillion": 12, "tril": 12, "tn": 12,
    "billion": 9, "bil": 9, "bln": 9, "bn": 9, "b": 9,
    "million": 6, "mil": 6, "mln": 6, "mn": 6, "m": 6,
}
_NUMBER = r"(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_MAGNITUDE = r"(?P<mag>trillion|tril\.?|tn|billion|bil\.?|bln|bn|b|million|mil\.?|mln|mn|m)"
# "$133bn", "$133 billion", "$133B", "$133 bil.", "US$96 bln", "₩504.0bn",
# "$200M-plus", "KRW 1.2 trillion". The magnitude must end the word.
_PREFIXED_MONEY = re.compile(
    r"(?P<cur>US\$|\$|₩|¥|€|£|\b(?:USD|KRW|JPY|EUR|GBP))\s?" + _NUMBER + r"\s?-?" + _MAGNITUDE + r"(?![a-z])",
    re.IGNORECASE,
)
# "591.9 Billion Won", "3 trillion yen", "1.2 billion dollars".
_SUFFIXED_MONEY = re.compile(
    _NUMBER + r"\s?(?P<mag>trillion|billion|million)\s+(?P<cur>won|yen|dollars?|euros?)\b",
    re.IGNORECASE,
)


def _amount_key(currency: str, number: str, magnitude: str) -> str | None:
    exponent = _MAGNITUDES.get(magnitude.lower().rstrip("."))
    if exponent is None:
        return None
    try:
        value = Decimal(number.replace(",", "")) * (Decimal(10) ** exponent)
    except InvalidOperation:
        return None
    integral = value.to_integral_value()
    text = str(int(integral)) if value == integral else format(value.normalize(), "f")
    return f"{currency}:{text}"


def money_figures(text: str | None) -> frozenset[str]:
    """Normalised money figures in `text`, as "CUR:amount-in-units".
    Only a currency-marked amount with a magnitude of a million or more
    counts. Pure."""
    if not text:
        return frozenset()
    found: set[str] = set()
    for match in _PREFIXED_MONEY.finditer(text):
        currency = _CURRENCY_BY_TOKEN[match.group("cur").lower()]
        key = _amount_key(currency, match.group("num"), match.group("mag"))
        if key:
            found.add(key)
    for match in _SUFFIXED_MONEY.finditer(text):
        currency = _CURRENCY_BY_TOKEN[match.group("cur").lower()]
        key = _amount_key(currency, match.group("num"), match.group("mag"))
        if key:
            found.add(key)
    return frozenset(found)


# --- issuer batches ----------------------------------------------------------


def release_specificity(story: NewsStory) -> int:
    """Higher is more specific. A timely-disclosure notice or any other
    event release (2) over the results announcement or deck (1) over the
    financial statements summary / statutory report (0), read from the
    release's own stored materiality reasons."""
    reasons = tuple(story.materiality_reasons or ())
    periodic = [r for r in reasons if r.startswith("formal_earnings_materials:")]
    if not periodic or any(r.startswith("timely_disclosure:") for r in reasons):
        return 2
    if any(("statements summary" in r) or ("securities report" in r) for r in periodic):
        return 0
    return 1


def _issuer_events(entries: list) -> list[SignalEvent]:
    """`entries` are ((kind, story), tier, instant). Per company, in time
    order, a batch takes each next release while it is within
    ISSUER_BATCH_MINUTES of the batch's FIRST release."""
    window = timedelta(minutes=ISSUER_BATCH_MINUTES)
    by_company: dict[str, list] = {}
    events: list[SignalEvent] = []
    for entry in entries:
        (_, story), _, instant = entry
        if instant is None or not story.company_name:
            events.append(_event((entry,), GROUP_SINGLE))
        else:
            by_company.setdefault(story.company_name, []).append(entry)
    for members in by_company.values():
        members.sort(key=lambda entry: (entry[2], entry[0][1].id))
        batch: list = []
        for entry in members:
            if batch and entry[2] - batch[0][2] > window:
                events.append(_batch_event(batch))
                batch = []
            batch.append(entry)
        if batch:
            events.append(_batch_event(batch))
    return events


def _batch_event(batch: list) -> SignalEvent:
    def lead_key(entry):
        (_, story), tier, instant = entry
        return (-_TIER_RANK[tier], -release_specificity(story), instant, story.id)

    ordered = sorted(batch, key=lead_key)
    return _event(tuple(ordered), GROUP_ISSUER_BATCH if len(ordered) > 1 else GROUP_SINGLE)


# --- editorial money-figure clusters ----------------------------------------


@dataclass
class _Cluster:
    members: list
    companies: frozenset[str]
    figures: frozenset[str]
    earliest: datetime
    latest: datetime
    filings: int


def _editorial_events(entries: list) -> list[SignalEvent]:
    """`entries` are ((kind, story), tier, instant)."""
    clusters: list[_Cluster] = []
    owner: dict[int, _Cluster] = {}
    clusterable: list[tuple[int, datetime, frozenset[str], frozenset[str], bool, str]] = []
    singles = []
    for index, entry in enumerate(entries):
        (kind, story), _, instant = entry
        companies = frozenset(story.matched_companies or ())
        figures = money_figures(story.headline)
        if not companies or not figures or instant is None:
            singles.append(entry)
            continue
        filing = is_filing(kind, story)
        cluster = _Cluster([entry], companies, figures, instant, instant, int(filing))
        clusters.append(cluster)
        owner[index] = cluster
        clusterable.append((index, instant, companies, figures, filing, story.id))

    window = timedelta(hours=CLUSTER_WINDOW_HOURS)
    candidate_pairs = []
    for a in range(len(clusterable)):
        for b in range(a + 1, len(clusterable)):
            ia, ta, ca, fa, filing_a, id_a = clusterable[a]
            ib, tb, cb, fb, filing_b, id_b = clusterable[b]
            if ca != cb or not (fa & fb) or (filing_a and filing_b) or abs(ta - tb) > window:
                continue
            candidate_pairs.append((abs(ta - tb), id_a, id_b, ia, ib))
    candidate_pairs.sort()
    for _, _, _, ia, ib in candidate_pairs:
        left, right = owner[ia], owner[ib]
        if left is right:
            continue
        shared = left.figures & right.figures
        earliest, latest = min(left.earliest, right.earliest), max(left.latest, right.latest)
        if not shared or latest - earliest > window or left.filings + right.filings > 1:
            continue
        left.members.extend(right.members)
        left.figures, left.earliest, left.latest = shared, earliest, latest
        left.filings += right.filings
        for index, cluster in owner.items():
            if cluster is right:
                owner[index] = left
        clusters.remove(right)

    events = [_event((entry,), GROUP_SINGLE) for entry in singles]
    for cluster in clusters:
        if len(cluster.members) == 1:
            events.append(_event(tuple(cluster.members), GROUP_SINGLE))
            continue
        ordered = sorted(cluster.members, key=_editorial_lead_key)
        events.append(_event(tuple(ordered), GROUP_EDITORIAL_MONEY, figure=min(cluster.figures)))
    return events


def _editorial_lead_key(entry):
    """The highest tier first, then a filing, then the earliest."""
    (kind, story), tier, instant = entry
    return (-_TIER_RANK[tier], 0 if is_filing(kind, story) else 1, instant, story.id)


# --- assembly ----------------------------------------------------------------


def _event(members: tuple, grouping: str, figure: str | None = None) -> SignalEvent:
    """`members` are ((kind, item), tier, instant), lead first."""
    tiers = tuple(tier for _, tier, _ in members)
    top = max(tiers, key=_TIER_RANK.__getitem__)
    return SignalEvent(
        tier=top, members=tuple(pair for pair, _, _ in members), tiers=tiers, grouping=grouping, figure=figure,
        instants=tuple(instant for _, _, instant in members),
    )


def _sort_key(event: SignalEvent):
    return (event.sort_instant, event.lead.id)


def _pair_across_lanes(issuer_events: list[SignalEvent], editorial_events: list[SignalEvent]) -> list[SignalEvent]:
    claimed: set[int] = set()
    out: list[SignalEvent] = []
    for issuer_event in sorted(issuer_events, key=_sort_key, reverse=True):
        issuer_at = issuer_event.instants[0]
        candidates = [
            (index, event) for index, event in enumerate(editorial_events)
            if index not in claimed and event.tier == issuer_event.tier
            and describes_same_announcement(issuer_event.lead, event.lead)
        ]
        if not candidates:
            out.append(issuer_event)
            continue

        def closeness(entry, issuer_at=issuer_at):
            _, event = entry
            at = event.instants[0]
            delta = abs((at - issuer_at).total_seconds()) if at and issuer_at else float("inf")
            return (delta, event.lead.id)

        index, editorial_event = min(candidates, key=closeness)
        claimed.add(index)
        # Same tier on both sides, so the release (which leads) is of the
        # card's tier.
        out.append(SignalEvent(
            tier=issuer_event.tier,
            members=issuer_event.members + editorial_event.members,
            tiers=issuer_event.tiers + editorial_event.tiers,
            grouping=GROUP_CROSS_LANE, figure=editorial_event.figure,
            instants=issuer_event.instants + editorial_event.instants,
        ))
    out.extend(event for index, event in enumerate(editorial_events) if index not in claimed)
    return out


def group_signal_events(
    items: list[tuple[str, Item, NewsMaterialityTier]] | tuple[tuple[str, Item, NewsMaterialityTier], ...],
    region_for_company: Callable[[str], str | None] = lambda name: None,
) -> tuple[SignalEvent, ...]:
    """Every selected (kind, item, tier) into one-card events, newest
    first. `region_for_company` names an issuer's home market ("US",
    "KR", "JP"): the time zone that ends a date-only release's day."""
    issuer, editorial = [], []
    for kind, item, tier in items:
        instant = ordering_instant(
            published_at_of(kind, item), retrieved_at_of(kind, item), _zone_for(kind, item, region_for_company),
        )
        (issuer if kind == ISSUER_KIND else editorial).append(((kind, item), tier, instant))
    events = _pair_across_lanes(_issuer_events(issuer), _editorial_events(editorial))
    events.sort(key=_sort_key, reverse=True)
    return tuple(events)


def events_of_tier(events: tuple[SignalEvent, ...], tier: NewsMaterialityTier) -> tuple[SignalEvent, ...]:
    return tuple(event for event in events if event.tier == tier)

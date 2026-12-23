"""Read-only backtest of the Japan coverage step 1 sources (2026-12-16):
fetches each new source once and prints, per issuer, every item from
the last N days with the tier it would get and why. Nothing is stored,
published or enabled; no poll state is written.

The 16 sources (14 official list pages, 2 feeds) ship DISABLED in
source_registry.JAPAN_NEWS_PAGE_SOURCE_REGISTRY. This answers "what
would each of them publish, at what tier" before any is switched on.

THE SAME PATH, NOT A COPY OF IT. Every step calls what the live
pipeline calls:

  list page: robots.txt, crawl   issuer_news_page.fetch_news_page (no
  delay, parse, scope, layout    hourly limit, no conditional GET, no
  check                          state file: one plain read)
  feed                           rss_atom_client.fetch_entries
  "(PDF: …)" strip               daily_news_pipeline.strip_attachment_size_suffix
  URL gate                       canonical_url.validate_canonical_url
  release-link rule              issuer_news_page.release_link_rejection
  item filter                    the entry's own SourceItemFilter
  7-day title dedupe             dedup.is_duplicate_title, windowed as
                                 the pipeline does for issuer-bound
                                 sources (unbounded for the others)
  tier                           materiality_classification.classify_issuer_story,
                                 headline only where the source is
                                 headline-only; High needs the headline
                                 where the source tiers from it

Not simulated: the 7-day freshness gate and the 5-per-poll cap (a live
poll only ever sees the newest items; the backtest looks back N days on
purpose).

Run (Render Shell, Radar worker, cwd ~/project/src):

    python -m scripts.backtest_japan_news_pages --days 90

Options: --source <source_id> (repeatable) to limit the run,
--show-dropped to list items dropped as out of scope, --fixtures DIR to
read saved copies (<source_id>.html / .xml, optionally .gz) instead of
the network, e.g. tests/fixtures/japan_news_pages."""
from __future__ import annotations

import argparse
import gzip
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

from src.data_access.daily_news import canonical_url, dedup, issuer_news_page, rss_atom_client
from src.data_access.daily_news.daily_news_pipeline import (
    _classification_text,
    _parse_utc_datetime,
    strip_attachment_size_suffix,
)
from src.data_access.daily_news.feed_registry import tracked_company_for
from src.data_access.daily_news.materiality_classification import classify_issuer_story, issuer_name_forms
from src.data_access.daily_news.source_policies import SourceContentPolicy
from src.data_access.daily_news.source_registry import (
    JAPAN_NEWS_PAGE_SOURCE_REGISTRY,
    DailyNewsSourceEntry,
    SourceFormat,
    to_daily_news_feed_source,
)
from src.models.daily_news_models import NewsMaterialityTier, SourceClass
from src.models.published_date import calendar_date_of

TIER_LABELS = {
    NewsMaterialityTier.HIGH_SIGNAL: "High",
    NewsMaterialityTier.WATCHLIST: "Early",
    NewsMaterialityTier.BACKGROUND: "Background",
}
_DEDUPE_WINDOW = timedelta(days=7)


@dataclass(frozen=True)
class ItemOutcome:
    published_at: str  # ISO, as the story would store it
    title: str
    link: str
    tier: str | None  # "High" / "Early" / "Background", or None when suppressed
    reasons: tuple[str, ...]  # tier reasons, or the suppression reason


@dataclass
class SourceOutcome:
    source_id: str
    issuer_name: str
    url: str
    fetch_line: str
    failed: bool = False
    items: list[ItemOutcome] = field(default_factory=list)
    dropped: list[tuple[str, str]] = field(default_factory=list)  # (title, reason) — out of scope

    def counts(self) -> dict[str, int]:
        result = {"High": 0, "Early": 0, "Background": 0, "suppressed": 0}
        for item in self.items:
            result[item.tier or "suppressed"] += 1
        return result


def evaluate_entries(
    entry: DailyNewsSourceEntry, entries: Iterable[rss_atom_client.RawFeedEntry], *, days: int, now: datetime,
) -> list[ItemOutcome]:
    """Pure: the pipeline's gates and tiering over already-fetched
    entries, oldest first so the title dedupe sees items in time order."""
    source = to_daily_news_feed_source(entry)
    company = tracked_company_for(entry.issuer_name or "")
    ticker = company.krx_code if company is not None else None
    headline_only = entry.content_policy == SourceContentPolicy.HEADLINE_LINK_DATE_ONLY
    shared_paths = entry.news_page.shared_link_paths if entry.news_page is not None else ()
    cutoff = now - timedelta(days=days)

    dated: list[tuple[datetime, rss_atom_client.RawFeedEntry]] = []
    outcomes: list[ItemOutcome] = []
    for raw in entries:
        published = _parse_utc_datetime(raw.published_at) if raw.published_at else None
        if published is None:
            outcomes.append(ItemOutcome(raw.published_at, raw.title, raw.link, None, ("Missing or unparsable date",)))
            continue
        listed_day = calendar_date_of(raw.published_at)
        # A list page's item is in the window by its calendar date.
        if (listed_day < cutoff.date()) if listed_day is not None else (published < cutoff):
            continue
        dated.append((published, raw))
    dated.sort(key=lambda pair: pair[0])

    published_titles: list[tuple[str, datetime]] = []
    for published, raw in dated:
        title = strip_attachment_size_suffix(raw.title)
        if not canonical_url.validate_canonical_url(raw.link, source.canonical_domains, source.feed_url, shared_paths):
            outcomes.append(ItemOutcome(raw.published_at, title, raw.link, None, ("No valid canonical source URL",)))
            continue
        if source.news_page is not None:
            release_rejection = issuer_news_page.release_link_rejection(raw.link, source.news_page)
            if release_rejection is not None:
                outcomes.append(ItemOutcome(raw.published_at, title, raw.link, None, (release_rejection,)))
                continue
        if source.item_filter is not None:
            rejection = source.item_filter.rejection(raw.link, title)
            if rejection is not None:
                outcomes.append(ItemOutcome(raw.published_at, title, raw.link, None, (f"Not an IR item: {rejection}",)))
                continue
        nearby = [
            (source.company_name, earlier) for earlier, earlier_dt in published_titles
            if not source.issuer_bound or abs(earlier_dt - published) <= _DEDUPE_WINDOW
        ]
        if dedup.is_duplicate_title(nearby, source.company_name, title):
            window = "within 7 days" if source.issuer_bound else "earlier"
            outcomes.append(ItemOutcome(raw.published_at, title, raw.link, None, (f"Duplicate title ({window})",)))
            continue
        excerpt = None if headline_only else raw.summary
        tier, reasons = classify_issuer_story(
            title, _classification_text(excerpt), SourceClass.OFFICIAL_COMPANY,
            issuer_names=issuer_name_forms(source.company_name, ticker), source_is_issuer_bound=source.issuer_bound,
        )
        published_titles.append((title, published))
        outcomes.append(ItemOutcome(raw.published_at, title, raw.link, TIER_LABELS[tier], tuple(reasons)))
    outcomes.sort(key=lambda item: item.published_at, reverse=True)
    return outcomes


class _FixtureResponse:
    def __init__(self, url: str, body: bytes, status: int = 200) -> None:
        self.url = url
        self.content = body
        self.status_code = status
        self.headers = {"content-type": "text/html; charset=utf-8"}


def read_fixture(fixtures: Path, stem: str) -> bytes:
    """<stem> or <stem>.gz (the repo's test fixtures are gzipped)."""
    plain = fixtures / stem
    if plain.exists():
        return plain.read_bytes()
    return gzip.decompress((fixtures / f"{stem}.gz").read_bytes())


def _fixture_hooks(body: bytes, page_url: str) -> issuer_news_page.FetchHooks:
    def get(url: str, **_kwargs):
        if url.endswith("/robots.txt"):
            return _FixtureResponse(url, b"", 404)
        return _FixtureResponse(page_url, body)
    return issuer_news_page.FetchHooks(get=get, sleep=lambda _s: None)


def run_source(
    entry: DailyNewsSourceEntry, *, days: int, now: datetime, fixtures: Path | None = None,
) -> SourceOutcome:
    outcome = SourceOutcome(entry.source_id, entry.issuer_name or "", entry.canonical_url, fetch_line="")
    if entry.format == SourceFormat.OFFICIAL_HTML_LISTING and entry.news_page is not None:
        hooks = None
        if fixtures is not None:
            hooks = _fixture_hooks(read_fixture(fixtures, f"{entry.source_id}.html"), entry.canonical_url)
        feed_source = to_daily_news_feed_source(entry)
        result, parsed = issuer_news_page.fetch_news_page(
            entry.source_id, entry.canonical_url, entry.news_page, feed_source.canonical_domains, entry.item_filter,
            cache_dir=None, hooks=hooks, respect_interval=False, conditional=False,
        )
        if result.failure_code is not None:
            outcome.failed = True
            detail = f" — {result.note}" if result.note else ""
            outcome.fetch_line = f"NOT READ: {result.failure_code}{detail}. Nothing would be published."
            return outcome
        outcome.dropped = list(result.prefiltered)
        read = len(parsed.items) if parsed else 0
        outcome.fetch_line = (
            f"HTTP {result.http_status}, layout ok: {read} items in scope, {len(result.prefiltered)} dropped as out of scope"
        )
        outcome.items = evaluate_entries(entry, result.entries, days=days, now=now)
        return outcome

    if fixtures is not None:
        import feedparser  # noqa: PLC0415 — fixture mode only

        parsed_feed = feedparser.parse(read_fixture(fixtures, f"{entry.source_id}.xml"))
        entries = tuple(rss_atom_client._to_raw_entry(e) for e in parsed_feed.entries)  # noqa: SLF001 — same parser as live
        result = rss_atom_client.FeedFetchResult(entries=entries, failure_code=None, http_status=200)
    else:
        result = rss_atom_client.fetch_entries(entry.canonical_url)
    if result.failure_code is not None:
        outcome.failed = True
        outcome.fetch_line = f"NOT READ: {result.failure_code}. Nothing would be published."
        return outcome
    outcome.fetch_line = f"HTTP {result.http_status}, feed: {len(result.entries)} items"
    outcome.items = evaluate_entries(entry, result.entries, days=days, now=now)
    return outcome


def render(outcomes: list[SourceOutcome], *, days: int, show_dropped: bool) -> str:
    lines: list[str] = [f"Japan news-page backtest — last {days} days, read-only. Every source below is disabled.", ""]
    totals = {"High": 0, "Early": 0, "Background": 0, "suppressed": 0}
    for outcome in outcomes:
        lines.append(f"== {outcome.issuer_name} — {outcome.source_id}")
        lines.append(f"   {outcome.url}")
        lines.append(f"   {outcome.fetch_line}")
        for item in outcome.items:
            day = item.published_at[:10]
            label = item.tier or "suppressed"
            lines.append(f"   {day}  {label:<10}  {item.title}")
            lines.append(f"               why: {'; '.join(item.reasons) or '(no reason recorded)'}")
            lines.append(f"               {item.link}")
        if not outcome.items and not outcome.failed:
            lines.append(f"   (no items in the last {days} days)")
        if show_dropped and outcome.dropped:
            lines.append(f"   dropped as out of scope ({len(outcome.dropped)}, any date):")
            for title, reason in outcome.dropped:
                lines.append(f"     - {title[:110]} — {reason}")
        counts = outcome.counts()
        for key, value in counts.items():
            totals[key] += value
        lines.append(
            f"   -> High {counts['High']}, Early {counts['Early']}, Background {counts['Background']}, "
            f"suppressed {counts['suppressed']}"
        )
        lines.append("")
    failed = [o.source_id for o in outcomes if o.failed]
    lines.append(
        f"TOTAL ({len(outcomes)} sources): High {totals['High']}, Early {totals['Early']}, "
        f"Background {totals['Background']}, suppressed {totals['suppressed']}"
    )
    lines.append(f"Not read: {', '.join(failed) if failed else 'none'}")
    lines.append(
        "Dates on list pages are the listed calendar day only, stored and shown as that date; "
        "a live poll would publish at most 5 items per source per poll, items up to 7 days old."
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--source", action="append", default=[], help="source_id to include (repeatable)")
    parser.add_argument("--show-dropped", action="store_true")
    parser.add_argument("--fixtures", type=Path, default=None)
    args = parser.parse_args(argv)

    entries = [e for e in JAPAN_NEWS_PAGE_SOURCE_REGISTRY if not args.source or e.source_id in args.source]
    unknown = set(args.source) - {e.source_id for e in JAPAN_NEWS_PAGE_SOURCE_REGISTRY}
    if unknown:
        print(f"Unknown source_id: {', '.join(sorted(unknown))}", file=sys.stderr)
        return 2
    now = datetime.now(timezone.utc)
    outcomes = [run_source(entry, days=args.days, now=now, fixtures=args.fixtures) for entry in entries]
    print(render(outcomes, days=args.days, show_dropped=args.show_dropped))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


"""Issuer news-page source (Japan coverage step 1, 2026-12-16,
design/DECISIONS.md): one generic reader for a company's own English
news-release / IR-news list page, for issuers that publish no usable
feed. Each source is configured by a NewsPageConfig (list URL in the
registry entry, selectors and date formats here), not by code per site.

It yields the same rss_atom_client.FeedFetchResult the RSS lane does,
so everything downstream is the issuer-release lane unchanged: the
source's item filter, the 7-day title dedupe, the "(PDF: …)" strip,
headline-only content policy and classify_issuer_story.

Rules, all fail closed:

- Headline = the item's own English title, verbatim. The only edits are
  deletions: collapsing whitespace, and a trailing file-size label the
  config names (e.g. "[110 KB/PDF]"). Japanese-only items are skipped,
  never translated: a title in Japanese script, or an item the page
  itself marks "Japanese only".
- Layout check. If the page yields no items, or any listed item lacks a
  title, a link or a parseable date, nothing from the page is published
  and a named warning is logged. Likewise if an item in scope links to a
  host the source does not approve. An item out of scope (another
  category, Japanese-only, supporting material per the item filter) is
  dropped whatever its link.
- No machine translation. A page served through a website-translation
  layer (WOVN, Google Website Translator, Weglot and the like) is refused
  whole: its "English" titles are a machine's, not the company's own
  words, and a headline must be the issuer's own text.
- Polite polling: at most once per `min_interval_seconds` (default one
  hour) per source, with conditional GET (ETag / Last-Modified), an
  identifying User-Agent, robots.txt honoured (RFC 9309: a 4xx means no
  rules, a 5xx or a failed read means do not fetch), and the larger of
  robots.txt's Crawl-delay and the configured delay between two
  requests to one host.

Never raises: every failure becomes a sanitized failure_code, never an
exception message."""
from __future__ import annotations

import json
import logging
import re
import time
import urllib.robotparser
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin, urlsplit

import requests

from src.data_access.daily_news.html_tree import Node, SelectorError, compile_selector, parse_html
from src.data_access.daily_news.rss_atom_client import FeedFetchResult, RawFeedEntry
from src.data_access.daily_news.source_policies import SourceItemFilter

logger = logging.getLogger(__name__)

USER_AGENT = "EevaResearch-DailyNews/1.0 (+https://app.eevaresearch.com)"
_TIMEOUT_SECONDS = 15
DEFAULT_MIN_INTERVAL_SECONDS = 3600
_ROBOTS_MAX_AGE_SECONDS = 24 * 3600
STATE_FILENAME = "issuer_news_page_state.json"

LAYOUT_CHANGED = "LayoutChanged"
NOT_DUE = "not due (hourly limit)"
NOT_MODIFIED = "not modified"
ROBOTS_DISALLOWED = "RobotsDisallowed"
ROBOTS_UNAVAILABLE = "RobotsUnavailable"
MACHINE_TRANSLATED = "MachineTranslatedPage"

# Markers a website machine-translation layer leaves in the page it
# serves: its script host, its markup attributes or its widget classes.
# Matched on the raw markup, case-insensitively. Each names the layer.
_MACHINE_TRANSLATION_MARKERS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("WOVN", re.compile(r"\bwovn\.io\b|\bdata-wovnio\b|\bwovn-src\b|\bWOVN\.", re.IGNORECASE)),
    ("Google Website Translator", re.compile(
        r"translate\.google(?:apis)?\.com/translate_a/element\.js|\bgoog-te-", re.IGNORECASE)),
    ("Weglot", re.compile(r"\bcdn\.weglot\.com\b|\bWeglot\.initialize\b", re.IGNORECASE)),
    ("Localize", re.compile(r"\bcdn\.localizejs\.com\b|\bLocalize\.initialize\b", re.IGNORECASE)),
    ("GTranslate", re.compile(r"\bcdn\.gtranslate\.net\b|\bgtranslate_wrapper\b", re.IGNORECASE)),
    ("ConveyThis", re.compile(r"\bconveythis\.com\b", re.IGNORECASE)),
    ("Bablic", re.compile(r"\bbablic\.com\b", re.IGNORECASE)),
    ("Transifex Live", re.compile(r"\bcdn\.transifex\.com/live\.js\b", re.IGNORECASE)),
    ("shutto", re.compile(r"\bshutto-translation\.com\b", re.IGNORECASE)),
)

# Hiragana, Katakana, CJK ideographs (incl. extension A and compatibility).
_JAPANESE_SCRIPT_RE = re.compile(r"[぀-ヿ㐀-䶿一-鿿豈-﫿]")
_WHITESPACE_RE = re.compile(r"\s+")
# Zero-width characters some pages leave in titles ("… in Germany \u200b").
_ZERO_WIDTH_RE = re.compile("[\u200b\u200c\u200d\u2060\ufeff]")
_YEAR_RE = re.compile(r"\b(20\d\d)\b")


@dataclass(frozen=True)
class NewsPageConfig:
    """How to read one issuer's list page. Selectors use html_tree's
    subset and are relative to the item, except where noted.

    - item_selector: one list item (relative to the page).
    - link_selector: the item's link; None means the item is the <a>.
    - title_selector: the title text; None means the link's own text.
    - date_selector + date_attribute: where the date is (an attribute
      such as `datetime`, else the node's text). With
      date_from_preceding=True the date is the nearest node matching
      date_selector before the item in the page (a date heading over a
      group of items), and year_selector likewise supplies the year
      when the date text has none.
    - date_regex: one capture group around the date text; date_formats:
      strptime formats tried in order on that text.
    - category_selector / include_categories: keep only items whose
      category text is one of these (case-insensitive). Empty = all.
    - japanese_only_markers: item text that marks a Japanese-only item.
    - japanese_only_link_prefixes: link paths that hold Japanese-only
      documents (e.g. an English list linking the Japanese release PDF).
    - title_suffix_patterns: trailing labels deleted from the title
      (regex, anchored at the end by this module).
    - document_link_prefixes: extra approved link prefixes beyond the
      source's own domains, e.g. one issuer's path on its IR vendor's
      document host. Exact prefixes, never a wildcard host.
    - shared_link_paths: paths of the issuer's own shared pages (a
      results library) that items may link to; see canonical_url.
    - skip_linkless_items: the page lists some notices as text with no
      link at all (Kioxia's results-date announcements). True drops such
      an item as unpublishable instead of failing the page; set only
      with the reason recorded in `reason`.
    - release_link_path_patterns: when set, an item is kept only if its
      link is the release's own page: on an approved host, no query
      string, and a path that fully matches one of these regexes (an
      issuer whose list also links section pages such as an IR calendar
      or library). Anything else is dropped, never published. Empty =
      no such rule (every other source).
    - crawl_delay_seconds: minimum gap between two requests to the host
      (robots.txt's Crawl-delay is honoured too; the larger wins).
    - min_interval_seconds: minimum gap between two fetches of the list.

    The page's date is stored as the calendar date it states, so no
    timezone is configured: nothing is converted."""

    item_selector: str
    date_selector: str
    date_formats: tuple[str, ...]
    reason: str
    link_selector: str | None = None
    title_selector: str | None = None
    date_attribute: str | None = None
    date_regex: str = r"(.+)"
    date_from_preceding: bool = False
    year_selector: str | None = None
    category_selector: str | None = None
    include_categories: tuple[str, ...] = ()
    japanese_only_markers: tuple[str, ...] = ()
    japanese_only_link_prefixes: tuple[str, ...] = ()
    title_suffix_patterns: tuple[str, ...] = ()
    document_link_prefixes: tuple[str, ...] = ()
    shared_link_paths: tuple[str, ...] = ()
    skip_linkless_items: bool = False
    release_link_path_patterns: tuple[str, ...] = ()
    crawl_delay_seconds: float = 0.0
    min_interval_seconds: int = DEFAULT_MIN_INTERVAL_SECONDS


def news_page_config_violations(config: NewsPageConfig, domains: tuple[str, ...]) -> tuple[str, ...]:
    """Registry-time checks: every selector compiles, every regex
    compiles, document link prefixes are exact https prefixes on a host
    that is not one of the source's own domains."""
    violations: list[str] = []
    if not (config.reason or "").strip():
        violations.append("news_page.reason must be non-empty")
    for name in ("item_selector", "link_selector", "title_selector", "date_selector", "year_selector", "category_selector"):
        selector = getattr(config, name)
        if selector is None:
            continue
        try:
            compile_selector(selector)
        except SelectorError as exc:
            violations.append(f"news_page.{name}: {exc}")
    if config.include_categories and not config.category_selector:
        violations.append("news_page.include_categories needs a category_selector")
    if not config.date_formats:
        violations.append("news_page.date_formats must be non-empty")
    for pattern in (config.date_regex, *config.title_suffix_patterns):
        try:
            re.compile(pattern)
        except re.error:
            violations.append(f"news_page pattern does not compile: {pattern!r}")
    try:
        if re.compile(config.date_regex).groups != 1:
            violations.append("news_page.date_regex must have exactly one capture group")
    except re.error:
        pass
    own = {d.lower() for d in domains}
    for prefix in config.document_link_prefixes:
        parts = urlsplit(prefix)
        if parts.scheme != "https" or not parts.netloc or not parts.path.strip("/"):
            violations.append(f"news_page.document_link_prefixes must be https URL prefixes with a path: {prefix!r}")
        elif "*" in prefix:
            violations.append(f"news_page.document_link_prefixes must not contain a wildcard: {prefix!r}")
        elif parts.netloc.lower() in own:
            violations.append(f"news_page.document_link_prefixes host is already a source domain: {prefix!r}")
    for pattern in config.release_link_path_patterns:
        if not pattern.startswith("/"):
            violations.append(f"news_page.release_link_path_patterns must start with '/': {pattern!r}")
        try:
            re.compile(pattern)
        except re.error:
            violations.append(f"news_page pattern does not compile: {pattern!r}")
    for path in config.shared_link_paths + config.japanese_only_link_prefixes:
        if not path.startswith("/"):
            violations.append(f"news_page link paths must start with '/': {path!r}")
    if config.min_interval_seconds < DEFAULT_MIN_INTERVAL_SECONDS:
        violations.append("news_page.min_interval_seconds must be at least 3600 (hourly)")
    return tuple(violations)


def document_link_hosts(config: NewsPageConfig) -> tuple[str, ...]:
    return tuple(dict.fromkeys(urlsplit(prefix).netloc.lower() for prefix in config.document_link_prefixes))


# --- parsing -----------------------------------------------------------------

@dataclass(frozen=True)
class PageItem:
    title: str  # deletion-only cleaned title
    link: str  # absolute URL
    published_on: date
    category: str | None


@dataclass(frozen=True)
class PageParseResult:
    items: tuple[PageItem, ...]  # in scope and approved, in page order
    dropped: tuple[tuple[str, str], ...]  # (title, reason) — out of scope
    layout_problem: str | None  # set → publish nothing from this page
    machine_translation: str | None = None  # the layer's name → refused whole


def machine_translation_marker(markup: str) -> str | None:
    """The name of the website machine-translation layer this page was
    served through, or None."""
    for name, pattern in _MACHINE_TRANSLATION_MARKERS:
        if pattern.search(markup or ""):
            return name
    return None


def _clean_title(raw: str, suffix_patterns: tuple[str, ...]) -> str:
    """Deletion only: drop zero-width characters, collapse whitespace,
    then remove each configured
    trailing label. Never returns an empty title for a non-empty one."""
    title = _WHITESPACE_RE.sub(" ", _ZERO_WIDTH_RE.sub("", raw or "")).strip()
    changed = True
    while changed and title:
        changed = False
        for pattern in suffix_patterns:
            match = re.search(rf"\s*(?:{pattern})\s*$", title)
            if match and match.start() > 0:
                title = title[:match.start()].rstrip()
                changed = True
    return title


def _parse_date(text: str, config: NewsPageConfig, year_hint: int | None) -> date | None:
    match = re.search(config.date_regex, text or "")
    if match is None:
        return None
    value = _WHITESPACE_RE.sub(" ", match.group(1)).strip()
    for fmt in config.date_formats:
        if "%Y" not in fmt and "%y" not in fmt:
            # A yearless listing date takes the year of its section
            # heading; parsed with the year in place (Feb 29 stays valid).
            if year_hint is None:
                continue
            candidate, fmt = f"{year_hint} {value}", f"%Y {fmt}"
        else:
            candidate = value
        try:
            return datetime.strptime(candidate, fmt).date()
        except ValueError:
            continue
    return None


def _preceding(root: Node, selector: str, item: Node) -> Node | None:
    """The last node matching `selector` that starts before `item` in
    document order and is not inside it."""
    order = {id(node): index for index, node in enumerate(root.iter())}
    item_index = order[id(item)]
    best: Node | None = None
    for node in root.select(selector):
        if order[id(node)] < item_index and not _is_inside(node, item):
            best = node
    return best


def _is_inside(node: Node, ancestor: Node) -> bool:
    while node is not None:
        if node is ancestor:
            return True
        node = node.parent
    return False


def _node_date_text(node: Node | None, attribute: str | None) -> str:
    if node is None:
        return ""
    if attribute:
        return node.attrs.get(attribute, "")
    return node.text()


def is_japanese_only_title(title: str) -> bool:
    return bool(_JAPANESE_SCRIPT_RE.search(title or ""))


def link_is_approved(link: str, domains: tuple[str, ...], config: NewsPageConfig) -> bool:
    """On one of the source's own domains, or under one of its exact
    document link prefixes. A document host never counts as a whole
    domain here, even when a caller's domain list includes it (the
    pipeline's URL gate needs the host; this check keeps the prefix)."""
    parts = urlsplit(link)
    if parts.scheme != "https" or not parts.netloc:
        return False
    vendor_hosts = set(document_link_hosts(config))
    own = {d.lower() for d in domains} - vendor_hosts
    if parts.netloc.lower() in own:
        return True
    return any(link.startswith(prefix) for prefix in config.document_link_prefixes)


NOT_RELEASE_PAGE_REASON = "Link is not the release's own page"


def release_link_rejection(link: str, config: NewsPageConfig) -> str | None:
    """None if the link may be published under the config's release-link
    rule (or the config has none); otherwise the reason it may not. Used
    by the parser and again by the pipeline before a story is built."""
    if not config.release_link_path_patterns:
        return None
    parts = urlsplit(link or "")
    if parts.query or not any(re.fullmatch(p, parts.path or "") for p in config.release_link_path_patterns):
        return NOT_RELEASE_PAGE_REASON
    return None


def parse_news_page(
    markup: str, page_url: str, config: NewsPageConfig, domains: tuple[str, ...],
    item_filter: SourceItemFilter | None = None,
) -> PageParseResult:
    """Pure. Reads every item, then applies scope and the approval
    check; see the module docstring for what makes it fail closed."""
    translation_layer = machine_translation_marker(markup)
    if translation_layer is not None:
        return PageParseResult((), (), None, machine_translation=translation_layer)
    root = parse_html(markup)
    nodes = root.select(config.item_selector)
    if not nodes:
        return PageParseResult((), (), "no items matched the item selector")

    items: list[PageItem] = []
    dropped: list[tuple[str, str]] = []
    for position, node in enumerate(nodes, start=1):
        link_node = node if config.link_selector is None else node.select_one(config.link_selector)
        if link_node is None or link_node.tag != "a" or not link_node.attrs.get("href", "").strip():
            if config.skip_linkless_items and link_node is None:
                dropped.append((node.text()[:200] or "(no title)", "No link on the list page (text-only notice)"))
                continue
            return PageParseResult((), (), f"item {position} has no link")
        link = urljoin(page_url, link_node.attrs["href"].strip())

        title_node = link_node if config.title_selector is None else node.select_one(config.title_selector)
        title = _clean_title(title_node.text() if title_node is not None else "", config.title_suffix_patterns)
        if not title:
            return PageParseResult((), (), f"item {position} has no title")

        year_hint: int | None = None
        if config.year_selector:
            year_node = _preceding(root, config.year_selector, node)
            year_match = _YEAR_RE.search(year_node.text()) if year_node is not None else None
            year_hint = int(year_match.group(1)) if year_match else None
        date_node = (
            _preceding(root, config.date_selector, node) if config.date_from_preceding
            else node.select_one(config.date_selector)
        )
        published_on = _parse_date(_node_date_text(date_node, config.date_attribute), config, year_hint)
        if published_on is None:
            return PageParseResult((), (), f"item {position} has no parseable date")

        category: str | None = None
        if config.category_selector:
            category_node = node.select_one(config.category_selector)
            category = category_node.text() if category_node is not None else None

        # Scope: dropped whatever its link.
        if config.include_categories:
            wanted = {c.lower() for c in config.include_categories}
            if (category or "").lower() not in wanted:
                dropped.append((title, f"Not an IR item: category {category or '(none)'!r}"))
                continue
        item_text = node.text().lower()
        link_path = urlsplit(link).path or ""
        if (
            is_japanese_only_title(title)
            or any(m.lower() in item_text for m in config.japanese_only_markers)
            or any(link_path.startswith(prefix) for prefix in config.japanese_only_link_prefixes)
        ):
            dropped.append((title, "Japanese-only item (never translated)"))
            continue
        if item_filter is not None:
            rejection = item_filter.rejection(link, title)
            if rejection is not None:
                dropped.append((title, f"Not an IR item: {rejection}"))
                continue

        if not link_is_approved(link, domains, config):
            return PageParseResult((), (), f"item {position} links to an unapproved host ({urlsplit(link).netloc or 'none'})")
        release_rejection = release_link_rejection(link, config)
        if release_rejection is not None:
            dropped.append((title, release_rejection))
            continue
        items.append(PageItem(title=title, link=link, published_on=published_on, category=category))
    return PageParseResult(tuple(items), tuple(dropped), None)


def published_at_iso(published_on: date) -> str:
    """The listed date, stored as a bare calendar date ("2026-12-16"):
    the date is all the page states, so no time of day or zone is
    invented, and every display shows exactly this date
    (models.published_date)."""
    return published_on.isoformat()


def item_identity(item: PageItem) -> str:
    """Story identity for a page item: link + date + title. Items that
    share one library page (several results documents behind one link)
    stay distinct; the same item seen again keeps its identity."""
    return f"{item.link}|{item.published_on.isoformat()}|{item.title}"


def to_raw_entries(result: PageParseResult, config: NewsPageConfig) -> tuple[RawFeedEntry, ...]:
    return tuple(
        RawFeedEntry(
            title=item.title, link=item.link, published_at=published_at_iso(item.published_on),
            summary=None, identity=item_identity(item),
        )
        for item in result.items
    )


# --- fetching ----------------------------------------------------------------

@dataclass
class PollState:
    """Per-process-and-disk memory of polite polling: when each list was
    last fetched, its validators, robots.txt per host, and the last
    request per host. Saved as JSON in the cache directory; a missing or
    unreadable file just means a fresh start (one extra fetch)."""

    last_fetch_at: dict[str, float] = field(default_factory=dict)  # source_id -> epoch
    validators: dict[str, dict[str, str]] = field(default_factory=dict)  # url -> {etag, last_modified}
    robots: dict[str, dict[str, object]] = field(default_factory=dict)  # host -> {fetched_at, status, text}
    last_request_at: dict[str, float] = field(default_factory=dict)  # host -> epoch

    @classmethod
    def load(cls, cache_dir: Path | None) -> "PollState":
        if cache_dir is None:
            return cls()
        try:
            data = json.loads((Path(cache_dir) / STATE_FILENAME).read_text(encoding="utf-8"))
            return cls(
                last_fetch_at={str(k): float(v) for k, v in data.get("last_fetch_at", {}).items()},
                validators={str(k): dict(v) for k, v in data.get("validators", {}).items()},
                robots={str(k): dict(v) for k, v in data.get("robots", {}).items()},
                last_request_at={str(k): float(v) for k, v in data.get("last_request_at", {}).items()},
            )
        except (OSError, ValueError, TypeError, AttributeError):
            return cls()

    def save(self, cache_dir: Path | None) -> None:
        if cache_dir is None:
            return
        try:
            Path(cache_dir).mkdir(parents=True, exist_ok=True)
            (Path(cache_dir) / STATE_FILENAME).write_text(json.dumps({
                "last_fetch_at": self.last_fetch_at, "validators": self.validators,
                "robots": self.robots, "last_request_at": self.last_request_at,
            }), encoding="utf-8")
        except OSError:
            logger.warning("issuer_news_page.state_not_saved")


@dataclass(frozen=True)
class FetchHooks:
    """Injected for tests and the backtest; defaults are the real ones."""

    get: Callable[..., requests.Response] = requests.get
    sleep: Callable[[float], None] = time.sleep
    now: Callable[[], float] = time.time


def _decode(response: requests.Response) -> str:
    content_type = response.headers.get("content-type", "")
    match = re.search(r"charset=([\w-]+)", content_type, re.IGNORECASE)
    charset = match.group(1) if match else None
    if charset is None:
        meta = re.search(rb"""<meta[^>]+charset=["']?([\w-]+)""", response.content[:4096], re.IGNORECASE)
        charset = meta.group(1).decode("ascii") if meta else "utf-8"
    try:
        return response.content.decode(charset, "replace")
    except LookupError:
        return response.content.decode("utf-8", "replace")


def _wait_for_host(host: str, delay: float, state: PollState, hooks: FetchHooks) -> None:
    last = state.last_request_at.get(host)
    if last is not None and delay > 0:
        remaining = last + delay - hooks.now()
        if remaining > 0:
            hooks.sleep(remaining)
    state.last_request_at[host] = hooks.now()


def _robots_for(page_url: str, config: NewsPageConfig, state: PollState, hooks: FetchHooks) -> tuple[str | None, float]:
    """(failure_code or None, crawl delay to honour)."""
    parts = urlsplit(page_url)
    host = parts.netloc.lower()
    cached = state.robots.get(host)
    if cached is None or hooks.now() - float(cached.get("fetched_at", 0)) > _ROBOTS_MAX_AGE_SECONDS:
        _wait_for_host(host, config.crawl_delay_seconds, state, hooks)
        try:
            response = hooks.get(
                f"{parts.scheme}://{parts.netloc}/robots.txt", timeout=_TIMEOUT_SECONDS,
                headers={"User-Agent": USER_AGENT}, allow_redirects=True,
            )
            status = int(response.status_code)
            text = _decode(response) if 200 <= status < 300 else ""
        except requests.RequestException:
            status, text = 0, ""
        cached = {"fetched_at": hooks.now(), "status": status, "text": text}
        state.robots[host] = cached
    status = int(cached.get("status", 0))
    if status == 0 or status >= 500:
        return ROBOTS_UNAVAILABLE, config.crawl_delay_seconds
    parser = urllib.robotparser.RobotFileParser()
    parser.parse(str(cached.get("text") or "").splitlines() if 200 <= status < 300 else [])
    robots_delay = parser.crawl_delay(USER_AGENT) or 0
    delay = max(float(robots_delay), config.crawl_delay_seconds)
    if not parser.can_fetch(USER_AGENT, page_url):
        return ROBOTS_DISALLOWED, delay
    return None, delay


def fetch_news_page(
    source_id: str, page_url: str, config: NewsPageConfig, domains: tuple[str, ...],
    item_filter: SourceItemFilter | None = None, *, cache_dir: Path | None = None,
    hooks: FetchHooks | None = None, respect_interval: bool = True, conditional: bool = True,
) -> tuple[FeedFetchResult, PageParseResult | None]:
    """One polite fetch of one list page. Returns the pipeline's
    FeedFetchResult and, when the page was read, its parse result (for
    the backtest). Never raises."""
    hooks = hooks or FetchHooks()
    state = PollState.load(cache_dir)
    start = hooks.now()

    if respect_interval:
        last = state.last_fetch_at.get(source_id)
        if last is not None and start - last < config.min_interval_seconds:
            return FeedFetchResult(entries=(), failure_code=None, note=NOT_DUE), None

    robots_failure, delay = _robots_for(page_url, config, state, hooks)
    if robots_failure is not None:
        state.save(cache_dir)
        logger.warning("issuer_news_page.not_fetched source_id=%s reason=%s", source_id, robots_failure)
        return FeedFetchResult(entries=(), failure_code=robots_failure), None

    headers = {"User-Agent": USER_AGENT}
    saved = state.validators.get(page_url, {}) if conditional else {}
    if saved.get("etag"):
        headers["If-None-Match"] = saved["etag"]
    if saved.get("last_modified"):
        headers["If-Modified-Since"] = saved["last_modified"]

    host = urlsplit(page_url).netloc.lower()
    _wait_for_host(host, delay, state, hooks)
    state.last_fetch_at[source_id] = hooks.now()
    request_start = time.monotonic()
    try:
        response = hooks.get(page_url, timeout=_TIMEOUT_SECONDS, headers=headers, allow_redirects=True)
    except requests.RequestException as exc:
        state.save(cache_dir)
        return FeedFetchResult(entries=(), failure_code=type(exc).__name__,
                               duration_ms=(time.monotonic() - request_start) * 1000), None
    duration_ms = (time.monotonic() - request_start) * 1000
    status = int(response.status_code)

    if status == 304:
        state.save(cache_dir)
        return FeedFetchResult(entries=(), failure_code=None, duration_ms=duration_ms, http_status=304,
                               note=NOT_MODIFIED), None
    if not 200 <= status < 300:
        state.save(cache_dir)
        return FeedFetchResult(entries=(), failure_code=f"HTTPError:{status}", duration_ms=duration_ms,
                               http_status=status), None

    final_url = getattr(response, "url", None) or page_url
    result = parse_news_page(_decode(response), final_url, config, domains, item_filter)
    if result.machine_translation is not None:
        state.validators.pop(page_url, None)
        state.save(cache_dir)
        logger.warning(
            "issuer_news_page.machine_translated source_id=%s layer=%s", source_id, result.machine_translation,
        )
        return FeedFetchResult(entries=(), failure_code=MACHINE_TRANSLATED, duration_ms=duration_ms,
                               http_status=status, note=f"served through {result.machine_translation}"), result
    if result.layout_problem is not None:
        # Validators are not saved: a changed layout is re-read next time,
        # never answered "not modified" forever.
        state.validators.pop(page_url, None)
        state.save(cache_dir)
        logger.warning("issuer_news_page.layout_changed source_id=%s problem=%s", source_id, result.layout_problem)
        return FeedFetchResult(entries=(), failure_code=LAYOUT_CHANGED, duration_ms=duration_ms, http_status=status,
                               note=result.layout_problem), result

    validators = {}
    if response.headers.get("etag"):
        validators["etag"] = response.headers["etag"]
    if response.headers.get("last-modified"):
        validators["last_modified"] = response.headers["last-modified"]
    if validators:
        state.validators[page_url] = validators
    state.save(cache_dir)
    return FeedFetchResult(
        entries=to_raw_entries(result, config), failure_code=None, duration_ms=duration_ms, http_status=status,
        prefiltered=result.dropped,
    ), result


# Re-exported for the registry's own validation messages.
__all__ = [
    "NewsPageConfig", "PageItem", "PageParseResult", "PollState", "FetchHooks", "USER_AGENT",
    "LAYOUT_CHANGED", "MACHINE_TRANSLATED", "NOT_DUE", "NOT_MODIFIED", "ROBOTS_DISALLOWED", "ROBOTS_UNAVAILABLE", "document_link_hosts",
    "fetch_news_page", "item_identity", "is_japanese_only_title", "link_is_approved",
    "machine_translation_marker", "news_page_config_violations", "parse_news_page", "published_at_iso", "to_raw_entries",
]

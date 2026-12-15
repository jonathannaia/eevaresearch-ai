"""Per-source policies for the Daily News issuer lane (Japan IR feeds,
2026-12-15, design/DECISIONS.md). Pure, no I/O, no project imports, so
both source_registry.py and feed_registry.py can import it without the
circular-import dance those two modules already do between themselves.

Two settings, each declared per source with a recorded reason so it can
be changed later by editing one registry entry:

- SourceContentPolicy: what of a feed item the product may store and
  show. HEADLINE_LINK_DATE_ONLY is for a publisher whose site terms bar
  commercial use or require written permission to republish: the story
  keeps the item's own headline, link and publication date, and nothing
  else (no excerpt, no summary, no image).

- SourceItemFilter: which feed items are in scope at all. A dedicated
  IR feed can still carry videos, slide decks or product news; those are
  dropped before tiering, never tiered as Background.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from urllib.parse import urlparse


class SourceContentPolicy(str, Enum):
    EXCERPT_ALLOWED = "excerpt_allowed"
    HEADLINE_LINK_DATE_ONLY = "headline_link_date_only"


# Supporting material published alongside an IR announcement rather than
# an announcement itself: recordings, slide decks, data sheets, call
# summaries. Matched case-insensitively against the item's own title.
# Each pattern was taken from a real title in the live Japan IR feeds
# (see tests/test_daily_news_japan_ir_sources.py for the fixtures).
IR_SUPPORTING_MATERIAL_TITLE_PATTERNS: tuple[str, ...] = (
    r"\bvideos?\b",
    r"\bwebcasts?\b",
    r"\bpresentation materials?\b",
    r"\bslides?\b",
    r"\bdata ?sheets?\b",
    r"\bQ&A\b",
    r"\btranscripts?\b",
    r"\btelephone conference\b",
    r"\bweb-conference material\b",
    r"\bresults supplementary information\b",
    r"^\s*\[materials\]",
)


@dataclass(frozen=True)
class SourceItemFilter:
    """Keeps a feed item only when every declared rule passes:

    - link_path_prefixes: if set, the item link's path must start with
      one of them (the publisher's own IR section of a mixed feed);
    - title_include_patterns: if set, the title must match at least one
      (for a mixed feed with no IR path or category of its own);
    - title_exclude_patterns: the title must match none.

    Patterns are regular expressions, matched case-insensitively."""

    reason: str
    link_path_prefixes: tuple[str, ...] = ()
    title_include_patterns: tuple[str, ...] = ()
    title_exclude_patterns: tuple[str, ...] = ()

    def rejection(self, link: str, title: str) -> str | None:
        """None if the item is kept; otherwise a short reason naming the
        rule that dropped it."""
        if self.link_path_prefixes:
            path = urlparse(link or "").path or ""
            if not any(path.startswith(prefix) for prefix in self.link_path_prefixes):
                return "link outside the IR section"
        text = title or ""
        if self.title_include_patterns and not any(
            re.search(pattern, text, re.IGNORECASE) for pattern in self.title_include_patterns
        ):
            return "title matches no IR disclosure pattern"
        for pattern in self.title_exclude_patterns:
            if re.search(pattern, text, re.IGNORECASE):
                return f"supporting material or non-IR format ({pattern})"
        return None


def item_filter_violations(item_filter: SourceItemFilter) -> tuple[str, ...]:
    violations: list[str] = []
    if not item_filter.reason or not item_filter.reason.strip():
        violations.append("item_filter.reason must be non-empty")
    if not (item_filter.link_path_prefixes or item_filter.title_include_patterns or item_filter.title_exclude_patterns):
        violations.append("item_filter must declare at least one rule")
    for prefix in item_filter.link_path_prefixes:
        if not prefix.startswith("/"):
            violations.append(f"item_filter link path prefix must start with '/': {prefix!r}")
    for pattern in item_filter.title_include_patterns + item_filter.title_exclude_patterns:
        try:
            re.compile(pattern)
        except re.error:
            violations.append(f"item_filter pattern does not compile: {pattern!r}")
    return tuple(violations)

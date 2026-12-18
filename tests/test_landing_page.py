"""The static landing page (landing/, the eevaresearch.com Render static
site): content, links, tokens and favicon.

Replaces test_landing_page_theme.py, which pinned the landing's old
hand-kept "Midnight Teal" palette. The landing now takes its colours
from the app's own tokens (landing/tokens.css, generated from
src/ui/theme_tokens.py by scripts/write_landing_tokens.py), so the
pinned hex values no longer describe it; parity with the app is the
check instead. See design/DECISIONS.md, 2026-12-18 "Landing page for
fund analysts". The guarantees the old file made that still hold are
kept here: the CTA destination, header/footer, canonical and og
metadata, and the logo blend treatment.
"""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from pathlib import Path

from scripts.write_landing_tokens import landing_tokens_css

REPO_ROOT = Path(__file__).parent.parent
LANDING = REPO_ROOT / "landing"
_HTML = (LANDING / "index.html").read_text(encoding="utf-8")

# The three High rows as stored in production (editorial_stories,
# read-only query, 2026-12-18) and as Today rendered them: headline,
# link (EDINET's key-required API link rewritten to the public portal by
# src/logic/source_link.public_source_url, exactly as the app does),
# ticker, venue, theme.
_EXAMPLE_ROWS = (
    {
        "headline": "Korea Aerospace Industries, Ltd. — ₩233.9bn supply contract with The Boeing Company (6.3% of recent revenue)",
        "href": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261218800717",
        "ticker": "047810", "venue": "OpenDART", "theme": "Space",
    },
    {
        "headline": "Hyosung Heavy Industries Corporation — ₩255.3bn supply contract with 트리니티에셋매니지먼트 주식회사 (as filed) (4.28% of recent revenue)",
        "href": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261218800784",
        "ticker": "298040", "venue": "OpenDART", "theme": "AI Buildout",
    },
    {
        "headline": "Renesas Electronics Corporation — Acquisition of a subsidiary through a consolidated subsidiary: Aras Corporation",
        "href": "https://disclosure2.edinet-fsa.go.jp/",
        "ticker": "6723", "venue": "EDINET", "theme": "AI Buildout",
    },
)


class _Page(HTMLParser):
    """Collects links, text by element class, and the tags used."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []  # (href, visible text)
        self.by_class: dict[str, list[str]] = {}
        self.tags: set[str] = set()
        self._stack: list[tuple[str, str, str | None]] = []  # (tag, classes, href)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.add(tag)
        if tag in {"meta", "link", "img", "br"}:
            return
        self._stack.append((tag, attrs.get("class") or "", attrs.get("href")))
        if tag == "a":
            self.links.append((attrs.get("href") or "", ""))
        for name in (attrs.get("class") or "").split():
            self.by_class.setdefault(name, []).append("")

    def handle_endtag(self, tag):
        while self._stack:
            popped = self._stack.pop()
            if popped[0] == tag:
                break

    def handle_data(self, data):
        for tag, classes, _href in self._stack:
            for name in classes.split():
                self.by_class[name][-1] += data
        if any(tag == "a" for tag, _, _ in self._stack):
            href, text = self.links[-1]
            self.links[-1] = (href, text + data)


def _page() -> _Page:
    page = _Page()
    page.feed(_HTML)
    return page


def _norm(text: str) -> str:
    return " ".join(html.unescape(text).split())


# --- tokens, colours, favicon ------------------------------------------------

def test_tokens_css_is_exactly_what_the_app_tokens_generate():
    committed = (LANDING / "tokens.css").read_text(encoding="utf-8")
    assert committed == landing_tokens_css(), "regenerate with: python -m scripts.write_landing_tokens"


def test_every_colour_variable_the_page_uses_is_defined():
    defined = set(re.findall(r"--([a-z0-9-]+)\s*:", (LANDING / "tokens.css").read_text(encoding="utf-8")))
    defined |= set(re.findall(r"--([a-z0-9-]+)\s*:", _HTML))
    used = set(re.findall(r"var\(--([a-z0-9-]+)\)", _HTML))
    assert used and used <= defined, sorted(used - defined)


def test_the_page_loads_the_generated_tokens_and_the_app_fonts():
    assert '<link rel="stylesheet" href="/tokens.css">' in _HTML
    for family in ("Inter", "JetBrains+Mono"):
        assert family in _HTML


def test_favicon_is_the_apps():
    assert re.search(r'<link rel="icon" type="image/png" href="/favicon\.png">', _HTML)
    assert (LANDING / "favicon.png").read_bytes() == (REPO_ROOT / "assets" / "favicon.png").read_bytes()


def test_logo_is_kept_and_blends_on_both_themes():
    assert _HTML.count('src="/favicon-v2.png"') == 2
    assert (LANDING / "favicon-v2.png").read_bytes() == (REPO_ROOT / "assets" / "eeva-logo.png").read_bytes()
    dark = re.search(r"\.logo\s*\{([^}]*)\}", _HTML).group(1)
    assert "filter: invert(1)" in dark and "mix-blend-mode: screen" in dark
    light = re.search(r"prefers-color-scheme: light\)\s*\{\s*\.logo\s*\{([^}]*)\}", _HTML).group(1)
    assert "filter: none" in light and "mix-blend-mode: multiply" in light


# --- kept copy, metadata, speed ---------------------------------------------

def test_kept_copy_and_cta():
    page = _page()
    assert _norm(page.by_class["tagline"][0]) == "Global filing intelligence for public-market research."
    assert ("https://app.eevaresearch.com/", "Open Research Platform") in page.links
    assert _norm(page.by_class["cta-note"][0]) == "Sign in with your Google account to try the open beta."
    assert {"header", "main", "footer"} <= page.tags


def test_title_description_canonical_and_og():
    assert re.search(r"<title>EevaResearch \| [^<]+</title>", _HTML)
    description = re.search(r'<meta name="description" content="([^"]+)">', _HTML)
    assert description and 50 <= len(description.group(1)) <= 170
    assert '<link rel="canonical" href="https://eevaresearch.com/">' in _HTML
    assert 'property="og:title"' in _HTML and 'property="og:description"' in _HTML


def test_no_javascript_and_small():
    assert "<script" not in _HTML.lower()
    tags = re.findall(r"<[a-zA-Z][^>]*>", re.sub(r"<!--.*?-->", "", _HTML, flags=re.DOTALL))
    assert not [t for t in tags if re.search(r"\son[a-z]+\s*=", t)], "no inline event handlers"
    assert len(_HTML.encode("utf-8")) < 30_000


# --- 1. the example -----------------------------------------------------------

def test_example_is_labelled_as_a_dated_example():
    page = _page()
    assert _norm(page.by_class["label"][0]) == "Example from Eeva's Today page, Dec 18, 2026"
    assert "not a live feed" in _norm(page.by_class["rows-note"][0])


def test_example_rows_are_the_stored_headlines_with_their_source_links():
    page = _page()
    headlines = [_norm(text) for text in page.by_class["row-headline"]]
    assert headlines == [row["headline"] for row in _EXAMPLE_ROWS]
    for row in _EXAMPLE_ROWS:
        assert (row["href"], row["headline"]) in [(href, _norm(text)) for href, text in page.links]
    assert [_norm(t) for t in page.by_class["row-ticker"]] == [row["ticker"] for row in _EXAMPLE_ROWS]
    assert [_norm(t) for t in page.by_class["row-venue"]] == [row["venue"] for row in _EXAMPLE_ROWS]
    assert [_norm(t) for t in page.by_class["row-theme"]] == [row["theme"] for row in _EXAMPLE_ROWS]
    assert [_norm(t) for t in page.by_class["chip-high"]] == ["High"] * 3
    assert [_norm(t) for t in page.by_class["row-date"]] == ["DEC 18"] * 3
    assert _norm(page.by_class["row-locator"][0]) == "EDINET document ID S100ZO38"
    assert '<span lang="ko">트리니티에셋매니지먼트 주식회사</span>' in _HTML


def test_source_links_open_in_a_new_tab_safely():
    for match in re.finditer(r'<a class="row-headline"([^>]*)>', _HTML):
        assert 'target="_blank"' in match.group(1) and 'rel="noopener noreferrer"' in match.group(1)


# --- 2 and 3 ---------------------------------------------------------------------

def test_the_three_points():
    page = _page()
    points = _norm(" ".join(page.by_class["points"]))
    assert "Korean and Japanese filings in English" in points
    assert "Machine translations are labelled as machine translations" in points
    assert "Every line links to the original" in points
    assert "Only material events are High" in points
    assert "no buy, sell or hold advice and no price targets" in points


def test_coverage_states_live_sources_and_taiwan_coming_and_no_counts():
    page = _page()
    coverage = _norm(page.by_class["coverage"][0])
    rows = [_norm(t) for t in page.by_class["market"]]
    assert rows == ["United States SEC EDGAR", "South Korea OpenDART", "Japan EDINET", "Taiwan"]
    assert [_norm(t) for t in page.by_class["status"]] == ["Live", "Live", "Live", "Coming"]
    assert not re.search(r"\d", coverage), "no company counts: the static page cannot read them live"


# --- 4. footer and links ---------------------------------------------------------

def test_footer():
    footer = _norm(re.search(r"<footer>(.*?)</footer>", _HTML, re.DOTALL).group(1))
    assert "Built by Jonathan Naia" in footer
    assert ("mailto:eevaresearch@gmail.com", "eevaresearch@gmail.com") in _page().links


def test_every_link_is_absolute_https_or_mailto():
    for href, _text in _page().links:
        assert href.startswith(("https://", "mailto:")), href


def test_no_invented_social_proof():
    text = _norm(re.sub(r"<[^>]+>", " ", re.sub(r"<style>.*?</style>|<!--.*?-->", " ", _HTML, flags=re.DOTALL))).lower()
    for claim in ("trusted by", "testimonial", "customers", "users", "funds use", "outperform", "returns", "alpha",
                  "% faster", "leading"):
        assert claim not in text, claim

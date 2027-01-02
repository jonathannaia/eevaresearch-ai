"""Text as filed vs text for matching, for TWSE/TPEx items.

Two forms, never confused:

- `as_filed(raw)` is what we store and show. The only change from the
  payload is that HTML character references are decoded: TPEx sends
  `&#12175;` where the filing has the character itself. The characters
  themselves are kept, including look-alikes: TPEx's 6264 item writes
  公開發⾏公司資⾦貸與 with the Kangxi radicals ⾏ (U+2F8F) and ⾦ (U+2FA6)
  in place of 行 and 金 (design/research/taiwan-coverage.md, section 5).
  Those are shown as filed.

- `matching_form(text)` is for comparing only (grounding a quote,
  finding a span, matching a name). It applies NFKC, which folds the
  Kangxi radicals and full-width forms to the ordinary characters, and
  removes the hard line wraps MOPS puts mid-phrase (受託人及代理還本付息機構
  + line break + 異動). It is never stored or shown.

NFKC does not fold Japanese shinjitai to traditional forms: 株式会社 (会,
U+4F1A) stays distinct from 株式會社. That is deliberate; it is a
different character, not a look-alike.
"""

from __future__ import annotations

import html
import re
import unicodedata

_WHITESPACE_RUN = re.compile(r"\s+")


def as_filed(raw: str | None) -> str | None:
    """The filed text: HTML character references decoded, nothing else."""
    if raw is None:
        return None
    return html.unescape(raw)


def _is_word_char(char: str) -> bool:
    return char.isascii() and char.isalnum()


def _matching_chars(text: str) -> tuple[str, list[int]]:
    """The matching form of `text` and, for each of its characters, the
    index in `text` it came from."""
    out: list[str] = []
    origin: list[int] = []
    index = 0
    while index < len(text):
        run = _WHITESPACE_RUN.match(text, index)
        if run is not None:
            before = text[index - 1] if index > 0 else ""
            after = text[run.end()] if run.end() < len(text) else ""
            # A line wrap between two CJK characters is the system's,
            # not the writer's: drop it. Between two ASCII words it
            # stands for a space.
            wrapped = "\n" in run.group() or "\r" in run.group()
            keep_space = bool(before and after) and (
                not wrapped or (_is_word_char(before) and _is_word_char(after))
            )
            if keep_space:
                out.append(" ")
                origin.append(index)
            index = run.end()
            continue
        for folded in unicodedata.normalize("NFKC", text[index]):
            out.append(folded)
            origin.append(index)
        index += 1
    return "".join(out), origin


def matching_form(text: str | None) -> str | None:
    """`text` for comparison only. Decodes character references first,
    so raw payload text and `as_filed` text compare equal."""
    if text is None:
        return None
    return _matching_chars(html.unescape(text))[0]


def find_filed_span(needle: str | None, filed: str | None) -> tuple[int, int] | None:
    """Where `needle` stands in `filed` (an `as_filed` text), compared in
    matching form. Returns indexes into `filed`, so `filed[start:end]` is
    the passage exactly as filed. None if it is absent, or present more
    than once (a span must be unambiguous)."""
    if not needle or not filed:
        return None
    wanted = matching_form(needle)
    haystack, origin = _matching_chars(filed)
    if not wanted:
        return None
    start = haystack.find(wanted)
    if start < 0 or haystack.find(wanted, start + 1) >= 0:
        return None
    end = start + len(wanted) - 1
    return origin[start], origin[end] + 1


def matches(needle: str | None, haystack: str | None) -> bool:
    """True if `needle` occurs in `haystack`, compared in matching form."""
    if not needle or haystack is None:
        return False
    wanted, text = matching_form(needle), matching_form(haystack)
    return bool(wanted) and wanted in text

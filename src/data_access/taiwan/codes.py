"""TWSE/TPEx stock codes (公司代號, SecuritiesCompanyCode).

A code is the stable key for a Taiwan company: it survives a move from
TPEx to TWSE, and no code is on both markets' lists
(design/research/taiwan-coverage.md, section 5). Codes seen so far are
four digits; ETFs and some instruments use up to six characters, with
capital letters.
"""

from __future__ import annotations

import re

_CODE = re.compile(r"[0-9A-Z]{4,6}")


def parse_stock_code(text: str | None) -> str | None:
    """The code as filed, trimmed; None for anything that is not four to
    six digits or capital letters."""
    if not isinstance(text, str):
        return None
    trimmed = text.strip()
    return trimmed if _CODE.fullmatch(trimmed) else None

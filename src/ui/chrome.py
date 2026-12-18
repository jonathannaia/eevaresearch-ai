"""Hides Streamlit's own chrome from the first paint (dashboard speed
pass, design/DECISIONS.md 2026-12-18).

app.py calls hide_streamlit_chrome() immediately after
st.set_page_config(), before the sign-in gate and before anything reads a
store, so the running indicator, menu, deploy button, footer and header
decoration are hidden within milliseconds of every script run — on the
sign-in page too. The rules live in assets/chrome.css (no colour values;
checked by tests/test_no_hardcoded_colors.py like every assets/*.css).

Sent with st.html: a style-only st.html block is applied without taking
a place in the page layout, so it adds no gap above the page.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import streamlit as st

CHROME_CSS_PATH = Path(__file__).resolve().parents[2] / "assets" / "chrome.css"


@lru_cache(maxsize=1)
def chrome_css() -> str:
    try:
        return CHROME_CSS_PATH.read_text(encoding="utf-8")
    except OSError:
        # Cosmetic only: a missing file must never stop the app loading.
        return ""


def hide_streamlit_chrome() -> None:
    css = chrome_css()
    if css:
        st.html(f"<style>{css}</style>")

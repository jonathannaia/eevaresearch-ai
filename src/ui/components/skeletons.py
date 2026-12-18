"""Loading skeletons (brief §14) — match real row geometry so nothing
shifts when data lands; subtle 1.4s shimmer via .er-skel-line in
assets/styles.css. Never a bare spinner.

loading_slot() (dashboard speed pass, design/DECISIONS.md 2026-12-18) is
the live use: a page draws its frame first, reserves the place its data
will land with a few quiet skeleton lines, and replaces them once the
read returns — so the screen is never blank while a store is read. It
carries no number or text that could be read as data.
"""
from __future__ import annotations

import streamlit as st

_LOADING_WIDTHS = ("90%", "75%", "55%", "82%", "64%")


def skeleton_card(lines: int = 3, key: str | None = None) -> None:
    """Placeholder shaped like a signal_card/evidence_row — title-width
    line, then `lines` body-width lines."""
    with st.container(border=True, key=f"card-skel-{key}" if key else None):
        st.markdown('<div class="er-skel-line" style="width:55%; height:1rem;"></div>', unsafe_allow_html=True)
        for i in range(lines):
            width = "90%" if i < lines - 1 else "40%"
            st.markdown(f'<div class="er-skel-line" style="width:{width};"></div>', unsafe_allow_html=True)


def skeleton_rows(count: int = 3, lines: int = 3) -> None:
    for i in range(count):
        skeleton_card(lines=lines, key=str(i))


def loading_slot(lines: int = 3):
    """An st.empty() showing `lines` skeleton lines, announced to screen
    readers as "Loading". The caller replaces it with the real content
    (slot.container(), slot.markdown()) or clears it (slot.empty())."""
    slot = st.empty()
    bars = "".join(
        f'<div class="er-skel-line" style="width:{_LOADING_WIDTHS[i % len(_LOADING_WIDTHS)]};"></div>'
        for i in range(max(1, lines))
    )
    slot.markdown(f'<div class="er-loading" role="status" aria-label="Loading">{bars}</div>', unsafe_allow_html=True)
    return slot

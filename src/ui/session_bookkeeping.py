"""Per-session bookkeeping kept off the first page's critical path
(launch speed pass, design/DECISIONS.md 2026-12-19).

Before this, every new session's first run made two database round trips
before any page drew, neither of which the page needs:

  * the sign-in record (Admin Users v1): a connection and a write,
    about 150 ms on Render. It now runs on a short-lived background
    thread with the same values, the same once-per-session guard (kept
    by the caller) and the same sanitized failure line;
  * the unread/last-seen seed (brief §10): a read of every Radar signal,
    about 200 ms. It is now seeded by the two pages that show unread
    state, from the signals they already hold (ensure_last_seen_seeded).
"""
from __future__ import annotations

import threading

import streamlit as st

from src.config.settings import Settings
from src.logic.unread import seed_initial_last_seen


def _record_sign_in(settings: Settings, email: str | None, display_name: str | None, now: str) -> None:
    from src.data_access import backend_factory

    try:
        backend_factory.get_user_account_repository(settings).record_sign_in(
            email=email, display_name=display_name, now=now,
        )
    except Exception:  # noqa: BLE001 — bookkeeping only, must never block a legitimate user
        # Exactly one sanitized line: the event type only, never the
        # email, the exception text, the backend or a connection detail.
        print("[app] User-account session recording failed.")


def record_sign_in_in_background(settings: Settings, *, email: str | None, display_name: str | None, now: str) -> threading.Thread:
    """Starts the sign-in write and returns at once. Every value is taken
    by the caller on the script thread: the background thread never
    touches st.user or session state."""
    thread = threading.Thread(
        target=_record_sign_in, args=(settings, email, display_name, now),
        name="eeva-sign-in-record", daemon=True,
    )
    thread.start()
    return thread


def ensure_last_seen_seeded(signals) -> None:
    """The one-time per-session seed app.py used to read for every new
    session, now taken from `signals` (what get_all_signals() returned on
    this page). Unchanged once set: only the Signals page advances it."""
    from src.ui.ui import LAST_SEEN_KEY

    if LAST_SEEN_KEY not in st.session_state:
        st.session_state[LAST_SEEN_KEY] = seed_initial_last_seen(list(signals or []))

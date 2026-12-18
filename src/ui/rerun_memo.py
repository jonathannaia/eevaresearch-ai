"""Load once per rerun (dashboard speed pass, design/DECISIONS.md
2026-12-18).

A Streamlit rerun runs the whole page script top to bottom, and several
sections of one page used to load the same store for themselves: the
dashboard read the issuer and editorial story tables three times in one
render (the sidebar badge, the Signals feed, the "More from tracked
coverage" snapshot). `st.cache_data` alone does not fix that inside a
rerun: every cache hit returns a fresh unpickled copy, which for a few
thousand stories is real work each time.

`scope()` opens a memo for one rerun; with_chrome() opens it around the
whole page. `get_or_load(key, loader)` returns the value already loaded
in this rerun, or calls `loader` once and keeps its result until the
rerun ends. Outside a scope (workers, scripts, plain unit tests) it just
calls `loader`, so nothing outside a page render ever shares a value.

Rules this module keeps:

  * a loader that raises is NOT remembered: the exception propagates
    unchanged and the next call in the same rerun tries again, so a
    failed read can never be replayed as if it had succeeded;
  * nothing survives the rerun: the memo lives in the session's own
    script thread (`threading.local`) and is dropped when the scope
    closes, so one user's rerun can never see another's values. Values
    that are per-user must still never be put here under a key that
    does not name the user — callers pass shared, cross-user reads only;
  * callers must treat a returned value as read-only, because every
    caller in the rerun receives the same object.
"""
from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Callable, Hashable, TypeVar

T = TypeVar("T")

_STATE = threading.local()


@contextmanager
def scope():
    """One memo for the duration of the block. A nested scope reuses the
    outer one, so a page that renders another page shares its reads."""
    if getattr(_STATE, "memo", None) is not None:
        yield
        return
    _STATE.memo = {}
    try:
        yield
    finally:
        _STATE.memo = None


def get_or_load(key: Hashable, loader: Callable[[], T], remember: Callable[[T], bool] | None = None) -> T:
    """`remember`, when given, decides whether a returned value is kept
    (a value standing for a partial failure can be returned without
    being replayed to the next caller in the rerun)."""
    memo = getattr(_STATE, "memo", None)
    if memo is None:
        return loader()
    if key in memo:
        return memo[key]
    value = loader()  # an exception propagates and nothing is stored
    if remember is None or remember(value):
        memo[key] = value
    return value


def active() -> bool:
    return getattr(_STATE, "memo", None) is not None

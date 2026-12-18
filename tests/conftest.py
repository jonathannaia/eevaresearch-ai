"""Shared pytest fixtures.

Dashboard speed pass (design/DECISIONS.md 2026-12-18): the story reads
in src/ui/story_reads.py are cached across Streamlit reruns for 60
seconds, keyed by backend and cache directory. Tests build their own
stores, often under the same default cache directory, so without this a
test could be served the stories an earlier test loaded. Cleared only
when that module has been imported, so tests that never touch the UI pay
nothing."""
from __future__ import annotations

import sys

import pytest


@pytest.fixture(autouse=True)
def _fresh_story_read_cache():
    module = sys.modules.get("src.ui.story_reads")
    if module is not None:
        module.clear_cache()
    yield

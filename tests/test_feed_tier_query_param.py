"""The ?tier= query parameter after the Feed's view switch became a
filter (UI redesign item 2).

The thing most worth protecting here is not the filtering — it is that
_resolve_active_tier_view() writes to st.query_params, and writing a
query param triggers a Streamlit rerun. A normalisation that writes
unconditionally reruns forever. The guard is "only write when the raw
value actually differs from the target", and these tests pin it,
including for the two values the vocabulary gained.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

from src.ui.pages import daily_news as D


class _Params(dict):
    """Stands in for st.query_params, counting writes. A rerun loop
    shows up here as a write on a run that should have written
    nothing."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.writes: list[tuple[str, str]] = []

    def __setitem__(self, key, value):
        self.writes.append((key, value))
        super().__setitem__(key, value)


def _resolve(initial: dict) -> tuple[str, _Params]:
    params = _Params(initial)
    with patch.object(D.st, "query_params", params):
        resolved = D._resolve_active_tier_view()
    return resolved, params


@pytest.mark.parametrize("value", ["high_signal", "watchlist", "background", "all"])
def test_every_valid_value_resolves_to_itself_and_writes_nothing(value):
    """The load-bearing case: a run that reads a canonical value must
    not write, because a write is a rerun and the next run would read
    the same value and write again."""
    resolved, params = _resolve({"tier": value})
    assert resolved == value
    assert params.writes == [], "writing on an already-canonical value is a rerun loop"


@pytest.mark.parametrize("bad", ["", "HIGH_SIGNAL", "high-signals", "nonsense", "High Signal", "early"])
def test_an_invalid_value_normalises_once_to_the_default(bad):
    resolved, params = _resolve({"tier": bad})
    assert resolved == D._DEFAULT_TIER_QUERY_VALUE
    assert params.writes == [("tier", D._DEFAULT_TIER_QUERY_VALUE)]


def test_normalising_settles_on_the_very_next_run():
    """One write, then silence — the property that makes the loop
    terminate. Simulated as Streamlit would: normalise, rerun, resolve
    again against the value just written."""
    _, params = _resolve({"tier": "nonsense"})
    assert len(params.writes) == 1
    resolved_again, params_again = _resolve(dict(params))
    assert resolved_again == D._DEFAULT_TIER_QUERY_VALUE
    assert params_again.writes == [], "the second run wrote again — this loops forever"


def test_a_missing_parameter_normalises_once_and_then_settles():
    resolved, params = _resolve({})
    assert resolved == D._DEFAULT_TIER_QUERY_VALUE
    assert len(params.writes) == 1
    _, again = _resolve(dict(params))
    assert again.writes == []


def test_other_query_parameters_are_never_touched():
    """st.query_params is a mapping over the whole query string. A
    reader arriving with their own parameters must keep them."""
    params = _Params({"tier": "nonsense", "company": "NVIDIA", "utm_source": "email"})
    with patch.object(D.st, "query_params", params):
        D._resolve_active_tier_view()
    assert params["company"] == "NVIDIA"
    assert params["utm_source"] == "email"
    assert [k for k, _ in params.writes] == ["tier"]


def test_the_default_still_excludes_background():
    """"Hide Background by default" is this, not a separate rule: the
    default tier value has never included Background and still does
    not."""
    assert D._DEFAULT_TIER_QUERY_VALUE == D._HIGH_SIGNALS_QUERY_VALUE
    assert D._DEFAULT_TIER_QUERY_VALUE != D._BACKGROUND_QUERY_VALUE
    assert D._DEFAULT_TIER_QUERY_VALUE != D._ALL_TIERS_QUERY_VALUE


def test_the_url_vocabulary_is_not_the_display_label_or_the_stored_enum():
    """"watchlist" stays spelled that way in the URL even though the
    tier is displayed as "Early" and stored as "Watchlist" — three
    vocabularies kept deliberately separate, so a rename in one never
    silently breaks a bookmark."""
    from src.models.daily_news_models import NewsMaterialityTier
    from src.ui.components.tier_labels import tier_display_label

    assert D._WATCHLIST_QUERY_VALUE == "watchlist"
    assert tier_display_label(NewsMaterialityTier.WATCHLIST) == "Early"
    assert NewsMaterialityTier.WATCHLIST.value == "Watchlist"
    assert D._TIER_SWITCH_LABELS[D._WATCHLIST_QUERY_VALUE] == "Early"

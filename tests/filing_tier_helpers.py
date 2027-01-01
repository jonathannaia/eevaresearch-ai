"""Test helper: a filing story's tier before the evidence cap.

Since 2027-01-01 a DART or EDGAR story the event rules put at High is
Watchlist when its card carries no evidence from the filing (reason
`filing_tier_cap:no_filing_excerpt`): no excerpt and no checked
field-table excerpt (2027-01-02). Many fixtures pin the event rule
itself on a Korean excerpt with no translation, some of them a table
too short to read back; they assert the tier the event rule gave through
this, and the cap itself is pinned in tests/test_filing_classification_leftovers.py
and tests/test_dart_field_table.py.
"""
from __future__ import annotations

from src.data_access.daily_news.filing_signal_bridge import TIER_CAP_NO_FILING_EXCERPT
from src.models.daily_news_models import NewsMaterialityTier

NO_EXCERPT_CAP = f"filing_tier_cap:{TIER_CAP_NO_FILING_EXCERPT}"


def event_tier(story) -> NewsMaterialityTier:
    """The tier the event rules gave `story`: High when only the evidence
    cap (which applies to High alone) took it to Watchlist."""
    if NO_EXCERPT_CAP in tuple(story.materiality_reasons or ()):
        assert story.materiality_tier is NewsMaterialityTier.WATCHLIST
        return NewsMaterialityTier.HIGH_SIGNAL
    return story.materiality_tier

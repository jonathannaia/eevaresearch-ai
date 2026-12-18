"""scripts/repair_filing_field_notes.py never writes a revision row with
no tier: editorial_story_revisions.new_tier is NOT NULL (2026-12-18)."""
from __future__ import annotations

from scripts import repair_filing_field_notes as repair


def test_a_story_with_no_stored_tier_is_skipped_and_listed():
    row = {
        "id": "filing:OpenDART / DART:00126566:20261204800005", "headline": "h", "materiality_tier": None,
        "materiality_reasons": "[]", "matched_companies_json": "[]", "field_note": None,
    }
    (skip,) = repair.plan([row], {}, {}, {}, now="2026-12-18T09:00:00+00:00")
    assert isinstance(skip, repair.Skip)
    assert skip.reason == "[SKIPPED: no stored tier]"

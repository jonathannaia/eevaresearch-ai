"""Bare common names and a wholly owned subsidiary's brand as editorial
company aliases (2026-12-18): "Marvell", "Samsung", "Solidigm"."""
from __future__ import annotations

import json

import pytest

from scripts import repair_editorial_bare_name_tags as repair
from src.data_access.daily_news.editorial_admission import assess_admission
from src.data_access.daily_news.editorial_matching import match_companies, matched_companies_and_themes

MARVELL = "Marvell Technology, Inc."
SAMSUNG = "Samsung Electronics"
HYNIX = "SK Hynix"


def _tags(headline: str, excerpt: str | None = None) -> tuple[str, ...]:
    matched, themes = matched_companies_and_themes(headline, excerpt)
    decision = assess_admission(headline, excerpt, matched, themes, ())
    return tuple(decision.identified_companies) if decision.admitted else ()


@pytest.mark.parametrize("headline, company", [
    ("Marvell to buy Lumentum in $115 billion all-stock deal", MARVELL),
    ("Samsung expands Taylor, Texas site to five fabs in up to $133 billion plan", SAMSUNG),
    ("Solidigm confirms plans to build a fab in the US", HYNIX),
])
def test_the_three_production_headlines_are_tagged_through_the_headline(headline, company):
    assert company in match_companies(headline)
    assert company in _tags(headline)


@pytest.mark.parametrize("text", [
    "Samsung Group chairman Lee Jae-yong meets Musk",
    "Samsung group affiliates raise dividends",
    "Samsung SDI wins battery order",
    "Samsung C&T bids for a nuclear plant",
    "Samsung Biologics expands its plant",
    "Samsung Heavy Industries wins LNG carrier order",
    "Samsung Life Insurance posts profit",
    "Samsung Display ships foldable OLED panels",
    "Samsung E&A wins a refinery contract",
])
def test_samsung_group_and_the_other_group_companies_are_not_samsung_electronics(text):
    assert SAMSUNG not in match_companies(text)


def test_samsung_electro_mechanics_is_its_own_company():
    assert match_companies("Samsung Electro-Mechanics expands its MLCC plant") == (
        "SAMSUNG ELECTRO-MECHANICS Co., Ltd.",
    )


@pytest.mark.parametrize("text", [
    "Samsung's HBM4 passes qualification",
    "Samsung Foundry wins a 2nm order",
    "Samsung Lifestyle TVs go on sale",  # "Life" guards a word, not a prefix
])
def test_samsung_still_names_the_company_elsewhere(text):
    assert SAMSUNG in match_companies(text)


def test_brand_aliases_stay_case_sensitive():
    assert SAMSUNG not in match_companies("SAMSUNG shares rise")
    assert MARVELL not in match_companies("a marvell of engineering")


def test_earlier_guards_are_unchanged():
    assert match_companies("Koh Young-ho said") == ()
    assert "PSK INC." not in match_companies("피에스케이 홀딩스는")


# --- the add-only repair's plan ----------------------------------------------

def _row(story_id, headline, companies=(), excerpt=None, tier="High Signal", reasons=(), duplicate_of=None):
    return {
        "id": story_id, "publisher": "Tom's Hardware", "headline": headline, "excerpt": excerpt,
        "matched_companies_json": json.dumps(list(companies)), "identified_companies_json": json.dumps(list(companies)),
        "materiality_tier": tier, "materiality_reasons": json.dumps(list(reasons)),
        "duplicate_of_story_id": duplicate_of,
    }


def test_the_repair_adds_and_never_removes():
    rows = [
        _row("e-1", "Samsung expands Taylor, Texas site to five fabs in up to $133 billion plan"),
        _row("e-2", "Samsung, SK hynix slide 10% as AI data center fears spread", companies=("SK Hynix",)),
        _row("e-3", "Samsung Group chairman meets Musk"),
    ]
    additions = {a.story_id: a for a in repair.plan(rows)}
    assert set(additions) == {"e-1", "e-2"}
    assert additions["e-1"].new_companies == (SAMSUNG,)
    assert additions["e-2"].new_companies == ("SK Hynix", SAMSUNG)
    assert additions["e-2"].new_identified == ("SK Hynix", SAMSUNG)


def test_the_repair_never_tags_a_linked_duplicate_or_a_filing_story():
    rows = [
        _row("e-dup", "Samsung to Expand US Chip Investment to $133 Billion", tier="Background",
             reasons=("same_story_duplicate_of:Korea IT Times",), duplicate_of="e-1"),
        _row("filing:OpenDART / DART:00126380:20261209800011", "Samsung Electronics — Capital Raise"),
    ]
    assert repair.plan(rows) == []


def test_the_repair_only_adds_the_alias_companies():
    # A gain for any other company has another cause; not applied here.
    rows = [_row("e-4", "NVIDIA announces new GPU")]
    assert repair.plan(rows) == []


def test_the_samsung_guard_names_the_group_and_its_companies():
    from src.data_access.daily_news import company_aliases

    guard = company_aliases.alias_not_followed_by("Samsung")
    assert {"Group", "Electro-Mechanics", "Display", "SDI", "C&T", "Biologics"} <= set(guard)
    # Wholly owned units and divisions are not in it.
    assert not {"Foundry", "Semiconductor", "Austin Semiconductor"} & set(guard)

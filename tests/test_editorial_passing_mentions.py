"""The lede rule (2026-12-18): a company the headline does not name is
tagged only when the description's lede names it too."""
from __future__ import annotations

from src.data_access.daily_news.editorial_admission import (
    LEDE_MIN_CHARS,
    _admission_attributed_companies,
    _combined_text,
    companies_named_in_passing,
    lede,
)
from scripts.repair_editorial_passing_mentions import (
    LEDE_CHECKED_BY_HAND,
    lede_fully_stored,
    plan,
)

# Business Korea, 2026-12-18 (abridged; the feed's description is the
# whole article). Wolfspeed appears only far down.
MICRON_TITLE = "Micron-Apple Alliance Tests Korea’s Memory Crown"
MICRON_DESCRIPTION = (
    "Micron to build a $25 billion U.S. HBM production facility, making Memory supply-chain cooperation worth of "
    "$8.5 billion with Apple Following its official announcement to establish a $25 billion advanced packaging "
    "production facility for high bandwidth memory (HBM) in the United States, Micron Technology, the largest memory "
    "semiconductor company in the United States, has agreed to establish a memory semiconductor cooperation system "
    "with Apple worth $8.5 billion. "
    "Micron announced on Dec. 17 (local time) that it will invest $25 billion to establish its first HBM advanced "
    "packaging production facility in the United States, located in Marcy, New York. "
    "Micron plans to lease a portion of Wolfspeed’s existing cleanroom facilities located in Marcy to secure "
    "advanced packaging capabilities starting in 2028. "
    "However, South Korean companies such as Samsung Electronics and SK Hynix have played a core role in the supply "
    "of HBM."
)
# The Korea Herald, 2026-12-18: the description's opening.
GRID_TITLE = "Tightened power grid rules stall foreign, local AI data center builds"
GRID_DESCRIPTION = (
    "South Korea's AI hub ambitions are colliding with tightened electricity rules, delaying domestic and foreign "
    "data centers and steering global tech firms toward leasing local capacity. Local media reported Dec. 13 that "
    "Microsoft's 125-megawatt Phase 3 expansion in Busan's Gangseo District stalled over grid hurdles and could move "
    "to Japan, where Microsoft unveiled a $10 billion AI investment plan in April."
)


def _attributed(title, description, companies):
    return _admission_attributed_companies(_combined_text(title, description), title, tuple(companies))


def test_wolfspeed_named_far_down_is_not_tagged():
    companies = ("Micron Technology", "SK Hynix", "Samsung Electronics", "Wolfspeed, Inc.")
    assert "Wolfspeed, Inc." not in _attributed(MICRON_TITLE, MICRON_DESCRIPTION, companies)


def test_microsoft_in_a_background_clause_is_not_tagged():
    assert _attributed(GRID_TITLE, GRID_DESCRIPTION, ("Microsoft Corporation",)) == []


def test_a_company_the_lede_names_keeps_its_tag():
    title = "Arm CEO says he's more confident its new AI chip can meet a loftier $2B revenue goal"
    description = (
        "Arm Holdings CEO Rene Haas said Wednesday he is increasingly confident the chip designer can secure enough "
        "supply to meet $2 billion in customer demand. Arm Holdings announced the chip in October."
    )
    assert _attributed(title, description, ("Arm Holdings plc",)) == ["Arm Holdings plc"]


def test_a_company_in_the_headline_keeps_its_tag_whatever_the_lede_says():
    title = "Microsoft signs $10 billion power deal"
    description = "A long opening sentence about the grid that never names the company at all, " * 3 + "Microsoft signed it."
    assert _attributed(title, description, ("Microsoft Corporation",)) == ["Microsoft Corporation"]


def test_the_lede_runs_past_an_abbreviation_split():
    opening = lede(MICRON_DESCRIPTION)
    assert len(opening) >= LEDE_MIN_CHARS
    assert opening.startswith("Micron to build a $25 billion U.S. HBM production facility")
    assert "Wolfspeed" not in opening


def test_a_short_description_is_all_lede():
    assert lede("Short one. Two.") == "Short one. Two."


def test_companies_named_in_passing():
    assert companies_named_in_passing(
        GRID_TITLE, GRID_DESCRIPTION[:240], ("Microsoft Corporation",),
    ) == ("Microsoft Corporation",)
    assert companies_named_in_passing(
        "Microsoft signs deal", GRID_DESCRIPTION, ("Microsoft Corporation",),
    ) == ()


# --- the repair --------------------------------------------------------

def test_lede_fully_stored():
    assert lede_fully_stored(GRID_DESCRIPTION) is True
    # The Micron excerpt was stored cut at the abbreviation.
    assert lede_fully_stored("Micron to build a $25 billion U.S.") is False
    assert lede_fully_stored(None) is False


def _row(story_id, headline, excerpt, companies, tier="High Signal"):
    import json
    return dict(id=story_id, publisher="P", headline=headline, excerpt=excerpt, materiality_tier=tier,
                matched_companies_json=json.dumps(list(companies)), materiality_reasons=None)


def test_repair_removes_only_passing_tags_and_keeps_unchecked_ones():
    rows = [
        _row("editorial-5b9ccd6580e32bdf", GRID_TITLE, GRID_DESCRIPTION, ["Microsoft Corporation"]),
        _row("editorial-8014229af91af255", MICRON_TITLE, "Micron to build a $25 billion U.S.", ["Wolfspeed, Inc."]),
        _row("editorial-unchecked", "Some headline", "A short cut excerpt.", ["NVIDIA"]),
        _row("editorial-kept", "Microsoft signs deal", GRID_DESCRIPTION, ["Microsoft Corporation"]),
        _row("editorial-untiered", GRID_TITLE, GRID_DESCRIPTION, ["Microsoft Corporation"], tier=None),
        _row("filing:OpenDART / DART:1:2", GRID_TITLE, GRID_DESCRIPTION, ["Microsoft Corporation"]),
    ]
    removals, unchecked = plan(rows)
    assert {r.story_id: r.new_companies for r in removals} == {
        "editorial-5b9ccd6580e32bdf": (),
        "editorial-8014229af91af255": (),
        "editorial-untiered": (),
    }
    assert "editorial-8014229af91af255" in LEDE_CHECKED_BY_HAND
    assert [r.story_id for r in removals if not r.writable] == ["editorial-untiered"]
    assert [u.story_id for u in unchecked] == ["editorial-unchecked"]

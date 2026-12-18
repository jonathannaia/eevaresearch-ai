"""Headline-actor veto (2026-12-18): a headline that opens with a named
actor ("Micron announces ...") says whose story it is, so a tracked
company mentioned only in the excerpt is not attributed through the
action-language route. Live case: the Tom's Hardware Micron story was
tagged SK Hynix because "SK hynix" sat within 50 characters of the
excerpt's own "announced"."""
from __future__ import annotations

from src.data_access.daily_news.editorial_admission import (
    _admission_attributed_companies,
    _combined_text,
    _headline_actor,
    companies_vetoed_by_headline_actor,
)
from scripts import repair_editorial_headline_actor as repair

MICRON_TITLE = "Micron announces $25 billion HBM packaging facility in New York state"
MICRON_EXCERPT = (
    "Micron announced that it will spend $25 billion to build a packaging facility in Marcy, New York, "
    "focusing on high-bandwidth memory chips. The site is expected to start outputting chips in 2031 and "
    "create 18,000 jobs in the area. This is just the second HBM packaging plant to be announced in the "
    "U.S., after SK hynix's $4-billion project in West Lafayette, Indiana."
)


def _attributed(title, excerpt, companies):
    return _admission_attributed_companies(_combined_text(title, excerpt), title, tuple(companies))


def test_micron_story_is_not_attributed_to_sk_hynix():
    assert _headline_actor(MICRON_TITLE) == "Micron"
    assert _attributed(MICRON_TITLE, MICRON_EXCERPT, ["SK Hynix"]) == []


def test_without_the_veto_the_excerpt_verb_alone_would_attribute_sk_hynix():
    """Under a headline with no leading actor the veto does not apply,
    so an excerpt verb next to SK hynix in the LEDE still attributes it.
    The Micron excerpt itself names SK hynix only after its lede, so
    since 2026-12-18 the lede rule keeps it out there too."""
    title = "Report: HBM packaging plants are coming to the US"
    assert _headline_actor(title) is None
    lede_excerpt = (
        "SK hynix announced it will build a $4-billion HBM packaging plant in West Lafayette, Indiana, "
        "the first of its kind in the US, with output expected in 2028 and some 1,000 jobs."
    )
    assert _attributed(title, lede_excerpt, ["SK Hynix"]) == ["SK Hynix"]
    assert _attributed(title, MICRON_EXCERPT, ["SK Hynix"]) == []


def test_company_named_in_the_headline_keeps_its_tag():
    title = "SK hynix announces $4 billion HBM packaging plant in Indiana"
    excerpt = "SK hynix announced it will build an advanced packaging plant in West Lafayette, Indiana."
    assert _attributed(title, excerpt, ["SK Hynix"]) == ["SK Hynix"]


def test_headline_actor_company_keeps_its_tag_and_excerpt_only_company_loses_it():
    title = "Qualcomm to acquire PickNik Robotics and keep MoveIt open-source"
    excerpt = "Qualcomm Technologies Inc. today said it has agreed to acquire PickNik Inc., an Nvidia partner."
    assert companies_vetoed_by_headline_actor(title, excerpt, ("Qualcomm Incorporated", "NVIDIA")) == ("NVIDIA",)


def test_excerpt_defining_the_actor_as_the_company_keeps_the_tag():
    """"TI reports ..." is Texas Instruments' own release: the excerpt
    introduces TI as its short name, so TI is not someone else."""
    title = "TI reports third quarter 2026 financial results and shareholder returns"
    excerpt = (
        "DALLAS, Oct. 21, 2026 /PRNewswire/ -- Texas Instruments Incorporated (TI) (Nasdaq: TXN) today "
        "reported third quarter revenue of $6.06 billion."
    )
    assert companies_vetoed_by_headline_actor(title, excerpt, ("Texas Instruments Incorporated",)) == ()
    assert _attributed(title, excerpt, ["Texas Instruments Incorporated"]) == ["Texas Instruments Incorporated"]


def test_headline_without_a_leading_actor_vetoes_nothing():
    assert companies_vetoed_by_headline_actor(
        "Intel and Micron announce memory partnership", "Intel announced ...", ("Intel Corp.",),
    ) == ()


def test_repair_plan_removes_only_vetoed_tags_and_never_adds():
    rows = [
        {"id": "a", "publisher": "Tom's Hardware", "headline": MICRON_TITLE, "excerpt": MICRON_EXCERPT,
         "matched_companies_json": '["SK Hynix"]', "materiality_tier": "High Signal", "materiality_reasons": None},
        {"id": "b", "publisher": "X", "headline": "SK hynix announces HBM4 mass production",
         "excerpt": "SK hynix announced mass production.", "matched_companies_json": '["SK Hynix"]',
         "materiality_tier": "High Signal", "materiality_reasons": None},
        {"id": "c", "publisher": "X", "headline": "Memory prices rise", "excerpt": "Samsung and SK hynix ...",
         "matched_companies_json": '[]', "materiality_tier": "Background", "materiality_reasons": None},
    ]
    planned = repair.plan(rows)
    assert [p.story_id for p in planned] == ["a"]
    assert planned[0].removed == ("SK Hynix",)
    assert planned[0].new_companies == ()

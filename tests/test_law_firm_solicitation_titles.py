"""Law-firm class-action solicitations are dropped on their title
(2026-12-18). Headlines are production ones, 2026-12-18."""
from __future__ import annotations

import pytest

from src.data_access.daily_news.editorial_admission import (
    _boundary_pattern,
    assess_admission,
    law_firm_solicitation_title,
)
from scripts.repair_suppress_law_firm_solicitations import NO_STORED_TIER, plan

SOLICITATIONS = [
    "ASTS INVESTOR ALERT: AST SpaceMobile, Inc. Investors with Substantial Losses May Seek to Lead Class Action "
    "Lawsuit Before November 13, 2026 Deadline, Robbins Geller Rudman & Dowd LLP Announces",
    "Bronstein, Gewirtz & Grossman LLC Urges Alphabet Inc. Investors to Act: Class Action Filed Alleging Investor Harm",
    "MNTK SHAREHOLDER ACTION REMINDER: Faruqi & Faruqi, LLP Reminds Montauk Renewables (NASDAQ: MNTK) Investors of "
    "Securities Class Action Lawsuit Deadline on January 25, 2027",
    "BAC Investors Have Opportunity to Lead Bank of America Corporation Securities Fraud Lawsuit with SBS Law",
    "BA DEADLINE: SueWallSt Reminds The Boeing Company Investors of Upcoming Securities Class Action Deadline",
    "NVDA ALERT: Hagens Berman Updates NVIDIA Corporation (NASDAQ: NVDA) Investors on New Reporting Regarding "
    "Extended Payment Terms Amid Securities Class Action and Regulatory Scrutiny",
    "ASTS Deadline in 20 Days: AST SpaceMobile, Inc Class Action Lawsuit: Investors Face November 13, 2026, "
    "Deadline - Kessler Topaz Meltzer & Check, LLP",
    "TCOM UPCOMING DEADLINE: SueWallSt Alerts Trip.com Group Limited Stockholders of Securities Class Action - "
    "Contact the Firm",
    "FMC Corporation Sued for Securities Law Violations - Contact the DJS Law Group to Discuss Your Rights - FMC",
    "BULL 3-DAY DEADLINE ALERT: Webull Investors with Substantial Losses Encouraged to Contact Hagens Berman Before "
    "Dec. 7th Deadline in Securities Class Action",
    "Gildan Activewear Inc. (GIL) Class Action Lawsuit: Investors Face December 14 2026, Deadline - Kessler Topaz "
    "Meltzer & Check, LLP",
    "SueWallSt Reminds Everest Group, Ltd. Investors of Upcoming Securities Class Action Deadline",
    "Hagens Berman Updates NVIDIA Corporation (NASDAQ: NVDA) Investigation Following Board Reinstatement of CEO "
    "Jensen Huang Amid Ongoing Securities Class Action and Regulatory Probes",
]

NEWS = [
    "MEDIA ALERT: Equinix to Speak at Upcoming Investor Conference",
    "Microsoft sued by families over AI chatbot claims",
    "Judge dismisses shareholder lawsuit against Intel over foundry losses",
    "Micron lawsuit claims Chinese rival stole DRAM trade secrets",
    "Samsung Electronics investors cheer record HBM orders",
    "NVIDIA announces $5 billion investment in Intel",
    "SEC opens investigation into crypto miner's accounting",
]


@pytest.mark.parametrize("title", SOLICITATIONS)
def test_solicitation_titles_are_matched(title):
    assert law_firm_solicitation_title(title)


@pytest.mark.parametrize("title", NEWS)
def test_news_titles_are_not_matched(title):
    assert law_firm_solicitation_title(title) is None


def test_a_solicitation_is_dropped_even_with_anchor_evidence():
    decision = assess_admission(
        SOLICITATIONS[0], "AST SpaceMobile, Inc. shares fell 20%.", ("AST SpaceMobile, Inc.",), (),
        ("quantified_change:price_drop",),
    )
    assert decision.admitted is False
    assert decision.reason.startswith("law_firm_solicitation_title:")


def test_the_firm_name_alone_is_not_a_solicitation():
    # A plaintiff firm's own advert without solicitation wording is left
    # alone: matching firm names was ruled out.
    title = "International Business Machines Corporation (IBM) $68 Billion Wipeout Amid Z Shortfall Triggers Investigation - HBSS"
    assert law_firm_solicitation_title(title) is None


def test_boundary_pattern_matches_a_phrase_ending_in_punctuation():
    # Before 2026-12-18 a trailing \b after ":" required a word character
    # next, so "investor alert:" never matched "INVESTOR ALERT: AST".
    assert _boundary_pattern("investor alert:").search("ASTS INVESTOR ALERT: AST SpaceMobile".lower())
    assert _boundary_pattern("alert").search("an alert today")
    assert not _boundary_pattern("alert").search("alerted")


def _row(story_id, headline, tier="Background", **extra):
    row = dict(id=story_id, publisher="PR Newswire", headline=headline, materiality_tier=tier,
               duplicate_of_story_id=None, status="published")
    row.update(extra)
    return row


def test_repair_plan_selects_solicitations_only():
    rows = [
        _row("editorial-1", SOLICITATIONS[0]),
        _row("editorial-2", NEWS[0]),
        _row("editorial-3", SOLICITATIONS[1], duplicate_of_story_id="editorial-1"),
        _row("filing:OpenDART / DART:1:2", SOLICITATIONS[2]),
        _row("editorial-4", SOLICITATIONS[3], status="suppressed"),
    ]
    planned = plan(rows)
    assert [p.story_id for p in planned] == ["editorial-1", "editorial-3"]
    assert planned[1].duplicate_of == "editorial-1"


def test_repair_plan_marks_an_untiered_story_unwritable():
    (item,) = plan([_row("editorial-1", SOLICITATIONS[0], tier=None)])
    assert item.writable is False
    assert NO_STORED_TIER == "[SKIPPED: no stored tier]"

"""FPI F2: the 6-K content classifier (src/data_access/edgar/
six_k_classifier.py), tested on the 133 stored 6-Ks in
tests/fixtures/edgar_6k/ only. Nothing here reads the network.

Three kinds of check:
- every announcement's class matches the reviewed golden file
  (expected_classes.json);
- the real examples that design/research/fpi-coverage.md §3.1 names for
  each class get that class, independently of the golden file;
- the ordering and title-only rules that decide hard cases.
"""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from src.data_access.edgar import edgar_rules
from src.data_access.edgar import six_k_classifier as classifier
from src.data_access.edgar import six_k_document_map as document_map

FIXTURES = Path(__file__).parent / "fixtures" / "edgar_6k"
MANIFEST = {e["accession"]: e for e in json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))}
EXPECTED = json.loads((FIXTURES / "expected_classes.json").read_text(encoding="utf-8"))


def _bytes(accession: str, filename: str) -> bytes:
    return gzip.decompress((FIXTURES / accession / f"{filename}.gz").read_bytes())


def _map(accession: str) -> document_map.SixKDocumentMap:
    entry = MANIFEST[accession]
    index = _bytes(accession, f"{accession}-index.htm").decode("utf-8")
    documents = {name: _bytes(accession, name) for name in entry["documents"]}
    return document_map.map_filing(index, accession, entry["primary_document"], documents)


_CLASSIFIED: dict[str, tuple[classifier.Announcement, ...]] = {}


def _classified(accession: str) -> tuple[classifier.Announcement, ...]:
    if accession not in _CLASSIFIED:
        _CLASSIFIED[accession] = classifier.classify_map(_map(accession), MANIFEST[accession]["form"])
    return _CLASSIFIED[accession]


def _classes(accession: str) -> list[str]:
    return [a.class_key for a in _classified(accession)]


# ---------------------------------------------------------------------------
# The golden file


def test_the_golden_file_is_for_this_classifier_version():
    assert EXPECTED["classifier_version"] == classifier.CLASSIFIER_VERSION
    assert set(EXPECTED["filings"]) == set(MANIFEST)


@pytest.mark.parametrize("accession", sorted(MANIFEST))
def test_every_announcement_matches_the_reviewed_class(accession):
    got = [
        {k: v for k, v in a.to_dict().items() if k in EXPECTED["filings"][accession][0]}
        for a in _classified(accession)
    ] if EXPECTED["filings"][accession] else []
    assert got == EXPECTED["filings"][accession]


def test_one_class_per_announcement_not_per_6k():
    # 198 announcements in 133 6-Ks: a multi-announcement 6-K gets one row
    # per announcement.
    assert sum(len(_classified(a)) for a in MANIFEST) == 198
    assert sum(len(v) for v in EXPECTED["filings"].values()) == 198


# ---------------------------------------------------------------------------
# fpi-coverage.md §3.1: the real examples of each class

_SECTION_3_1 = [
    # Monthly revenue
    ("0001046179-26-000870", 1, "monthly_revenue"),
    ("0000950103-26-019019", 1, "monthly_revenue"),
    ("0001193125-26-448404", 1, "monthly_revenue"),
    ("0001193125-26-492565", 1, "monthly_revenue"),
    # Results releases
    ("0001046179-26-000726", 1, "results_release"),
    ("0001628280-26-065813", 1, "results_release"),
    ("0000950103-26-016324", 1, "results_release"),
    ("0001973239-26-000141", 1, "results_release"),
    ("0001178913-26-004949", 1, "results_release"),
    ("0001178913-26-005034", 1, "results_release"),
    ("0001178913-26-005000", 1, "results_release"),
    ("0001171843-26-007146", 1, "results_release"),
    ("0001193125-26-436478", 1, "results_release"),
    ("0001104659-26-126008", 1, "results_release"),
    ("0001104659-26-117972", 1, "results_release"),
    # Interim statements or reports without a release
    ("0001104659-26-126238", 1, "interim_report"),
    ("0001193125-26-454312", 1, "interim_report"),
    # Annual reports furnished on 6-K
    ("0001973239-26-000135", 1, "annual_report"),
    ("0001628280-26-011377", 2, "annual_report"),
    # Guidance on its own
    ("0001178913-26-004767", 1, "guidance"),
    # Capex plans
    ("0001046179-26-000878", 1, "capex_plan"),
    ("0001046179-26-000797", 1, "capex_plan"),
    ("0001193125-26-498401", 2, "capex_plan"),
    # Routine purchases
    ("0001193125-26-507315", 1, "routine_purchase"),
    ("0001193125-26-511229", 1, "routine_purchase"),
    ("0001193125-26-464702", 1, "routine_purchase"),
    # Acquisitions and disposals
    ("0000947871-26-001078", 1, "acquisition_disposal"),
    ("0000947871-26-001112", 1, "acquisition_disposal"),
    ("0000947871-26-001103", 1, "acquisition_disposal"),
    ("0001104659-26-112824", 1, "acquisition_disposal"),
    ("0001171843-26-004416", 1, "acquisition_disposal"),
    ("0001193125-26-511227", 1, "acquisition_disposal"),
    # Agreements
    ("0000947871-26-001106", 1, "agreement"),
    ("0001178913-26-004972", 1, "agreement"),
    ("0001178913-26-004752", 1, "agreement"),
    ("0001104659-26-105749", 1, "agreement"),
    # Financing
    ("0001104659-26-117978", 1, "financing"),
    ("0001193125-26-513910", 1, "financing"),
    ("0001193125-26-492561", 1, "financing"),
    # Management changes
    ("0001178913-26-005794", 1, "management_change"),
    ("0001628280-26-078749", 1, "management_change"),
    ("0001973239-26-000155", 1, "management_change"),
    ("0001193125-26-429369", 1, "management_change"),
    # Dividends
    ("0001193125-26-424083", 1, "dividend"),
    ("0001046179-26-000807", 1, "dividend"),
    # Shareholder meetings
    ("0001628280-26-016671", 1, "shareholder_meeting"),
    ("0001628280-26-026703", 1, "shareholder_meeting"),
    ("0001973239-26-000161", 1, "shareholder_meeting"),
    ("0001973239-26-000128", 1, "shareholder_meeting"),
    ("0001178913-26-004761", 1, "shareholder_meeting"),
    ("0001178913-26-005369", 1, "shareholder_meeting"),
    ("0001178913-26-003316", 1, "shareholder_meeting"),
    ("0001171843-26-004076", 1, "shareholder_meeting"),
    ("0001171843-26-005436", 1, "shareholder_meeting"),
    ("0001193125-26-397926", 1, "shareholder_meeting"),
    ("0001046179-26-000876", 1, "shareholder_meeting"),
    # Share buybacks
    ("0001178913-26-004385", 1, "share_buyback"),
    ("0001628280-26-081208", 1, "share_buyback"),
    ("0000947871-26-001067", 1, "share_buyback"),
    ("0001104659-26-136797", 1, "share_buyback"),
    ("0001104659-26-135481", 1, "share_buyback"),
    # Insider and month-end reports
    ("0001046179-26-000884", 1, "insider_report"),
    ("0001104659-26-139382", 1, "insider_report"),
    ("0001193125-26-492561", 2, "insider_report"),
    ("0001104659-26-126552", 1, "insider_report"),
    # Notices
    ("0001178913-26-005440", 1, "notice"),
    ("0001178913-26-005111", 1, "notice"),
    ("0001193125-26-456932", 1, "notice"),
    ("0001193125-26-473004", 1, "notice"),
    ("0000947871-26-001013", 1, "notice"),
    ("0001178913-26-004755", 1, "notice"),
    ("0001178913-26-004775", 1, "notice"),
    ("0001193125-26-417926", 1, "notice"),
    ("0001104659-26-132970", 1, "notice"),
    ("0001193125-26-473064", 1, "notice"),
    # Statements on incidents or news
    ("0001046179-26-000800", 1, "incident_statement"),
    ("0001193125-26-419602", 1, "incident_statement"),
    # Amendments (6-K/A)
    ("0001193125-26-413417", 1, "amendment"),
]


@pytest.mark.parametrize("accession, index, expected", _SECTION_3_1)
def test_each_section_3_1_example_gets_its_class(accession, index, expected):
    assert _classes(accession)[index - 1] == expected


@pytest.mark.parametrize("accession", [
    "0001046179-26-000801", "0001193125-26-435003", "0001193125-26-329634", "0001973239-26-000142",
])
def test_an_oversized_statement_exhibit_is_not_read_not_guessed(accession):
    # §3.1 interim statements over the size cap: the map has no text for
    # them, so the classifier says "not read" instead of guessing a class.
    announcements = _classified(accession)
    assert [a.class_key for a in announcements] == ["not_read"]
    assert announcements[0].title == "" and announcements[0].matched_term is None


# ---------------------------------------------------------------------------
# Multi-announcement 6-Ks, amendments and attachments


def test_nokias_seven_managers_transactions_are_seven_insider_reports():
    assert _classes("0001104659-26-126794") == ["insider_report"] * 7


def test_umcs_bundle_classifies_each_announcement_on_its_own():
    assert _classes("0001193125-26-487665") == [
        "routine_purchase", "routine_purchase", "routine_purchase", "routine_purchase",
        "insider_report", "monthly_revenue",
    ]


def test_a_6k_amendment_keeps_the_amended_content_class_in_its_category():
    (announcement,) = _classified("0001193125-26-413417")
    assert announcement.class_key == "amendment"
    assert announcement.content_class == "financing"
    assert announcement.category == "amended_financing_or_debt"


def test_results_exhibits_attach_to_the_release_and_stay_separate_rows():
    announcements = _classified("0001628280-26-065813")
    assert [(a.class_key, a.attached_to) for a in announcements] == [
        ("results_release", None), ("results_release", 1), ("interim_report", 1),
    ]
    assert [a.source_document for a in announcements] == [
        MANIFEST["0001628280-26-065813"]["documents"][0],
        MANIFEST["0001628280-26-065813"]["documents"][1],
        MANIFEST["0001628280-26-065813"]["documents"][2],
    ]


def test_announcements_in_one_document_never_attach_to_each_other():
    # UMC and Nokia split one document into several announcements; each
    # is its own event.
    for accession in ("0001193125-26-487665", "0001104659-26-126794"):
        assert all(a.attached_to is None for a in _classified(accession))


def test_an_unmapped_map_has_no_announcements():
    assert classifier.classify_map(document_map.read_failed("index_unavailable"), "6-K") == ()
    assert classifier.classify_map(document_map.SixKDocumentMap(status=document_map.STATUS_NO_CONTENT), "6-K") == ()


def test_every_row_names_its_source_document_and_block():
    for accession in MANIFEST:
        six_k_map = _map(accession)
        for announcement, block in zip(_classified(accession), six_k_map.blocks):
            assert announcement.source_document == block.filename
            assert announcement.block_ordinal == block.ordinal
            assert announcement.block_kind == block.kind


# ---------------------------------------------------------------------------
# Rules that decide hard cases


def _block(*lines: str) -> document_map.ContentBlock:
    return document_map.ContentBlock(
        filename="ex99.htm", doc_type="EX-99.1", seq=1, role=document_map.ROLE_EXHIBIT,
        kind=document_map.KIND_TEXT, ordinal=1, lines=lines,
    )


def _class_of(*lines: str) -> tuple[str, str | None, str | None]:
    _, six_k_class, term, where = classifier.classify_block(_block(*lines))
    return six_k_class.key, term, where


def test_a_results_date_notice_is_a_notice_not_a_results_release():
    assert _class_of("Nova to Report Third Quarter 2026 Financial Results on November 5")[0] == "notice"


def test_a_dividend_announced_at_an_investor_day_is_the_dividend():
    key, term, _ = _class_of("GlobalFoundries Outlines Long-Term Growth Roadmap and Announces First-Ever "
                             "Dividend at 2026 Investor Day")
    assert (key, term) == ("dividend", "announces … dividend")


def test_a_notice_is_matched_on_its_title_only():
    # "conference call" in an opening is incidental: every results
    # release has one.
    title, six_k_class, _, where = classifier.classify_block(_block(
        "Arm Holdings plc shareholder update",
        "Arm will be hosting a conference call via an audio webcast to discuss earnings at 14:00 Pacific Time "
        "on the day of this release, and a replay will be available afterwards.",
    ))
    assert title == "Arm Holdings plc shareholder update"
    assert six_k_class.key == "unknown" and where is None


def test_ceo_and_partner_count_only_in_a_title():
    assert _class_of("Arm CEO Rene Haas Affirms Long-Term Commitment")[0] == "management_change"
    assert _class_of(
        "Company update for investors",
        "Our CEO said that the company and its partners were pleased with the progress made over the "
        "course of the year in every region where it operates.",
    )[0] == "unknown"


def test_board_resolutions_are_classed_by_the_appropriation_among_them():
    key, term, where = _class_of(
        "TSMC Board of Directors Meeting Resolutions",
        "1.Approved the 2026 third quarter Business Report and Financial Statements.",
        "2.Approved the distribution of a NT$9.0 per share cash dividend.",
        "3.The Board approved capital appropriations of approximately US$40,926.70 million.",
    )
    assert (key, term, where) == ("capex_plan", "capital appropriation", "opening")


def test_the_month_end_report_is_an_insider_report_even_though_it_lists_appropriations():
    key, _, _ = _class_of(
        'Taiwan Semiconductor Manufacturing Company Limited ("TSMC"; NYSE: TSM)',
        "This is to report 1) the changes in the shareholdings of our directors, 2) the pledge and",
        "clear of pledge of our common shares, 3) the capital appropriations.",
    )
    assert key == "insider_report"


def test_a_financing_that_supports_capacity_expansion_is_financing():
    assert _class_of("ChipMOS SECURES NT$24.0 BILLION SYNDICATED CREDIT FACILITY TO SUPPORT "
                     "LONG-TERM GROWTH; FINANCING SUPPORTS CAPACITY EXPANSION")[0] == "financing"


def test_no_lexicon_term_is_unknown_not_a_guess():
    key, term, where = _class_of("Nova Announces Adoption of Metrion® by Two Leading Global Manufacturers")
    assert (key, term, where) == ("unknown", None, None)


def test_every_class_has_the_section_3_1_category():
    assert {c.key: c.category for c, _ in classifier.LEXICON} == {
        "monthly_revenue": "monthly_revenue",
        "insider_report": None,
        "shareholder_meeting": None,
        "dividend": "cash_dividend",
        "notice": "results_date_notice",
        "guidance": "results_forecast",
        "annual_report": "annual_report_furnished",
        "capex_plan": "capex_or_facility_investment",
        "results_release": "earnings_or_results",
        "interim_report": "interim_report",
        "share_buyback": "share_buyback_status",
        "financing": "financing_or_debt",
        "routine_purchase": "capex_or_facility_investment",
        "acquisition_disposal": "acquisition_or_disposition",
        "agreement": "material_agreement",
        "management_change": "governance_or_management_change",
        "incident_statement": "risk_disclosure",
    }


# ---------------------------------------------------------------------------
# The filename gate stays as it is


_GATE_ADMITTED = {
    "0001046179-26-000680", "0001046179-26-000796", "0001046179-26-000870",
    "0000937966-25-000014", "0001628280-25-034992", "0001628280-25-045043", "0001628280-26-003701",
    "0001628280-26-025147", "0001628280-26-048235", "0001628280-26-065813", "0001628280-26-011377",
    "0001193125-26-435003",
    "0001193125-26-511229", "0001193125-26-507315", "0001193125-26-492565",
}


def test_the_filename_gate_admits_the_same_15_of_the_133():
    admitted = {
        accession for accession, entry in MANIFEST.items()
        if edgar_rules.evaluate_six_k(entry["primary_document"]).confidence is not None
    }
    assert admitted == _GATE_ADMITTED


def test_the_classifier_does_not_read_the_network_or_the_gate():
    source = Path(classifier.__file__).read_text(encoding="utf-8")
    for name in ("client", "requests", "urllib", "edgar_rules", "socket"):
        assert f"import {name}" not in source and f"{name} import" not in source, name

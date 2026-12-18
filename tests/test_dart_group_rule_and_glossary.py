"""DART: the in-group equity rule reads a location-prefixed 회사와 관계 and
the filer's own Korean name; Korean counterparties render through the
reviewed glossary (2026-12-18)."""
from __future__ import annotations

import dataclasses

from src.data_access.daily_news import korean_counterparty_glossary as glossary
from src.data_access.daily_news.dart_event_fields import (
    counterparty_names_filer,
    parse_equity_acquisition,
    relationship_label,
)
from src.data_access.daily_news.dart_structured_fields import (
    EQUITY_ACQUISITION,
    counterparty_for_display,
)
from src.data_access.daily_news.filing_signal_tiers import tier_for_structured_facts
from src.models.daily_news_models import NewsMaterialityTier
from scripts.repair_dart_group_and_counterparties import in_group_only_under_new_rule

# Dongjin Semichem, rcept 20261218900668 (abridged field table).
DONGJIN = (
    "동진쎄미켐/타법인주식및출자증권취득결정/(2026.12.18)타법인주식및출자증권취득결정 타법인 주식 및 출자증권 취득결정 "
    "1. 발행회사 회사명(국적) 혜주동진쎄미켐전자재료유한공사 대표이사 김용일 자본금(원) 12,149,100,000 "
    "회사와 관계 해외종속회사 발행주식총수(주) - 주요사업 디스플레이 전자재료 "
    "2. 취득내역 취득주식수(주) - 취득금액(원) 76,572,533,625 자기자본(원) 1,101,580,532,373 "
    "자기자본대비(%) 6.95 대기업 여부 해당 3. 취득후 소유주식수 및 지분비율 소유주식수(주) - 지분비율(%) 100 "
    "4. 취득방법 현금취득(지분인수)"
)
REPORT_NM = "타법인주식및출자증권취득결정"


def test_relationship_label_drops_a_location_prefix():
    assert relationship_label("해외종속회사") == "subsidiary"
    assert relationship_label("국내계열회사") == "affiliate"
    assert relationship_label("종속회사") == "subsidiary"
    assert relationship_label("해외") is None
    assert relationship_label("-") is None
    assert relationship_label("최대주주") is None


def test_dongjin_parses_as_a_subsidiary_acquisition_and_tiers_early():
    facts = parse_equity_acquisition(DONGJIN)
    assert facts.template == EQUITY_ACQUISITION
    assert facts.relationship == "subsidiary"
    assert tier_for_structured_facts(facts, None, filer_korean_name="동진쎄미켐") == NewsMaterialityTier.WATCHLIST


def test_counterparty_names_filer():
    assert counterparty_names_filer("혜주동진쎄미켐전자재료유한공사", "동진쎄미켐")
    assert counterparty_names_filer("동진쎄미켐 주식회사", "(주)동진쎄미켐")
    assert not counterparty_names_filer("트리니티에셋매니지먼트 주식회사", "효성중공업")
    # Too short to look for: two characters occur inside unrelated names.
    assert not counterparty_names_filer("대상테크", "대상")
    assert not counterparty_names_filer(None, "동진쎄미켐")
    assert not counterparty_names_filer("혜주동진쎄미켐", None)


def _facts(counterparty, relationship=None):
    return dataclasses.replace(parse_equity_acquisition(DONGJIN), counterparty=counterparty, relationship=relationship)


def test_a_name_only_match_is_early_without_a_relationship():
    facts = _facts("혜주동진쎄미켐전자재료유한공사")
    assert tier_for_structured_facts(facts, None, filer_korean_name="동진쎄미켐") == NewsMaterialityTier.WATCHLIST
    assert tier_for_structured_facts(facts, None) is None
    assert tier_for_structured_facts(_facts("다른회사"), None, filer_korean_name="동진쎄미켐") is None


def test_repair_selects_only_the_new_rule():
    assert in_group_only_under_new_rule(REPORT_NM, DONGJIN, "동진쎄미켐") is True
    old_rule = DONGJIN.replace("해외종속회사", "종속회사")
    assert in_group_only_under_new_rule(REPORT_NM, old_rule, "동진쎄미켐") is False
    unrelated = DONGJIN.replace("해외종속회사", "-").replace("혜주동진쎄미켐전자재료유한공사", "타사유한공사")
    assert in_group_only_under_new_rule(REPORT_NM, unrelated, "동진쎄미켐") is False
    assert in_group_only_under_new_rule("단일판매ㆍ공급계약체결", "계약상대 조달청", "한화시스템") is False


# --- glossary --------------------------------------------------------------

def test_every_name_has_an_official_source_and_no_description_claims_one():
    for key, entry in glossary.GLOSSARY.items():
        assert key == glossary.glossary_key(key)
        if entry.kind == glossary.NAME:
            assert entry.source and entry.source.startswith("https://")
        else:
            assert entry.kind == glossary.DESCRIPTION and entry.source is None
            assert entry.english.startswith(("a ", "an "))


def test_glossary_renders_official_english_with_the_korean_as_filed():
    assert counterparty_for_display("한국항공우주연구원").text == (
        "Korea Aerospace Research Institute (as filed: 한국항공우주연구원)"
    )
    assert counterparty_for_display("한국남부발전(주)").text == "Korea Southern Power Co., Ltd. (as filed: 한국남부발전(주))"
    assert counterparty_for_display("국내 소재 반도체 기업").as_filed is False


def test_procurement_form_renders_both_parties():
    name = counterparty_for_display("조달청(수요기관: 한국항공우주연구원)")
    assert name.text == (
        "Public Procurement Service (as filed: 조달청) for "
        "Korea Aerospace Research Institute (as filed: 한국항공우주연구원)"
    )
    assert name.as_filed is False


def test_procurement_for_an_unknown_agency_keeps_its_korean():
    assert glossary.english_rendering("조달청(수요기관: 어느기관)") == (
        "Public Procurement Service (as filed: 조달청) for 어느기관 (as filed)"
    )


def test_a_name_not_in_the_glossary_stays_korean_as_filed():
    name = counterparty_for_display("트리니티에셋매니지먼트 주식회사")
    assert name.text == "트리니티에셋매니지먼트 주식회사" and name.as_filed is True
    assert glossary.english_rendering("어느기관(수요기관: 한국항공우주연구원)") is None


def test_the_registry_still_wins_over_the_glossary():
    assert counterparty_for_display("삼성전자 주식회사").text == "Samsung Electronics"

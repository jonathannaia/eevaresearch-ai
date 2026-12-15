"""Korea DART expansion batch (2026-12-15): the 44 OpenDART / DART
issuers added to src/config/tracked_companies.py, the short-alias guard
in src/data_access/daily_news/company_aliases.py, and the OpenDART
request budget for scanning every active DART issuer hourly.

DART_BATCH below is DART's own corpCode.xml data for each code, as
fetched 2026-12-15 through DartClient.fetch_all_corp_codes(): KRX code,
corp_code, corp_name (Korean), corp_eng_name, and the theme assigned.
It is the evidence the registry entries were built from, pinned so a
later edit cannot drift from it silently. No network call here."""
from __future__ import annotations

import re

import pytest

from src.config.tracked_companies import TRACKED_COMPANIES, get_tracked_companies_for_source
from src.data_access.daily_news import company_aliases
from src.data_access.daily_news.company_aliases import _FULLER_FORM_ONLY, build_company_alias_entries
from src.data_access.daily_news.editorial_matching import company_mention_spans, match_companies
from src.data_access.dart import radar_pipeline, retry_policy, scan_service

DART = "OpenDART / DART"

# (krx_code, corp_code, DART corp_name, DART corp_eng_name, theme)
DART_BATCH: tuple[tuple[str, str, str, str, str], ...] = (
    ('084370', '00531014', "유진테크", "EugeneTechnologyCo.,Ltd.", 'memory'),
    ('036930', '00252135', "주성엔지니어링", "JUSUNG ENGINEERING Co.,Ltd.", 'memory'),
    ('319660', '01365825', "피에스케이", "PSK INC.", 'memory'),
    ('089030', '00535676', "테크윙", "Techwing, Inc.", 'memory'),
    ('079370', '00442570', "제우스", "ZEUSCO.,LTD.", 'memory'),
    ('095610', '00524421', "테스", "TESCO.,LTD.", 'memory'),
    ('140860', '00244747', "파크시스템스", "Park Systems Corp.", 'memory'),
    ('348210', '01080252', "넥스틴", "NEXTIN Inc.", 'memory'),
    ('322310', '01016479', "오로스테크놀로지", "AUROS TECHNOLOGY, INC.", 'memory'),
    ('403870', '01288827', "HPSP", "HPSP Co., Ltd.", 'memory'),
    ('265520', '01203808', "AP시스템", "Advanced Process Systems Corporation", 'memory'),
    ('092870', '00611736', "엑시콘", "Exicon Co., Ltd.", 'memory'),
    ('086390', '00540447', "유니테스트", "UniTestInc.", 'memory'),
    ('083450', '00540863', "GST", "GlobalStandardTechnologyCo.,Ltd.", 'memory'),
    ('074600', '00468374', "원익QnC", "WONIK QnC CORPORATION", 'memory'),
    ('095340', '00572905', "ISC", "ISC Co., LTD.", 'memory'),
    ('058470', '00369657', "리노공업", "LEENO Industrial Inc", 'memory'),
    ('131290', '00372226', "티에스이", "TSE CO.,Ltd", 'memory'),
    ('061970', '00412348', "LB세미콘", "LB SEMICON, INC.", 'memory'),
    ('033640', '00227333', "네패스", "NEPES Corporation", 'memory'),
    ('131970', '00563545', "두산테스나", "DOOSAN TESNA Inc.", 'memory'),
    ('009150', '00126371', "삼성전기", "SAMSUNG ELECTRO-MECHANICS CO.,LTD", 'ai-buildout'),
    ('353200', '01478712', "대덕전자", "DAEDUCK ELECTRONICS CO.,LTD", 'ai-buildout'),
    ('007660', '00107613', "이수페타시스", "ISUPETASYS CO.,LTD", 'ai-buildout'),
    ('222800', '01095722', "심텍", "SIMMTECH Co., Ltd.", 'memory'),
    ('007810', '00152686', "코리아써키트", "KOREA CIRCUIT CO.,LTD", 'ai-buildout'),
    ('357780', '01489648', "솔브레인", "Soulbrain Co., Ltd.", 'memory'),
    ('005290', '00118804', "동진쎄미켐", "DONGJIN SEMICHEM CO., LTD.", 'memory'),
    ('014680', '00140955', "한솔케미칼", "Hansol Chemical Co., Ltd", 'memory'),
    ('102710', '00530185', "이엔에프테크놀로지", "ENF Technology Co., Ltd", 'memory'),
    ('104830', '00623661', "원익머트리얼즈", "WONIK Materials Co.,Ltd.", 'memory'),
    ('166090', '00660750', "하나머티리얼즈", "Hana Materials Inc.", 'memory'),
    ('077360', '00471068', "덕산하이메탈", "DUKSANHIMETALCO.,LTD.", 'memory'),
    ('011790', '00139889', "SKC", "SKC LTD", 'ai-buildout'),
    ('010120', '00105855', "엘에스일렉트릭", "LS ELECTRIC CO., LTD", 'ai-buildout'),
    ('298040', '01316245', "효성중공업", "Hyosung Heavy Industries Corporation", 'ai-buildout'),
    ('006260', '00105952', "LS", "LS Corp.", 'ai-buildout'),
    ('034020', '00159616', "두산에너빌리티", "DOOSAN ENERBILITY CO., LTD.", 'ai-buildout'),
    ('103590', '00683469', "일진전기", "ILJIN ELECTRIC CO.,LTD", 'ai-buildout'),
    ('001440', '00113207', "대한전선", "Taihan Cable & Solution Co., Ltd.", 'ai-buildout'),
    ('138080', '00571483', "오이솔루션", "OE Solutions Co., Ltd.", 'photonics'),
    ('277810', '01261644', "레인보우로보틱스", "Rainbow Robotics", 'humanoids'),
    ('272210', '00339391', "한화시스템", "HANWHA SYSTEMS Co., Ltd.", 'space'),
    ('099320', '00449254', "쎄트렉아이", "SatrecInitiativeCo.,Ltd.", 'space'),
)

# Where DART's English name ran words together or wrote CO.,LTD with no
# space, the registry restores spacing only. Every other name is DART's
# verbatim.
SPACING_RESTORED: dict[str, str] = {
    "084370": "Eugene Technology Co., Ltd.",
    "036930": "JUSUNG ENGINEERING Co., Ltd.",
    "079370": "ZEUS Co., Ltd.",
    "095610": "TES Co., Ltd.",
    "086390": "UniTest Inc.",
    "083450": "Global Standard Technology Co., Ltd.",
    "131290": "TSE Co., Ltd.",
    "009150": "SAMSUNG ELECTRO-MECHANICS Co., Ltd.",
    "353200": "DAEDUCK ELECTRONICS Co., Ltd.",
    "007660": "ISU PETASYS Co., Ltd.",
    "007810": "KOREA CIRCUIT Co., Ltd.",
    "104830": "WONIK Materials Co., Ltd.",
    "077360": "DUKSAN HI-METAL Co., Ltd.",
    "103590": "ILJIN ELECTRIC Co., Ltd.",
    "099320": "Satrec Initiative Co., Ltd.",
}

_BATCH_CODES = {row[0] for row in DART_BATCH}


def _registry_entry(code: str):
    matches = [c for c in TRACKED_COMPANIES if c.source == DART and c.krx_code == code]
    assert len(matches) == 1, f"{code}: expected exactly one DART registry entry, found {len(matches)}"
    return matches[0]


def _letters(text: str) -> str:
    return re.sub(r"[^0-9a-z]", "", text.lower())


# --- registry ------------------------------------------------------------------


def test_the_batch_is_44_distinct_active_dart_codes():
    # The total active DART count (86 after batch 2) is pinned in
    # tests/test_tracked_companies_dart_batch2.py.
    assert len(DART_BATCH) == 44 and len(_BATCH_CODES) == 44
    assert all(_registry_entry(code).active for code in _BATCH_CODES)


@pytest.mark.parametrize("code, corp_code, corp_name, corp_eng_name, theme", DART_BATCH)
def test_each_issuer_is_registered_as_dart_saw_it(code, corp_code, corp_name, corp_eng_name, theme):
    entry = _registry_entry(code)
    assert entry.source == DART and entry.exchange == "KRX" and entry.active
    assert entry.themes == (theme,)
    # Korean name is DART's corp_name exactly — never typed or romanized.
    assert entry.native_name == corp_name
    # corp_code stays unresolved here, per the DART convention; the
    # identifier resolver fills it. The checked value is in the notes.
    assert entry.corp_code is None
    assert corp_code in entry.notes


@pytest.mark.parametrize("code, corp_code, corp_name, corp_eng_name, theme", DART_BATCH)
def test_english_name_is_darts_with_at_most_spacing_restored(code, corp_code, corp_name, corp_eng_name, theme):
    entry = _registry_entry(code)
    assert entry.name == SPACING_RESTORED.get(code, corp_eng_name)
    # Same letters and digits in the same order: only spaces and
    # punctuation may differ from DART's own string.
    assert _letters(entry.name) == _letters(corp_eng_name)


def test_no_two_tracked_companies_share_a_name_or_a_source_code():
    names = [c.name for c in TRACKED_COMPANIES]
    keys = [(c.source, c.krx_code) for c in TRACKED_COMPANIES]
    assert len(names) == len(set(names))
    assert len(keys) == len(set(keys))


def test_simmtech_is_the_listed_operating_company_not_the_holding_company():
    entry = _registry_entry("222800")
    assert entry.native_name == "심텍"
    assert not any(c.krx_code == "036710" for c in TRACKED_COMPANIES)


# --- OpenDART request budget -------------------------------------------------------

# OpenDART's published request limit (error 020, "요청 제한을 초과하였습니다.
# 일반적으로는 20,000건 이상의 요청에 대하여 이 에러 메시지가 발생되나 ...",
# opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019001), treated
# as a daily limit per key.
OPENDART_REQUEST_LIMIT = 20_000
HOURLY_TICKS_PER_DAY = 24


def _documents_per_tick() -> int:
    return radar_pipeline.DEFAULT_MAX_CANDIDATES_PER_SCAN + retry_policy.AUTOMATIC_RETRY_MAX_PER_TICK


def test_hourly_scanning_of_every_dart_issuer_stays_well_inside_the_opendart_limit():
    """One disclosure-list page per issuer is the normal tick; five pages
    is the scan's own hard cap. Both must leave real headroom, so the
    next batch of additions has to face this number rather than find
    out from a 020 error in production."""
    issuers = len(get_tracked_companies_for_source(DART))
    typical = (issuers + _documents_per_tick()) * HOURLY_TICKS_PER_DAY
    capped = (issuers * scan_service.MAX_PAGES_PER_COMPANY + _documents_per_tick()) * HOURLY_TICKS_PER_DAY
    # Korea batch 2 (2026-12-16, design/DECISIONS.md) raised the ceilings
    # from 10% / 50% only as far as 86 issuers need: typical 2,592
    # (13.0%), capped 10,848 (54.2%). The next DART issuer fails this
    # test on purpose, so the budget is looked at again first.
    assert typical <= OPENDART_REQUEST_LIMIT * 0.13, typical
    assert capped <= OPENDART_REQUEST_LIMIT * 0.55, capped


# --- short-alias guard -------------------------------------------------------------


def _entry(name: str):
    return next(e for e in build_company_alias_entries() if e.company_name == name)


def _name(code: str) -> str:
    return _registry_entry(code).name


@pytest.mark.parametrize("text, code", [
    ("ISC 2026 conference opens in Hamburg with new exascale results", "095340"),
    ("India raises the GST rate on imported semiconductors", "083450"),
    ("TSE-listed equipment makers rallied on Friday", "131290"),
    ("Long-haul links use PSK modulation", "319660"),
    ("LS-band filters for the new radar", "006260"),
    ("Zeus banking trojan resurfaces", "079370"),
    ("SKC beat LAFC 2-1 at home", "011790"),
    ("Army HPSP scholarship applications open", "403870"),
    ("TES 2026 recap: what we learned", "095610"),
    ("Budget cuts hit state park systems", "140860"),
    ("Korea circuit hosts the season finale", "007810"),
    ("Tier-1 suppliers expand OE solutions for EV makers", "138080"),
])
def test_a_bare_short_form_does_not_match_the_guarded_company(text, code):
    assert _name(code) not in match_companies(text)


@pytest.mark.parametrize("text, code", [
    ("PSK Inc wins a dry-strip order", "319660"),
    ("PSK Inc. wins a dry-strip order", "319660"),
    ("피에스케이, 신규 장비 수주", "319660"),
    ("ISC Co said test-socket sales rose", "095340"),
    ("LS Corp to invest in a cable plant", "006260"),
    ("Global Standard Technology reports record scrubber orders", "083450"),
    ("TES Co expands its PECVD line", "095610"),
    ("TSE Co., Ltd. ships probe cards", "131290"),
    ("티에스이, 프로브카드 공급", "131290"),
    ("Park Systems Corp unveils a new AFM", "140860"),
    ("파크시스템스 신제품 공개", "140860"),
])
def test_a_fuller_form_or_dart_korean_name_still_matches(text, code):
    assert _name(code) in match_companies(text)


def test_a_korean_name_match_reports_where_it_was_mentioned():
    text = "피에스케이, 신규 장비 수주"
    assert company_mention_spans(text, _name("319660")) == ((0, 5),)


def test_every_guarded_company_is_from_a_korea_batch_and_never_gets_its_bare_form():
    from tests.test_tracked_companies_dart_batch2 import BATCH_2_CODES

    batch_names = {_name(code) for code in _BATCH_CODES}
    batch_2_names = {_name(code) for code in BATCH_2_CODES}
    assert set(_FULLER_FORM_ONLY) <= batch_names | batch_2_names
    # Batch 2's guards are pinned alias by alias in its own test file.
    for name in set(_FULLER_FORM_ONLY) & batch_names:
        bare = company_aliases._strip_legal_suffix(name)
        assert bare not in _entry(name).aliases, name


def test_korean_name_aliases_are_darts_own_and_only_where_allowed():
    by_name = {c.name: c for c in TRACKED_COMPANIES}
    for entry in build_company_alias_entries():
        guard = _FULLER_FORM_ONLY.get(entry.company_name)
        if guard and guard[1]:
            assert entry.native_aliases == (by_name[entry.company_name].native_name,)
        else:
            assert entry.native_aliases == ()


def test_aliases_for_every_other_company_are_unchanged():
    """The guard is narrow by design: every company it does not name keeps
    exactly the mechanical aliases it had before."""
    for entry in build_company_alias_entries():
        if entry.company_name in _FULLER_FORM_ONLY:
            continue
        stripped = company_aliases._strip_legal_suffix(entry.company_name)
        expected = (entry.company_name,) if stripped in (None, entry.company_name) else (entry.company_name, stripped)
        assert entry.aliases == expected, entry.company_name

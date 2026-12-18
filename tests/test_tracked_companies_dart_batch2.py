"""Korea DART expansion batch 2 (2026-12-16): 30 more OpenDART / DART
issuers in src/config/tracked_companies.py, and the alias guards for the
collisions found in DART's own listed-company list.

DART_BATCH_2 below is DART's corpCode.xml data for each code, as the
user fetched it in the Render Shell on 2026-12-16 (4,028 listed of
120,309 records): KRX code, corp_code, corp_name (Korean),
corp_eng_name exactly as DART has it, and the theme assigned. All 30
KRX codes matched the intended companies. Pinned so a later edit cannot
drift from it silently. No network call here.

The OpenDART request budget for 86 issuers is tested in
tests/test_tracked_companies_dart_expansion.py, beside batch 1's."""
from __future__ import annotations

import re

import pytest

from src.config.tracked_companies import TRACKED_COMPANIES, get_tracked_companies_for_source
from src.data_access.daily_news import company_aliases
from src.data_access.daily_news.company_aliases import _FULLER_FORM_ONLY, build_company_alias_entries
from src.data_access.daily_news.editorial_matching import company_mention_spans, match_companies

DART = "OpenDART / DART"

# (krx_code, corp_code, DART corp_name, DART corp_eng_name, theme)
DART_BATCH_2: tuple[tuple[str, str, str, str, str], ...] = (
    ("031980", "00208444", "피에스케이홀딩스", "PSK HOLDINGS INC.", "memory"),
    ("025560", "00197759", "미래산업", "MIRAE CORPORATION", "memory"),
    ("053610", "00325112", "프로텍", "PROTEC Co., Ltd.", "memory"),
    ("281820", "01261893", "케이씨텍", "KCTECH CO., LTD", "memory"),
    ("039030", "00246417", "이오테크닉스", "EO Technics CO.,LTD", "memory"),
    ("036810", "00223434", "에프에스티", "FINE SEMITECH Corp.", "memory"),
    ("101490", "00411048", "에스앤에스텍", "S&S TECH CORPORATION", "memory"),
    ("036200", "00260569", "유니셈", "UNION SEMICONDUCTOR EQUIPMENT  CO.,LTD;", "memory"),
    ("064760", "00245472", "티씨케이", "TOKAI CARBON KOREA CO., LTD", "memory"),
    ("183300", "00997812", "코미코", "KoMiCo Ltd.", "memory"),
    ("064290", "00479787", "인텍플러스", "INTEKPLUS CO., LTD", "memory"),
    ("098460", "00579999", "고영", "KohYoungTechnologyInc.", "memory"),
    ("440110", "01292291", "파두", "FADU INC.", "memory"),
    ("281740", "01255652", "레이크머티리얼즈", "Lake Materials Co., Ltd.", "memory"),
    ("092070", "00569691", "디엔에프", "DNFCo.,Ltd.", "memory"),
    ("161580", "00938721", "필옵틱스", "PHILOPTICS CO., LTD.", "ai-buildout"),
    ("394280", "01571107", "오픈엣지테크놀로지", "Openedges Technology, Inc.", "ai-buildout"),
    ("399720", "01364747", "가온칩스", "GAONCHIPS CO., LTD.", "ai-buildout"),
    ("200710", "00657002", "에이디테크놀로지", "ADTechnology Co., Ltd.", "ai-buildout"),
    ("336370", "01412822", "솔루스첨단소재", "Solus Advanced Materials Co. Ltd.", "ai-buildout"),
    ("000500", "00104768", "가온전선", "GAON CABLE CO.,LTD", "ai-buildout"),
    ("062040", "00366438", "산일전기", "SANIL ELECTRIC CO., LTD", "ai-buildout"),
    ("069540", "00367482", "빛과전자", "LIGHTRON FIBER-OPTIC DEVICES INC.", "photonics"),
    ("108490", "00946030", "로보티즈", "ROBOTIS", "humanoids"),
    ("058610", "00220686", "에스피지", "SPG CO., LTD", "humanoids"),
    ("160190", "00650771", "하이젠알앤엠", "HIGEN RNM CO., LTD", "humanoids"),
    ("211270", "00874803", "AP위성", "Asia Pacific Satellite lnc.", "space"),
    ("462350", "01700587", "이노스페이스", "INNOSPACE Co., Ltd.", "space"),
    ("451760", "01685251", "컨텍", "CONTEC Co.,Ltd", "space"),
    ("274090", "01158553", "켄코아에어로스페이스", "Kencoa Aerospace Corporation", "space"),
)

BATCH_2_CODES = frozenset(row[0] for row in DART_BATCH_2)

# Where DART ran words together or wrote CO.,LTD with no space, the
# registry restores spacing only, as batch 1 did. Every other name is
# DART's verbatim.
SPACING_RESTORED: dict[str, str] = {
    "039030": "EO Technics Co., Ltd.",
    "098460": "Koh Young Technology Inc.",
    "092070": "DNF Co., Ltd.",
    "000500": "GAON CABLE Co., Ltd.",
    "451760": "CONTEC Co., Ltd.",
    # DART's doubled space and trailing semicolon are dropped.
    "036200": "UNION SEMICONDUCTOR EQUIPMENT Co., Ltd.",
}

# The one letter changed from DART's string, at the user's instruction:
# DART writes Asia Pacific Satellite's suffix with a lowercase L.
TYPO_CORRECTED: dict[str, tuple[str, str]] = {
    "211270": ("Asia Pacific Satellite Inc.", "lnc."),
}


def _registry_entry(code: str):
    matches = [c for c in TRACKED_COMPANIES if c.source == DART and c.krx_code == code]
    assert len(matches) == 1, f"{code}: expected exactly one DART registry entry, found {len(matches)}"
    return matches[0]


def _name(code: str) -> str:
    return _registry_entry(code).name


def _entry(code: str):
    name = _name(code)
    return next(e for e in build_company_alias_entries() if e.company_name == name)


def _letters(text: str) -> str:
    return re.sub(r"[^0-9a-z]", "", text.lower())


# --- registry ------------------------------------------------------------------


def test_the_batch_is_30_distinct_codes_and_dart_now_has_86_active_issuers():
    assert len(DART_BATCH_2) == 30 and len(BATCH_2_CODES) == 30
    assert len(get_tracked_companies_for_source(DART)) == 86


@pytest.mark.parametrize("code, corp_code, corp_name, corp_eng_name, theme", DART_BATCH_2)
def test_each_issuer_is_registered_as_dart_saw_it(code, corp_code, corp_name, corp_eng_name, theme):
    entry = _registry_entry(code)
    assert entry.source == DART and entry.exchange == "KRX" and entry.active
    assert entry.themes == (theme,)
    # Korean name is DART's corp_name exactly — never typed or romanized.
    # Lightron's is 빛과전자, not 라이트론.
    assert entry.native_name == corp_name
    # corp_code stays unresolved, per the DART convention; the identifier
    # resolver fills it. The checked value is in the notes.
    assert entry.corp_code is None
    assert corp_code in entry.notes
    assert "batch 2 (2026-12-16)" in entry.notes


@pytest.mark.parametrize("code, corp_code, corp_name, corp_eng_name, theme", DART_BATCH_2)
def test_english_name_is_darts_with_at_most_spacing_restored(code, corp_code, corp_name, corp_eng_name, theme):
    entry = _registry_entry(code)
    if code in TYPO_CORRECTED:
        fixed, typo = TYPO_CORRECTED[code]
        assert entry.name == fixed
        assert corp_eng_name.endswith(typo)
        assert _letters(entry.name)[:-3] == _letters(corp_eng_name)[:-3]
        return
    assert entry.name == SPACING_RESTORED.get(code, corp_eng_name)
    assert _letters(entry.name) == _letters(corp_eng_name)


def test_no_batch_2_code_or_name_was_already_tracked():
    names = [c.name for c in TRACKED_COMPANIES]
    keys = [(c.source, c.krx_code) for c in TRACKED_COMPANIES]
    assert len(names) == len(set(names))
    assert len(keys) == len(set(keys))


def test_psk_holdings_and_psk_inc_are_both_tracked_as_separate_issuers():
    holdings, inc = _registry_entry("031980"), _registry_entry("319660")
    assert (holdings.name, holdings.native_name) == ("PSK HOLDINGS INC.", "피에스케이홀딩스")
    assert (inc.name, inc.native_name) == ("PSK INC.", "피에스케이")


# --- the alias each company gets -----------------------------------------------

# Every batch-2 company's complete alias set: (aliases, brand_aliases,
# native_aliases). Pinned whole, so a guard cannot be loosened (or a
# Korean name switched on) without this table changing in review.
EXPECTED_ALIASES: dict[str, tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]] = {
    "031980": (("PSK HOLDINGS INC.", "PSK Holdings"), (), ("피에스케이홀딩스",)),
    "025560": (("MIRAE CORPORATION", "Mirae Corp"), (), ()),
    "053610": (("PROTEC Co., Ltd.", "PROTEC Co"), (), ("프로텍",)),
    "281820": (("KCTECH CO., LTD", "KCTECH"), (), ()),
    "039030": (("EO Technics Co., Ltd.", "EO Technics"), (), ()),
    "036810": (("FINE SEMITECH Corp.", "FINE SEMITECH"), (), ()),
    "101490": (("S&S TECH CORPORATION", "S&S TECH"), (), ("에스앤에스텍",)),
    "036200": (("UNION SEMICONDUCTOR EQUIPMENT Co., Ltd.", "UNION SEMICONDUCTOR EQUIPMENT"), (), ()),
    "064760": (("TOKAI CARBON KOREA CO., LTD", "TOKAI CARBON KOREA"), (), ()),
    "183300": (("KoMiCo Ltd.", "KoMiCo"), (), ()),
    "064290": (("INTEKPLUS CO., LTD", "INTEKPLUS"), (), ()),
    "098460": (("Koh Young Technology Inc.", "Koh Young Technology"), ("Koh Young", "고영테크놀러지"), ()),
    "440110": (("FADU INC.", "FADU"), (), ()),
    "281740": (("Lake Materials Co., Ltd.", "Lake Materials"), (), ()),
    "092070": (("DNF Co., Ltd.", "DNF Co"), (), ("디엔에프",)),
    "161580": (("PHILOPTICS CO., LTD.", "PHILOPTICS"), (), ()),
    "394280": (("Openedges Technology, Inc.", "Openedges Technology"), (), ()),
    "399720": (("GAONCHIPS CO., LTD.", "GAONCHIPS"), (), ()),
    "200710": (("ADTechnology Co., Ltd.", "ADTechnology"), (), ()),
    "336370": (("Solus Advanced Materials Co. Ltd.", "Solus Advanced Materials"), (), ("솔루스첨단소재",)),
    "000500": (("GAON CABLE Co., Ltd.", "GAON CABLE"), (), ()),
    "062040": (("SANIL ELECTRIC CO., LTD", "SANIL ELECTRIC"), (), ("산일전기",)),
    "069540": (("LIGHTRON FIBER-OPTIC DEVICES INC.", "LIGHTRON FIBER-OPTIC DEVICES"), ("Lightron",), ()),
    "108490": (("ROBOTIS",), (), ()),
    "058610": (("SPG CO., LTD", "SPG Co"), (), ("에스피지",)),
    "160190": (("HIGEN RNM CO., LTD", "HIGEN RNM"), (), ()),
    "211270": (("Asia Pacific Satellite Inc.", "Asia Pacific Satellite Inc"), (), ("AP위성",)),
    "462350": (("INNOSPACE Co., Ltd.", "INNOSPACE"), (), ()),
    "451760": (("CONTEC Co., Ltd.", "CONTEC Co"), (), ("컨텍",)),
    "274090": (("Kencoa Aerospace Corporation", "Kencoa Aerospace"), (), ()),
}


def test_every_batch_2_company_has_an_expected_alias_row():
    assert set(EXPECTED_ALIASES) == BATCH_2_CODES


@pytest.mark.parametrize("code", sorted(EXPECTED_ALIASES))
def test_each_company_gets_exactly_the_reviewed_aliases(code):
    entry = _entry(code)
    assert (entry.aliases, entry.brand_aliases, entry.native_aliases) == EXPECTED_ALIASES[code]


def test_the_guarded_batch_2_companies_are_exactly_the_reviewed_ten():
    guarded = {name for name in _FULLER_FORM_ONLY if name in {_name(code) for code in BATCH_2_CODES}}
    assert guarded == {
        _name(code) for code in (
            "031980", "025560", "053610", "101490", "092070",
            "058610", "451760", "336370", "062040", "211270",
        )
    }


def test_korean_names_never_matched_are_the_short_generic_or_ambiguous_ones():
    # 미래산업 ("future industry"; 30+ Mirae entities), 고영 (two
    # characters, a surname), 빛과전자 ("light and electronics").
    for code in ("025560", "098460", "069540"):
        assert _registry_entry(code).native_name not in _entry(code).native_aliases
        assert _registry_entry(code).native_name not in _entry(code).brand_aliases


# --- collisions ------------------------------------------------------------------


@pytest.mark.parametrize("text, code", [
    # Mirae: the bare word, Mirae Asset, other Mirae companies, and the
    # Korean phrase "future industry".
    ("Mirae Asset Securities raises its KOSPI target", "025560"),
    ("Mirae Asset Daewoo Corp. reports Q3 profit", "025560"),
    ("Mirae Technology wins a smart-card order", "025560"),
    ("Mirae, the Korean word for future, names the fund", "025560"),
    ("미래에셋증권, 3분기 실적 발표", "025560"),
    ("정부, 미래산업 육성에 5조원 투입", "025560"),
    ("미래 산업을 이끌 반도체", "025560"),
    # Koh Young: the surname alone, a person, and DART's own two-character name.
    ("Koh Young-ho named chief of the central bank", "098460"),
    ("Koh Young - jin, analyst, said", "098460"),
    ("고영 대표, 신제품 발표", "098460"),
    ("Koh said the deal closed", "098460"),
    # Lightron: the generic Korean phrase and lowercase prose.
    ("빛과전자 기술의 융합", "069540"),
    ("a lightron-like glow", "069540"),
    # Contec: Japan's and the US namesakes, Shin Hwa Contech, Micro Contact Solution.
    ("Contec launches a fanless industrial PC", "451760"),
    ("Contec Holdings buys a cable repair shop", "451760"),
    ("Shin Hwa Contech posts a loss", "451760"),
    ("마이크로컨텍솔, 테스트 소켓 수주", "451760"),
    ("신화콘텍, 커넥터 공급", "451760"),
    # Sanil: the two real-estate funds; only 산일전기 names the company.
    ("산일 부동산 펀드 배당", "062040"),
    ("Sanil fund distributes", "062040"),
    # Gaon: never bare, in either company.
    ("Gaon chart tops the week", "399720"),
    ("Gaon chart tops the week", "000500"),
    ("가온 공원 개장", "399720"),
    ("가온 공원 개장", "000500"),
    # Solus: WebSolus, Iljin Hysolus, the bare word.
    ("WebSolus wins a hospital IT contract", "336370"),
    ("ILJIN HYSOLUS supplies hydrogen tanks", "336370"),
    ("Solus Health opens a clinic", "336370"),
    ("웹솔루스, 공공기관 수주", "336370"),
    ("일진하이솔루스, 수소탱크 공급", "336370"),
    # ProTec: Bio Protech, Protec Mems Technology, the bare word.
    ("BIO PROTECH recalls a probe", "053610"),
    ("Protec Mems Technology expands", "053610"),
    ("Protec lacrosse helmets recalled", "053610"),
    ("바이오프로테크, 신제품 출시", "053610"),
    # S&S Tech: S&SYS, MOASNS, the bare form.
    ("S&SYS wins a gas-cabinet order", "101490"),
    ("S&S rail tours relaunch", "101490"),
    ("모아에스앤에스, 공시", "101490"),
    ("에스앤에스 투자", "101490"),
    # FST, SPG, DNF, TCK: the bare acronyms.
    ("FST Biometrics raises funding", "036810"),
    ("SPG shares rose after mall traffic recovered", "058610"),
    ("Verstappen DNF in Monaco", "092070"),
    ("TCK shuts its yard for the holiday", "064760"),
    # AP Satellite: ordinary market prose.
    ("The Asia Pacific satellite broadband market grows", "211270"),
    ("AP satellite photo of the storm", "211270"),
    # PSK Holdings vs PSK Inc. (319660), both directions.
    ("PSK Inc wins a dry-strip order", "031980"),
    ("피에스케이, 신규 장비 수주", "031980"),
    ("PSK Holdings Inc. posts record reflow sales", "319660"),
    ("PSK Holdings wins a descum order", "319660"),
    ("피에스케이홀딩스, 리플로우 장비 수주", "319660"),
    ("피에스케이 홀딩스, 리플로우 장비 수주", "319660"),
    ("Long-haul links use PSK modulation", "031980"),
])
def test_a_colliding_name_does_not_match_the_company(text, code):
    assert _name(code) not in match_companies(text)


@pytest.mark.parametrize("text, code", [
    ("Mirae Corp ships a new test handler", "025560"),
    ("MIRAE CORPORATION wins a test-handler order", "025560"),
    ("Koh Young unveils a 3D inspection system", "098460"),
    ("Koh Young Technology raises its outlook", "098460"),
    ("고영테크놀러지, 3D 검사장비 공급", "098460"),
    ("Lightron ships 800G transceivers", "069540"),
    ("Lightron Fiber-Optic Devices reports results", "069540"),
    ("CONTEC Co signs a ground-station deal", "451760"),
    ("컨텍, 지상국 서비스 계약", "451760"),
    ("산일전기, 변압기 수주", "062040"),
    ("Sanil Electric wins a transformer order", "062040"),
    ("Gaonchips tapes out a 2nm design", "399720"),
    ("Gaon Cable wins a power-cable order", "000500"),
    ("Solus Advanced Materials expands its copper-foil plant", "336370"),
    ("솔루스첨단소재, 동박 공장 증설", "336370"),
    ("PROTEC Co wins a dispenser order", "053610"),
    ("프로텍, 디스펜서 수주", "053610"),
    ("S&S Tech ships EUV blank masks", "101490"),
    ("에스앤에스텍, 블랭크마스크 공급", "101490"),
    ("Fine Semitech reports results", "036810"),
    ("SPG Co supplies reducers", "058610"),
    ("에스피지, 감속기 공급", "058610"),
    ("DNF Co expands precursor output", "092070"),
    ("디엔에프, 전구체 증설", "092070"),
    ("Tokai Carbon Korea raises SiC ring output", "064760"),
    ("Asia Pacific Satellite Inc wins a terminal order", "211270"),
    ("AP위성, 위성통신 단말 수주", "211270"),
    ("PSK Holdings wins a descum order", "031980"),
    ("PSK Holdings Inc. posts record reflow sales", "031980"),
    ("피에스케이홀딩스, 리플로우 장비 수주", "031980"),
])
def test_the_fuller_form_still_matches(text, code):
    assert _name(code) in match_companies(text)


def test_psk_inc_keeps_its_own_matches():
    for text in ("PSK Inc wins a dry-strip order", "피에스케이, 신규 장비 수주", "피에스케이는 3분기 수주"):
        # The last is Korean with a particle attached: no word boundary,
        # so no match — the known recall gap, unchanged by batch 2.
        expected = text != "피에스케이는 3분기 수주"
        assert ("PSK INC." in match_companies(text)) is expected, text


def test_the_holdings_exclusion_does_not_move_psk_incs_span():
    text = "피에스케이, 피에스케이 홀딩스와 별개"
    assert company_mention_spans(text, "PSK INC.") == ((0, 5),)


def test_koh_young_span_is_the_brand_and_not_the_person():
    text = "Koh Young-ho praised Koh Young for its inspection tools"
    assert company_mention_spans(text, _name("098460")) == ((21, 30),)


def test_only_the_reviewed_aliases_carry_an_exclusion():
    # "Samsung" (2026-12-18) is pinned in tests/test_editorial_bare_name_aliases.py,
    # "Micron" (2026-12-18) in tests/test_high_tier_five_fixes.py.
    assert set(company_aliases._ALIAS_NOT_FOLLOWED_BY) == {"피에스케이", "Koh Young", "Samsung", "Micron"}
    assert company_aliases._ALIAS_NOT_FOLLOWED_BY["피에스케이"] == ("홀딩스",)
    assert company_aliases._ALIAS_NOT_FOLLOWED_BY["Koh Young"] == ("-",)
    assert company_aliases.alias_not_followed_by("PSK Inc") == ()

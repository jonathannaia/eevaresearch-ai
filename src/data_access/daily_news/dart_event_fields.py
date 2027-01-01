"""Four more DART disclosures read from the filing's own text.

dart_structured_fields reads the label:value field tables (contracts,
facility investments, dividends, treasury actions, derivatives losses)
and the provisional-results table. Korea batch 2's --all-tracked
backtest (2026-12-16) showed four more document types reaching a card
as the bare document type, every one of them with its figures sitting
in the first 600 characters:

  * 타법인주식및출자증권취득결정 — an equity acquisition
  * 장래사업ㆍ경영계획 — a business plan; Samsung's 2026 capex plan
  * 연결재무제표기준영업실적등에대한전망 — the issuer's own forecast
  * [기재정정]단일판매ㆍ공급계약체결 — an amended contract

Same discipline as dart_structured_fields: every number and name is
copied from the filing, the only English is a curated label for a fixed
statutory field, a Korean name is either the registry's English, the
filing's own Latin, or Korean marked "(as filed)", and anything this
module cannot read with certainty is None — never a partial guess.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from src.data_access.daily_news.dart_structured_fields import (
    AS_FILED_SUFFIX,
    BUSINESS_PLAN,
    CONTRACT_AMENDMENT,
    EQUITY_ACQUISITION,
    RESULTS_FORECAST,
    StructuredFilingFacts,
    counterparty_for_display,
    counterparty_is_prose,
    counterparty_is_withheld,
    WON_UNIT,
    FiledFigure,
    exact_won,
    is_amendment_body,
    rounded_won,
)

_NUMBER = r"-?[\d,]+(?:\.\d+)?"
_UNIT_MULTIPLIERS: dict[str, int] = {
    "조원": 1_000_000_000_000,   # 조원
    "억원": 100_000_000,         # 억원
    "백만원": 1_000_000,     # 백만원
    "천원": 1_000,               # 천원
    "원": 1,                         # 원
}
_UNIT_ALTERNATION = "|".join(sorted(_UNIT_MULTIPLIERS, key=len, reverse=True))
_SECTION_MARKER_RE = re.compile(r"\s\d{1,2}\.\s")


def _normalise(text: str | None) -> str:
    return " ".join((text or "").split())


def _decimal(token: str | None) -> Decimal | None:
    if token is None or not re.fullmatch(_NUMBER, token):
        return None
    try:
        return Decimal(token.replace(",", ""))
    except InvalidOperation:
        return None


def _won(token: str | None, multiplier: int = 1) -> int | None:
    """A filed figure in won, or None. Never rounded: a figure that is
    not a whole number of won after scaling by the filing's own unit is
    not read at all."""
    value = _decimal(token)
    if value is None:
        return None
    scaled = value * multiplier
    if scaled != scaled.to_integral_value():
        return None
    return int(scaled)


def _display_name(raw: str | None) -> str | None:
    """A company name as a headline may show it, or None."""
    if not raw or counterparty_is_withheld(raw) or counterparty_is_prose(raw):
        return None
    name = counterparty_for_display(raw)
    if name is None:
        return None
    return name.text + (AS_FILED_SUFFIX if name.as_filed else "")


# ============================================================
# 타법인주식및출자증권취득결정 — an equity acquisition
# ============================================================
#
# Observed live, three forms of one table (all in the first 600
# characters):
#
#   AP Systems (KOSDAQ, 2026-11-19, 자율공시):
#     1. 발행회사 회사명(국적) 주식회사 넥스틴(대한민국) 대표이사 박태훈 …
#        회사와의관계 계열회사 … 2. 취득내역 취득주식수(주) 728,458
#        취득금액(원) 17,337,300,400 자기자본(원) 367,562,254,108
#        자기자본대비(%) 4.72 … 3. 취득후 소유주식수 및 지분비율
#        소유주식수(주) 1,706,458 지분비율(%) 16.29
#   Samsung Electronics (KOSPI, 2026-12-09):
#     1. 발행회사 회사명 Samsung Electronics America, Inc. 국적 미국 …
#        회사와 관계 자회사 … 취득금액(원) 19,019,882,141,651 …
#        자기자본대비(%) 4.4 … 지분비율(%) 100
#   A parent's copy of a subsidiary's acquisition (Samsung, same day;
#   LS for LS ELECTRIC): "종속회사인 Samsung Electronics America, Inc.
#   의 주요경영사항 신고" before the table, and 자산총액대비(%) in place
#   of 자기자본대비(%). The acquirer is the subsidiary, and the headline
#   says so; without its name readable, there is no headline.
#
# 지분비율 is read only as "지분비율(%)" followed by a number: the bare
# word also appears in the section title "취득후 소유주식수 및 지분비율".

_ACQUISITION_SIGNATURE = "취득금액(원)"   # 취득금액(원)
_ISSUER_SECTION = "발행회사"                    # 발행회사
_TARGET_RE = re.compile(
    "회사명(\\(국적\\))?\\s+(.+?)\\s+(?:국적|대표자|대표이사)\\s"
)  # 회사명(국적)? <name> 국적|대표자|대표이사
_RELATIONSHIP_RE = re.compile("회사와\\s*의?\\s*관계\\s+(\\S+)")  # 회사와(의) 관계 <value>
_ACQUISITION_AMOUNT_RE = re.compile("취득금액\\(원\\)\\s+(" + _NUMBER + ")")
_EQUITY_RATIO_RE = re.compile("자기자본대비\\(%\\)\\s+(" + _NUMBER + ")")  # 자기자본대비(%)
_STAKE_AFTER_RE = re.compile("지분비율\\(%\\)\\s+(" + _NUMBER + ")")              # 지분비율(%)
_SUBSIDIARY_ACQUIRER_RE = re.compile(
    "(?:종속회사|자회사)인\\s+(.+?)\\s*의\\s*주요경영사항"
)  # 종속회사인|자회사인 <name> 의 주요경영사항
_TRAILING_NATIONALITY_RE = re.compile(r"\s*\([^()]*\)\s*$")

#: 회사와 관계, as the filing prints it -> the card's curated English.
#: Only a company the issuer already controls or shares a group with;
#: anything else ("-", 관계회사 or a sentence) names no relationship.
RELATIONSHIP_LABELS: dict[str, str] = {
    "자회사": "subsidiary",       # 자회사
    "종속회사": "subsidiary", # 종속회사
    "계열회사": "affiliate",  # 계열회사
}
#: A target in the issuer's own group: money moving inside the group.
IN_GROUP_RELATIONSHIPS: frozenset[str] = frozenset(RELATIONSHIP_LABELS.values())
#: A location prefix the filing may put before the relationship:
#: 해외종속회사 (overseas subsidiary), 국내종속회사 (domestic subsidiary).
#: Dongjin Semichem's 2026-12-18 acquisition of 100% of its Chinese
#: subsidiary was filed as 해외종속회사, which the table above did not
#: read, so the in-group rule did not apply and the story was High.
_RELATIONSHIP_LOCATION_PREFIXES: tuple[str, ...] = ("해외", "국내")


def relationship_label(filed: str | None) -> str | None:
    """The curated English for a filed 회사와 관계 value, or None. A
    location prefix (해외, 국내) is dropped first; nothing else is."""
    value = (filed or "").strip()
    for prefix in _RELATIONSHIP_LOCATION_PREFIXES:
        if value.startswith(prefix) and value[len(prefix):] in RELATIONSHIP_LABELS:
            value = value[len(prefix):]
            break
    return RELATIONSHIP_LABELS.get(value)


#: Corporate-form words removed before the filer's name is looked for in
#: a counterparty: 주식회사, (주), ㈜.
_CORPORATE_FORM_RE = re.compile(r"주식회사|\(주\)|㈜|\s+")
#: A filer name shorter than this is not looked for: two characters
#: ("SK", "LG", "대상") occur inside unrelated names.
MIN_FILER_NAME_CHARS = 3


def counterparty_names_filer(counterparty: str | None, filer_korean_name: str | None) -> bool:
    """True when the counterparty's name, as filed, contains the filer's
    own Korean corp name: 혜주동진쎄미켐전자재료유한공사 contains
    동진쎄미켐. Such a target is in the filer's group whatever its
    회사와 관계 says (2026-12-18). Used for the tier only: the headline
    never says "its affiliate" on this evidence, because the filing does
    not say it."""
    target = _CORPORATE_FORM_RE.sub("", counterparty or "")
    filer = _CORPORATE_FORM_RE.sub("", filer_korean_name or "")
    return len(filer) >= MIN_FILER_NAME_CHARS and filer in target


def parse_equity_acquisition(excerpt: str | None) -> StructuredFilingFacts | None:
    text = _normalise(excerpt)
    if not text or is_amendment_body(text) or _ACQUISITION_SIGNATURE not in text or _ISSUER_SECTION not in text:
        return None
    target_match = _TARGET_RE.search(text)
    target = None
    if target_match is not None:
        target = target_match.group(2).strip()
        if target_match.group(1):
            # 회사명(국적): "주식회사 넥스틴(대한민국)" — the bracket is
            # the nationality, not part of the name.
            target = _TRAILING_NATIONALITY_RE.sub("", target)
    relationship_match = _RELATIONSHIP_RE.search(text)
    relationship = relationship_label(relationship_match.group(1)) if relationship_match else None
    amount = _ACQUISITION_AMOUNT_RE.search(text)
    ratio = _EQUITY_RATIO_RE.search(text)
    stake = _STAKE_AFTER_RE.search(text)
    acquirer = _SUBSIDIARY_ACQUIRER_RE.search(text)
    return StructuredFilingFacts(
        template=EQUITY_ACQUISITION,
        amount_won=_won(amount.group(1)) if amount else None,
        amount_filed=FiledFigure(amount.group(1), WON_UNIT) if amount and _won(amount.group(1)) is not None else None,
        ratio_percent=_decimal(ratio.group(1)) if ratio else None,
        stake_after_percent=_decimal(stake.group(1)) if stake else None,
        counterparty=target,
        relationship=relationship,
        # The subsidiary that is actually acquiring, on a parent's copy.
        detail=acquirer.group(1).strip() if acquirer else None,
        kind="subsidiary_copy" if acquirer or "주요경영사항" in text[:200] else None,
    )


def equity_acquisition_headline(company: str, facts: StructuredFilingFacts) -> str | None:
    target = _display_name(facts.counterparty)
    if facts.kind == "subsidiary_copy":
        acquirer = _display_name(facts.detail)
        if acquirer is None:
            # Whose acquisition it is cannot be read: saying the parent
            # bought it would be wrong.
            return None
        company = f"{company} — subsidiary {acquirer}:"
    else:
        company = f"{company} —"
    if facts.amount_won is None and target is None:
        return None
    lead = f"{rounded_won(facts.amount_won)} acquisition of shares" if facts.amount_won is not None else "acquisition of shares"
    if target is not None:
        relation = f"its {facts.relationship} " if facts.relationship and facts.kind != "subsidiary_copy" else ""
        lead = f"{lead} in {relation}{target}"
    notes = []
    if facts.ratio_percent is not None:
        notes.append(f"{facts.ratio_percent}% of equity")
    if facts.stake_after_percent is not None:
        notes.append(f"stake after {facts.stake_after_percent}%")
    if notes:
        lead = f"{lead} ({'; '.join(notes)})"
    return f"{company} {lead}"


# ============================================================
# 장래사업ㆍ경영계획 — a business plan
# ============================================================
#
# Observed live, Samsung Electronics 2026-10-29:
#   1. 장래계획 사항 2026년 시설투자 계획 2. 주요내용 및 추진일정 …
#   예상투자금액 □ 2026년 시설투자 예상 금액: 약 84.4조원 - DS: 76.8조원
#   - SDC: 3.9조원 기대효과 …
# Free text, not a field table. What is read: the first won figure
# after 예상투자금액 (the total), each "- <Latin code>: <figure>" line
# after it (segments named in the filing's own Latin), whether the
# total says 약 (about), and the plan's year from 장래계획 사항. A plan
# with no figure after 예상투자금액 is not read at all.
#
# No share of equity is printed, and none is computed.

_PLAN_SUBJECT_RE = re.compile("장래계획\\s*사항\\s+(.+?)\\s+\\d{1,2}\\.\\s")  # 장래계획 사항 <subject> 2.
_PLAN_AMOUNT_LABEL = "예상투자금액"     # 예상투자금액
_PLAN_AMOUNT_END: tuple[str, ...] = (
    "기대효과",       # 기대효과
    "장애요인",       # 장애요인
)
_PLAN_TOTAL_RE = re.compile("(약\\s*)?(" + _NUMBER + ")\\s*(" + _UNIT_ALTERNATION + ")")   # (약) <n> <unit>
_PLAN_SEGMENT_RE = re.compile(
    "-\\s*([A-Za-z][A-Za-z0-9&]{0,11})\\s*:\\s*(" + _NUMBER + ")\\s*(" + _UNIT_ALTERNATION + ")"
)
_YEAR_RE = re.compile("(20\\d\\d)\\s*년")   # 2026년
_FACILITY_WORD = "시설투자"      # 시설투자


def parse_business_plan(excerpt: str | None) -> StructuredFilingFacts | None:
    text = _normalise(excerpt)
    start = text.find(_PLAN_AMOUNT_LABEL)
    if not text or is_amendment_body(text) or start < 0:
        return None
    region = text[start + len(_PLAN_AMOUNT_LABEL):]
    ends = [i for i in (region.find(word) for word in _PLAN_AMOUNT_END) if i >= 0]
    section = _SECTION_MARKER_RE.search(region)
    if section is not None:
        ends.append(section.start())
    region = region[: min(ends)] if ends else region
    total = _PLAN_TOTAL_RE.search(region)
    if total is None:
        return None
    amount = _won(total.group(2), _UNIT_MULTIPLIERS[total.group(3)])
    if amount is None:
        return None
    segments = []
    segments_filed = []
    for match in _PLAN_SEGMENT_RE.finditer(region[total.end():]):
        value = _won(match.group(2), _UNIT_MULTIPLIERS[match.group(3)])
        if value is None:
            segments, segments_filed = [], []
            break
        segments.append((match.group(1), value))
        segments_filed.append((match.group(1), FiledFigure(match.group(2), match.group(3))))
    subject_match = _PLAN_SUBJECT_RE.search(text)
    subject = subject_match.group(1) if subject_match else ""
    year = _YEAR_RE.search(subject)
    return StructuredFilingFacts(
        template=BUSINESS_PLAN,
        amount_won=amount,
        amount_filed=FiledFigure(total.group(2), total.group(3), approximate=bool(total.group(1))),
        approximate=bool(total.group(1)),
        segments=tuple(segments),
        segments_filed=tuple(segments_filed),
        period=year.group(1) if year else None,
        kind="facility" if _FACILITY_WORD in subject else None,
    )


def business_plan_headline(company: str, facts: StructuredFilingFacts) -> str | None:
    if facts.amount_won is None:
        return None
    plan = "facility investment plan" if facts.kind == "facility" else "investment plan"
    if facts.period:
        plan = f"{facts.period} {plan}"
    about = "about " if facts.approximate else ""
    lead = f"{plan} of {about}{rounded_won(facts.amount_won)}"
    if facts.segments:
        lead = f"{lead} ({', '.join(f'{code} {rounded_won(value)}' for code, value in facts.segments)})"
    return f"{company} — {lead}"


# ============================================================
# 연결재무제표기준영업실적등에대한전망 — the issuer's own forecast
# ============================================================
#
# Read as the form is described by the batch 2 backtest (ISC, FADU): a
# table under "단위 : 억원" (any unit DART prints is accepted and
# scaled), year columns ("2026년"), and 매출액 and 영업이익 rows. No
# forecast excerpt has been stored in production, so the column
# contract is kept narrow and checked on every filing:
#
#   * the year columns are the years printed between the unit and the
#     매출액 row, in order;
#   * a row's cells are the numbers and "-" that follow its label, up to
#     the next row label;
#   * one year column: its value is the row's first cell. More than one:
#     only when the row has exactly one cell per year.
#
# Anything else and nothing is read, so a form this module has not seen
# yields an Early card under the document type, never a wrong figure.

_FORECAST_MARKERS: tuple[str, ...] = (
    "전망",                       # 전망
)
_UNIT_RE = re.compile("단위\\s*:\\s*(" + _UNIT_ALTERNATION + ")")   # 단위 : <unit>
_REVENUE_ROW = "매출액"         # 매출액
_OPERATING_ROW = "영업이익"  # 영업이익
#: Rows that end the one before them.
_FORECAST_ROW_LABELS: tuple[str, ...] = (
    _REVENUE_ROW, _OPERATING_ROW,
    "당기순이익",           # 당기순이익
    "법인세",                       # 법인세…
    "세전",                             # 세전…
    "지배기업",                 # 지배기업…
)
_CELL_RE = re.compile("^(?:" + _NUMBER + "|-)$")
#: A forecast's year columns. The real ISC and FADU forms (2026-10-27,
#: 2026-11-25) print "2026 사업연도", not "2026년"; both are accepted.
#: Dates such as "2026-01-01" in the 대상기간 row never match.
_FORECAST_YEAR_RE = re.compile("(20\\d\\d)\\s*(?:년|사업연도)")   # 2026년 / 2026 사업연도


def _row_cells(text: str, label: str) -> list[str] | None:
    start = text.find(label)
    if start < 0:
        return None
    rest = text[start + len(label):]
    cells: list[str] = []
    for token in rest.split():
        if not _CELL_RE.match(token):
            break
        cells.append(token)
    return cells


def _forecast_cell(cells: list[str] | None, years: list[str]) -> str | None:
    """The first year's cell exactly as filed, or None."""
    if not cells:
        return None
    if len(years) == 1 or len(cells) == len(years):
        first = cells[0]
    else:
        return None
    return None if first == "-" else first


def _forecast_value(cells: list[str] | None, years: list[str], multiplier: int) -> int | None:
    cell = _forecast_cell(cells, years)
    return None if cell is None else _won(cell, multiplier)


def parse_results_forecast(excerpt: str | None) -> StructuredFilingFacts | None:
    text = _normalise(excerpt)
    if not text or is_amendment_body(text) or not any(m in text for m in _FORECAST_MARKERS):
        return None
    unit = _UNIT_RE.search(text)
    if unit is None:
        return None
    body = text[unit.end():]
    revenue_at = body.find(_REVENUE_ROW)
    if revenue_at < 0:
        return None
    years = list(dict.fromkeys(_FORECAST_YEAR_RE.findall(body[:revenue_at])))
    if not years:
        return None
    multiplier = _UNIT_MULTIPLIERS[unit.group(1)]
    revenue_cells = _row_cells(body, _REVENUE_ROW)
    operating_cells = _row_cells(body, _OPERATING_ROW)
    revenue = _forecast_value(revenue_cells, years, multiplier)
    operating = _forecast_value(operating_cells, years, multiplier)
    if revenue is None and operating is None:
        return None
    return StructuredFilingFacts(
        template=RESULTS_FORECAST,
        amount_won=revenue,
        amount_filed=FiledFigure(_forecast_cell(revenue_cells, years), unit.group(1)) if revenue is not None else None,
        operating_profit_won=operating,
        operating_profit_filed=(
            FiledFigure(_forecast_cell(operating_cells, years), unit.group(1)) if operating is not None else None
        ),
        period=years[0],
    )


def results_forecast_headline(company: str, facts: StructuredFilingFacts) -> str | None:
    parts = []
    if facts.amount_won is not None:
        parts.append(f"{rounded_won(facts.amount_won)} revenue")
    if facts.operating_profit_won is not None:
        if facts.operating_profit_won < 0:
            parts.append(f"{rounded_won(abs(facts.operating_profit_won))} operating loss")
        else:
            parts.append(f"{rounded_won(facts.operating_profit_won)} operating profit")
    if not parts or not facts.period:
        return None
    return f"{company} — {facts.period} guidance: {', '.join(parts)}"


# ============================================================
# [기재정정]단일판매ㆍ공급계약체결 — an amended contract
# ============================================================
#
# A correction notice prints a 정정사항 table — 정정항목 정정전 정정후,
# then each changed item with its before and after values — and then
# restates the whole corrected form. Only the 정정사항 table is read:
# the restated form carries the current figures with nothing to say
# they changed. Observed live:
#
#   UniTest  2026-11-30  계약금액 총액 (원) 26,867,000,000 9,031,431,802
#   LS ELECTRIC 12-04    계약금액(원) 170,289,134,809 189,234,767,645
#   Hanwha Aero 12-04    계약금액(원) 134,885,748,000 133,197,524,115
#   Doosan Ener 11-16    계약금액(원) - 1,205,568,000,625   (now disclosed)
#   Hanwha Sys  11-23    계약금액(원) - 매출액대비(%) 650,532,372,233원
#                        39.60% 669,971,869,736원 40.78%   (paired)
#
# Read: an amount that changed, or was "-" and is now filed; a
# counterparty that was "-" and is now named. Everything else a
# correction notice changes — dates, the deferral deadline, a contract
# name — is not read, and the amendment stays Background.

_AMENDMENT_AFTER = "정정후"     # 정정후
_RESTATED_FORM_RE = re.compile("단일판매\\s*[ㆍ·]?\\s*공급계약\\s*체결")  # 단일판매ㆍ공급계약 체결
_AMENDED_AMOUNT_LABELS: tuple[str, ...] = (
    "계약금액 총액 (원)",   # 계약금액 총액 (원)
    "계약금액 총액(원)",    # 계약금액 총액(원)
    "계약금액(원)",                 # 계약금액(원)
)
_RATIO_LABEL_PREFIX = "매출액대비"  # 매출액대비
_AMENDED_COUNTERPARTY_RE = re.compile(
    "(?:계약상대방|계약상대)\\s+-\\s+(.+?)(?=\\s\\d{1,2}\\.\\s|\\s-\\s|$)"
)  # 계약상대(방) - <name>
#: Words that only ever appear as a field label in DART's contract form,
#: never in a company name. Gaonchips' real correction notice
#: (2026-12-10) prints its 정정사항 cells grouped by column — every label,
#: then every before-value, then every after-value — so the text after
#: "계약상대방 -" is the next LABEL ("최근 매출액(원)"), not a name. Such a
#: field is not read: the notice stays Background rather than publish a
#: label as a counterparty.
_FIELD_LABEL_MARKERS: tuple[str, ...] = (
    "(원)", "(%)", "매출액", "주요사업", "회사와의", "관계", "판매ㆍ공급지역", "판매·공급지역",
)


def _looks_like_field_label(value: str) -> bool:
    return any(marker in value for marker in _FIELD_LABEL_MARKERS)


_WON_TOKEN_RE = re.compile("^(" + _NUMBER + ")원?$")   # 1,234원


def _won_token(token: str | None) -> int | None:
    if token is None:
        return None
    match = _WON_TOKEN_RE.match(token)
    return _won(match.group(1)) if match else None


def _filed_won(token: str | None) -> FiledFigure | None:
    """A 정정사항 cell exactly as filed, without the 원 the cell may
    carry (the unit is said once, by FiledFigure.unit)."""
    if token is None:
        return None
    match = _WON_TOKEN_RE.match(token)
    return FiledFigure(match.group(1), WON_UNIT) if match and _won(match.group(1)) is not None else None


# KOSDAQ's grouped-cell 정정사항 layout (2027-01-01). Where a KOSPI
# notice prints one row per changed field — label, before, after — a
# KOSDAQ notice can print one ROW PER SECTION whose three cells each
# hold a list: the 정정항목 cell is the section heading with its fields
# as "- " bullets, the 정정전 cell is every field's before-value in that
# order, the 정정후 cell every after-value. Flattened to text:
#
#   AP Satellite 2026-12-17  2.계약내역 - 확정 계약금액 - 계약금액 총액(원)
#                            - 매출액 대비(%) 9,430,000,000 9,430,000,000
#                            20.8 10,002,000,000 10,002,000,000 22
#   Gaonchips    2026-12-10  3. 계약상대방 - 최근 매출액(원) - 주요사업
#                            글로벌 AI반도체 기업 - - 주식회사 퓨리오사에이아이
#                            5,742,369,775 비메모리용 및 기타 …
#
# Read only where the split into cells is unambiguous: the amount
# section when every one of its 2×N cells is a single number or "-";
# the counterparty section only with exactly the two bullets above,
# the before-business cell "-", and the after-name directly before an
# after-revenue cell that is a number or "-". Anything else is not read.
_GROUPED_AMOUNT_HEADING_RE = re.compile(r"(?:^|\s)\d{1,2}\.\s*계약내역((?:\s+-\s+[^\d\s-][^-]*?)+)\s+(?=[\d-])")
_GROUPED_AMOUNT_TOTAL_LABELS: tuple[str, ...] = ("계약금액총액(원)", "계약금액(원)")
_GROUPED_AMOUNT_LABELS: frozenset[str] = frozenset({
    "확정계약금액", "확정계약금액(원)", "조건부계약금액", "조건부계약금액(원)",
    "계약금액총액(원)", "계약금액(원)", "매출액대비(%)",
})
_CELL_RE = re.compile("^(?:" + _NUMBER + "|-)$")
_GROUPED_COUNTERPARTY_RE = re.compile(
    r"계약상대방?\s+-\s+최근\s*매출액\(원\)\s+-\s+주요사업\s+"
    r"(?P<before>.+?)\s+(?:" + _NUMBER + r"|-)\s+-\s+"
    r"(?P<after>.+?)\s+(?:" + _NUMBER + r"|-)(?:\s|$)"
)


def _grouped_amount_cells(region: str) -> tuple[str | None, str | None] | None:
    """(before, after) total-amount cells from a grouped 계약내역
    section, exactly as filed; before is None when filed as "-"."""
    heading = _GROUPED_AMOUNT_HEADING_RE.search(region)
    if heading is None:
        return None
    labels = ["".join(label.split()) for label in heading.group(1).split(" - ") if label.strip()]
    if not labels or any(label not in _GROUPED_AMOUNT_LABELS for label in labels):
        return None
    cells = region[heading.end():].split()[: 2 * len(labels)]
    if len(cells) < 2 * len(labels) or not all(_CELL_RE.match(cell) for cell in cells):
        return None
    for total in _GROUPED_AMOUNT_TOTAL_LABELS:
        if total in labels:
            at = labels.index(total)
            before, after = cells[at], cells[len(labels) + at]
            if _won_token(after) is None:
                return None
            return (before if _won_token(before) is not None else None), after
    return None


def _grouped_counterparty(region: str) -> str | None:
    """The after-name of a grouped 계약상대방 section, or None."""
    match = _GROUPED_COUNTERPARTY_RE.search(region)
    if match is None:
        return None
    before, after = match.group("before").strip(), match.group("after").strip()
    # A further bullet ("- 회사와의 관계") would put a label in the
    # before-cell and shift every cell after it: not this shape.
    if _looks_like_field_label(before) or after.startswith("-"):
        return None
    return after


def _amended_cells(region: str) -> tuple[str | None, str | None] | None:
    """(before, after) cells from the 정정사항 table, exactly as filed;
    before is None when it was filed as "-". None when no amount was
    amended or the cells do not have a shape this reads."""
    for label in _AMENDED_AMOUNT_LABELS:
        at = region.find(label)
        if at < 0:
            continue
        tokens = region[at + len(label):].split()[:6]
        first, second = (tokens + [None, None])[:2]
        if _won_token(first) is not None and _won_token(second) is not None:
            return first, second
        if first == "-" and _won_token(second) is not None:
            return None, second
        if (
            first == "-" and second is not None and second.startswith(_RATIO_LABEL_PREFIX)
            and len(tokens) >= 6 and tokens[2].endswith("원") and tokens[4].endswith("원")
        ):
            # Amount and ratio rows printed as one: before-amount,
            # before-ratio, after-amount, after-ratio.
            return tokens[2], tokens[4]
        return None
    return None



def parse_contract_amendment(excerpt: str | None) -> StructuredFilingFacts | None:
    text = _normalise(excerpt)
    after = text.find(_AMENDMENT_AFTER)
    if not text or after < 0:
        return None
    region = text[after + len(_AMENDMENT_AFTER):]
    restated = _RESTATED_FORM_RE.search(region)
    if restated is not None:
        region = region[: restated.start()]
    cells = _amended_cells(region) or _grouped_amount_cells(region)
    before_cell, now_cell = cells if cells else (None, None)
    before, now = _won_token(before_cell), _won_token(now_cell)
    if before is not None and before == now:
        now = None
    counterparty = None
    revealed = _AMENDED_COUNTERPARTY_RE.search(region)
    name = revealed.group(1).strip() if revealed is not None else None
    if name is None or _looks_like_field_label(name):
        name = _grouped_counterparty(region)
    if name is not None:
        if (
            name not in ("-", "")
            and not counterparty_is_withheld(name)
            and not counterparty_is_prose(name)
            and not _looks_like_field_label(name)
        ):
            counterparty = name
    if now is None and counterparty is None:
        return None
    return StructuredFilingFacts(
        template=CONTRACT_AMENDMENT,
        amount_won=now,
        amount_filed=_filed_won(now_cell) if now is not None else None,
        previous_amount_won=before,
        previous_amount_filed=_filed_won(before_cell) if before is not None else None,
        counterparty=counterparty,
    )


def contract_amendment_headline(company: str, facts: StructuredFilingFacts) -> str | None:
    parts = []
    if facts.amount_won is not None:
        if facts.previous_amount_won is None:
            parts.append(f"contract value disclosed: {rounded_won(facts.amount_won)}")
        else:
            now, before = rounded_won(facts.amount_won), rounded_won(facts.previous_amount_won)
            if now == before:
                # A change too small to survive rounding is shown exactly.
                now, before = exact_won(facts.amount_won), exact_won(facts.previous_amount_won)
            parts.append(f"contract amended to {now} (from {before})")
    name = _display_name(facts.counterparty)
    if name is not None:
        parts.append(f"counterparty disclosed: {name}")
    if not parts:
        return None
    return f"{company} — {'; '.join(parts)}"


# ============================================================
# Dispatch
# ============================================================

_SUPPLY_CONTRACT_TITLE = "단일판매"     # 단일판매
_ACQUISITION_TITLE = "타법인주식"    # 타법인주식
_PLAN_TITLE = "장래사업"                 # 장래사업
_FORECAST_TITLE = "실적등에대한전망"   # 실적등에대한전망
_AMENDMENT_TITLE = "[기재정정]"           # [기재정정]


def parse_event_fields(report_nm: str | None, excerpt: str | None) -> StructuredFilingFacts | None:
    """The facts for a document type this module reads, chosen by the
    filing's own title, or None."""
    compact = "".join((report_nm or "").split())
    if _AMENDMENT_TITLE in compact:
        return parse_contract_amendment(excerpt) if _SUPPLY_CONTRACT_TITLE in compact else None
    if _ACQUISITION_TITLE in compact:
        return parse_equity_acquisition(excerpt)
    if _PLAN_TITLE in compact:
        return parse_business_plan(excerpt)
    if _FORECAST_TITLE in compact:
        return parse_results_forecast(excerpt)
    return None


_HEADLINES = {
    EQUITY_ACQUISITION: equity_acquisition_headline,
    BUSINESS_PLAN: business_plan_headline,
    RESULTS_FORECAST: results_forecast_headline,
    CONTRACT_AMENDMENT: contract_amendment_headline,
}


def event_headline(company: str, facts: StructuredFilingFacts) -> str | None:
    builder = _HEADLINES.get(facts.template)
    return builder(company, facts) if builder else None

"""Structured facts read out of a Korean disclosure's own field table.

WHY THIS EXISTS. A DART card currently says "Supply or Sales Contract
— 단일판매·공급계약체결": the document type, and nothing about the
event. The filing itself is far more specific than that, and it is not
prose — DART major-decision disclosures are FIELD TABLES with fixed
statutory labels, printed into the extracted text in a fixed order:

    1. 판매·공급계약 구분  상품공급
     - 세부내용  크로아티아 천무 다연장로켓 수출사업
    2. 계약내역  계약금액(원) 641,095,389,786  최근매출액(원)
       26,702,901,248,815  매출액대비(%) 2.40  대규모법인여부 해당
    3. 계약상대  크로아티아 국방부 (The Ministry of Defence of the
       Republic of Croatia)
    5. 계약기간  시작일 2026-09-10  종료일 2030-09-09

Reading a labelled number out of that table is not translation and not
interpretation. The labels are fixed strings this module matches
literally; the values are copied out byte for byte. Nothing here
renders Korean prose into English, and nothing here romanises or
translates a name — see counterparty_for_display() for the one place
that question arises and how it is answered without doing either.

"-" IS NOT ZERO AND NOT ABSENT. Korean defence contractors routinely
withhold the contract value as a trade secret and file "-" in
계약금액(원) while still filing 최근매출액(원), the company's OWN
revenue, in the very next field. A parser that treats "-" as missing
and reaches for the next number on the line turns a withheld contract
value into "₩26.7tn". Both observed live, in the same issuer, eleven
days apart. Withheld fields are therefore recorded as withheld, never
dropped, and the caller is expected to say so rather than guess.

AMENDMENTS ARE NOT READ AT ALL. A 정정신고(보고) body is a
정정전/정정후 correction table, not the original field table: the same
labels appear, each with two competing values. Reading one would be a
coin flip between the old figure and the new. is_amendment_body()
detects them and parse_structured_fields() returns None."""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from src.config.tracked_companies import get_tracked_companies
from src.data_access.daily_news import korean_counterparty_glossary
from src.logic.evidence_labels import COMPUTED_FIGURE_LABEL

#: A field filed as withheld. DART prints a bare hyphen (ASCII or the
#: full-width form) where a value is not disclosed.
_WITHHELD_VALUES: frozenset[str] = frozenset({"-", "\uff0d", "\u2013", "\u2014", ""})

#: The amendment marker in a corrected disclosure's own body.
_AMENDMENT_MARKERS: tuple[str, ...] = (
    "\uc815\uc815\uc2e0\uace0",       # 정정신고
    "\uc815\uc815\uc804",             # 정정전
    "\uc815\uc815\ud6c4",             # 정정후
    "[\uae30\uc7ac\uc815\uc815]",     # [기재정정]
)

#: 특별배당 — the marker a filing uses to call a dividend special.
_SPECIAL_DIVIDEND = "\ud2b9\ubcc4"

SUPPLY_CONTRACT = "supply_contract"
FACILITY_INVESTMENT = "facility_investment"
CASH_DIVIDEND = "cash_dividend"
TREASURY_ACQUISITION = "treasury_acquisition"
TREASURY_DISPOSAL = "treasury_disposal"
PROVISIONAL_RESULTS = "provisional_results"
DERIVATIVES_LOSS = "derivatives_loss"
# Read by dart_event_fields, which builds their headlines too. Named
# here so every template constant lives in one place.
EQUITY_ACQUISITION = "equity_acquisition"
BUSINESS_PLAN = "business_plan"
RESULTS_FORECAST = "results_forecast"
CONTRACT_AMENDMENT = "contract_amendment"
EVENT_FIELD_TEMPLATES: frozenset[str] = frozenset({
    EQUITY_ACQUISITION, BUSINESS_PLAN, RESULTS_FORECAST, CONTRACT_AMENDMENT,
})

#: field key -> the statutory label(s) DART prints, longest first so a
#: label that contains another ("자기자본대비" vs "자기자본") cannot be
#: matched by its own prefix.
_TEMPLATES: dict[str, dict[str, tuple[str, ...]]] = {
    SUPPLY_CONTRACT: {
        "kind": ("\ud310\ub9e4\u00b7\uacf5\uae09\uacc4\uc57d \uad6c\ubd84", "\ud310\ub9e4\u00b7\uacf5\uae09\uacc4\uc57d\uad6c\ubd84"),
        "detail": ("\uccb4\uacb0\uacc4\uc57d\uba85", "\uc138\ubd80\ub0b4\uc6a9"),
        "amount": ("\uacc4\uc57d\uae08\uc561",),
        "recent_revenue": ("\ucd5c\uadfc\ub9e4\ucd9c\uc561",),
        "ratio": ("\ub9e4\ucd9c\uc561\ub300\ube44",),
        "large_corporation": ("\ub300\uaddc\ubaa8\ubc95\uc778\uc5ec\ubd80",),
        "counterparty": ("\uacc4\uc57d\uc0c1\ub300\ubc29", "\uacc4\uc57d\uc0c1\ub300"),
        "relationship": ("\ud68c\uc0ac\uc640\uc758 \uad00\uacc4", "\ud68c\uc0ac\uc640\uc758\uad00\uacc4"),
        "region": ("\ud310\ub9e4\u00b7\uacf5\uae09\uc9c0\uc5ed",),
        "start_date": ("\uc2dc\uc791\uc77c",),
        "end_date": ("\uc885\ub8cc\uc77c",),
    },
    FACILITY_INVESTMENT: {
        "kind": ("\ud22c\uc790\uad6c\ubd84",),
        "detail": ("\ud22c\uc790\ub300\uc0c1",),
        "amount": ("\ud22c\uc790\uae08\uc561",),
        "equity": ("\uc790\uae30\uc790\ubcf8",),
        "ratio": ("\uc790\uae30\uc790\ubcf8\ub300\ube44",),
        "large_corporation": ("\ub300\uaddc\ubaa8\ubc95\uc778\uc5ec\ubd80",),
        "purpose": ("\ud22c\uc790\ubaa9\uc801",),
    },
}

_TEMPLATES[CASH_DIVIDEND] = {
    "kind": ("\ubc30\ub2f9\uad6c\ubd84",),                              # 배당구분
    "per_share": ("1\uc8fc\ub2f9 \ubc30\ub2f9\uae08", "1\uc8fc\ub2f9\ubc30\ub2f9\uae08"),     # 1주당 배당금
    "ratio": ("\uc2dc\uac00\ubc30\ub2f9\ub960", "\uc2dc\uac00\ubc30\ub2f9\ub960(%)"),        # 시가배당률
    "amount": ("\ubc30\ub2f9\uae08\ucd1d\uc561",),                     # 배당금총액
    "record_date": ("\ubc30\ub2f9\uae30\uc900\uc77c",),                # 배당기준일
}
_TEMPLATES[TREASURY_ACQUISITION] = {
    "shares": ("\ucde8\ub4dd\uc608\uc815\uc8fc\uc2dd",),              # 취득예정주식
    "amount": ("\ucde8\ub4dd\uc608\uc815\uae08\uc561",),              # 취득예정금액
    "start_date": ("\uc2dc\uc791\uc77c",),
    "end_date": ("\uc885\ub8cc\uc77c",),
}
#: 파생상품거래손실발생 (a derivatives trading loss). Observed live on
#: SK Hynix's 2026-08-14 filing (KOSPI form):
#:   2. 손실발생내역 손실발생금액(원) (기신고분 제외) 3,977,121,095,025
#:      자기자본(원) 120,666,750,890,698 자기자본대비(%) 3.3
#: "(기신고분 제외)" ("excluding amounts already reported") sits between
#: the label and the figure, and is skipped before the figure is read.
_TEMPLATES[DERIVATIVES_LOSS] = {
    # 손실발생금액 on the KOSPI form; 손실누계잔액 on the KOSDAQ one
    # (ADTechnology, Hana Materials), as the batch 2 backtest printed it.
    "amount": ("\uc190\uc2e4\ubc1c\uc0dd\uae08\uc561", "\uc190\uc2e4\ub204\uacc4\uc794\uc561"),
    "equity": ("\uc790\uae30\uc790\ubcf8",),                      # 자기자본
    "ratio": ("\uc790\uae30\uc790\ubcf8\ub300\ube44",),          # 자기자본대비
    "large_corporation": ("\ub300\uaddc\ubaa8\ubc95\uc778\uc5ec\ubd80",),
}
_ALREADY_REPORTED_EXCLUDED_RE = re.compile(r"^\(\s*\uae30\uc2e0\uace0\ubd84\s*\uc81c\uc678\s*\)\s*")  # (기신고분 제외)
_TEMPLATES[TREASURY_DISPOSAL] = {
    "shares": ("\ucc98\ubd84\uc608\uc815\uc8fc\uc2dd",),              # 처분예정주식
    "amount": ("\ucc98\ubd84\uc608\uc815\uae08\uc561",),              # 처분예정금액
    "start_date": ("\uc2dc\uc791\uc77c",),
    "end_date": ("\uc885\ub8cc\uc77c",),
}

#: Which label identifies each template: the AMOUNT field, AS THE
#: TABLE PRINTS IT, followed by its "(\uc6d0)" unit. Samsung's
#: \uc7a5\ub798\uc0ac\uc5c5\u00b7\uacbd\uc601\uacc4\ud68d disclosure mentions \ud22c\uc790\uae08\uc561 in running
#: prose and was detected as a facility-investment table on that alone.
#: It parsed to nothing and produced no headline, so nothing wrong
#: reached a card — but a template this module cannot actually read
#: should not be claimed in the first place.
_TEMPLATE_SIGNATURES: tuple[tuple[str, str], ...] = (
    (SUPPLY_CONTRACT, "\uacc4\uc57d\uae08\uc561 \ucd1d\uc561(\uc6d0)"),  # KOSDAQ form, below
    (SUPPLY_CONTRACT, "\uacc4\uc57d\uae08\uc561(\uc6d0)"),
    (FACILITY_INVESTMENT, "\ud22c\uc790\uae08\uc561(\uc6d0)"),
    (CASH_DIVIDEND, "\ubc30\ub2f9\uae08\ucd1d\uc561(\uc6d0)"),
    (TREASURY_ACQUISITION, "\ucde8\ub4dd\uc608\uc815\uae08\uc561(\uc6d0)"),
    (TREASURY_DISPOSAL, "\ucc98\ubd84\uc608\uc815\uae08\uc561(\uc6d0)"),
    (DERIVATIVES_LOSS, "\uc190\uc2e4\ubc1c\uc0dd\uae08\uc561(\uc6d0)"),  # 손실발생금액(원)
    (DERIVATIVES_LOSS, "\uc190\uc2e4\ub204\uacc4\uc794\uc561(\uc6d0)"),  # 손실누계잔액(원), KOSDAQ
)

# ------------------------------------------------------------
# The KOSDAQ supply-contract form
# ------------------------------------------------------------
#
# KOSDAQ issuers file 단일판매ㆍ공급계약체결 on a different form from
# the KOSPI one above, and the parser never recognised it: the 90-day
# backtest of the Korea-expansion issuers had eleven such contracts
# (UniTest, Techwing, TES, Exicon, NEXTIN) carded as the bare document
# type. Observed live, every one of them:
#
#   1. 판매ㆍ공급계약 내용  HBM 검사장비 공급계약 체결
#   2. 계약내역  조건부 계약여부 미해당  확정 계약금액 8,580,000,000
#      조건부 계약금액 -  계약금액 총액(원) 8,580,000,000
#      최근 매출액(원) 159,128,398,402  매출액 대비(%) 5.39
#   3. 계약상대방  삼성전자 주식회사  - 최근 매출액(원) 333,605,938,000,000
#      - 주요사업 …  - 회사와의 관계 -
#
# Three differences matter. It never prints 계약금액(원), so the KOSPI
# signature cannot see it; the headline amount is 계약금액 총액, the
# total of the confirmed and conditional parts; and the counterparty
# block carries the COUNTERPARTY's revenue under the same 최근 매출액
# label as the filer's own. That last one is why the counterparty value
# is cut at its first sub-field: read naively, Samsung Electronics'
# ₩333.6tn would sit next to a ₩8.6bn contract.
_KOSDAQ_SUPPLY_CONTRACT_SIGNATURE = "\uacc4\uc57d\uae08\uc561 \ucd1d\uc561(\uc6d0)"  # 계약금액 총액(원)
_KOSDAQ_SUPPLY_CONTRACT_LABELS: dict[str, tuple[str, ...]] = {
    "detail": ("\ud310\ub9e4\u318d\uacf5\uae09\uacc4\uc57d \ub0b4\uc6a9", "\ud310\ub9e4\u00b7\uacf5\uae09\uacc4\uc57d \ub0b4\uc6a9"),  # 판매ㆍ공급계약 내용
    "amount": ("\uacc4\uc57d\uae08\uc561 \ucd1d\uc561",),            # 계약금액 총액
    "recent_revenue": ("\ucd5c\uadfc \ub9e4\ucd9c\uc561",),           # 최근 매출액 — the filer's, first
    "ratio": ("\ub9e4\ucd9c\uc561 \ub300\ube44",),                     # 매출액 대비
    "counterparty": ("\uacc4\uc57d\uc0c1\ub300\ubc29",),               # 계약상대방
    "region": ("\ud310\ub9e4\u318d\uacf5\uae09\uc9c0\uc5ed", "\ud310\ub9e4\u00b7\uacf5\uae09\uc9c0\uc5ed"),  # 판매ㆍ공급지역
    "start_date": ("\uc2dc\uc791\uc77c",),
    "end_date": ("\uc885\ub8cc\uc77c",),
}
#: Where the counterparty's own sub-fields begin. Its value ends there.
_KOSDAQ_COUNTERPARTY_STOPS: tuple[str, ...] = (
    " - \ucd5c\uadfc \ub9e4\ucd9c\uc561",      #  - 최근 매출액
    " - \uc8fc\uc694\uc0ac\uc5c5",              #  - 주요사업
    " - \ud68c\uc0ac\uc640\uc758 \uad00\uacc4",  #  - 회사와의 관계
)


#: Words a filing uses to say WHO the counterparty is will be disclosed
#: later, not who it is. Korea batch 2's backtest printed Sanil
#: Electric's counterparty field into three headlines as "...상호 보안
#: 유지 계약 규정에 의해 공시유보기한 이후 공개될 예정입니다...": a
#: confidentiality sentence, not a name. Such a counterparty is recorded
#: as withheld, exactly like one filed as "-".
_WITHHELD_COUNTERPARTY_MARKERS: tuple[str, ...] = (
    "\ubcf4\uc548\uc720\uc9c0",          # 보안유지 confidentiality
    "\ube44\ubc00\uc720\uc9c0",          # 비밀유지 secrecy
    "\uacf5\uc2dc\uc720\ubcf4",          # 공시유보 disclosure deferred
    "\uc720\ubcf4\uae30\ud55c",          # 유보기한 deferral deadline
    "\ube44\uacf5\uac1c",                # 비공개 not disclosed
    "\uacf5\uac1c\ub420 \uc608\uc815",    # 공개될 예정 to be disclosed
    "\uacf5\uac1c \uc608\uc815",          # 공개 예정
    "\ubbf8\uacf5\uac1c",                # 미공개
)

#: A name is not a sentence. Korean prose ends its sentences in
#: "-니다"/"-ㅂ니다" or "-함"/"-임"; a counterparty value carrying any of
#: these, or longer than any real name, is body text that ran into the
#: field, and is never shown. Checked after the withheld markers, so a
#: confidentiality sentence is still reported as withheld.
_PROSE_ENDINGS: tuple[str, ...] = ("\ub2c8\ub2e4", "\uc608\uc815")  # 니다, 예정
_MAX_COUNTERPARTY_CHARS = 120


def counterparty_is_withheld(value: str | None) -> bool:
    """True when the counterparty field says the name is confidential
    or will be disclosed later, rather than naming anyone."""
    compact = value or ""
    return any(marker in compact for marker in _WITHHELD_COUNTERPARTY_MARKERS)


def counterparty_is_prose(value: str | None) -> bool:
    """True when the field holds a sentence rather than a name."""
    text = (value or "").strip()
    return len(text) > _MAX_COUNTERPARTY_CHARS or any(ending in text for ending in _PROSE_ENDINGS)


def _cut_at_first(value: str, stops: tuple[str, ...]) -> str:
    cut = min((i for i in (value.find(stop) for stop in stops) if i >= 0), default=-1)
    value = value[:cut] if cut >= 0 else value
    return re.sub(r"\s+[-\u2013\u2014\uff0d]\s*$", "", " " + value).strip(" \t:\u00b7")


#: Curated English for each template's two headline numbers. A hand
#: translation of a fixed statutory label, written once — the same
#: discipline as filing_display's category tables, and the only English
#: this module introduces.
AMOUNT_LABELS: dict[str, str] = {
    SUPPLY_CONTRACT: "contract value",
    FACILITY_INVESTMENT: "investment",
    CASH_DIVIDEND: "dividend",
    TREASURY_ACQUISITION: "buyback",
    TREASURY_DISPOSAL: "disposal",
    PROVISIONAL_RESULTS: "revenue",
    DERIVATIVES_LOSS: "loss",
}
RATIO_LABELS: dict[str, str] = {
    SUPPLY_CONTRACT: "of recent revenue",
    FACILITY_INVESTMENT: "of equity",
    CASH_DIVIDEND: "dividend yield",
    PROVISIONAL_RESULTS: "year on year",
    DERIVATIVES_LOSS: "of equity",
}

#: "(원)" won, "(%)" percent, "(주)" shares — the unit DART prints
#: as part of the label itself.
_UNIT_SUFFIX_RE = re.compile(r"^\s*\((?:\uc6d0|%|\uc8fc)\)\s*")
#: DART numbers its sections "1. " "2. " "3. ". A value ends where the
#: next numbered section begins, even when that section's own label is
#: not one this module tracks — otherwise 판매·공급지역 reads as
#: "크로아티아 5. 계약기간". The trailing space is required, so a
#: decimal ratio ("2.40") and an ISO date are never mistaken for one.
_SECTION_MARKER_RE = re.compile(r"\s\d{1,2}\.\s")
_NUMBER_RE = re.compile(r"^-?[\d,]+(?:\.\d+)?$")
_LATIN_RE = re.compile(r"[A-Za-z]")
_HANGUL_RE = re.compile(r"[\uac00-\ud7a3]")
#: A parenthesised run with no Hangul in it — the filing's own English
#: rendering of a counterparty, which many DART filings print.
_ENGLISH_PARENTHETICAL_RE = re.compile(r"\(([^()\uac00-\ud7a3]{3,120})\)")


#: How a field note names the unit a figure was filed in
#: (design/EVIDENCE_RULES.md, R3 and G-H2). The number stays exactly as
#: printed; this only says what one unit of it is. 원 needs no label:
#: the figure is already in won and is shown with ₩ in front of it.
FILED_UNIT_LABELS: dict[str, str] = {
    "\ucc9c\uc6d0": "\u20a9 thousand units",        # 천원
    "\ubc31\ub9cc\uc6d0": "\u20a9 million units",   # 백만원
    "\uc5b5\uc6d0": "\u20a9100 million units",       # 억원
    "\uc870\uc6d0": "\u20a9 trillion units",         # 조원
}
WON_UNIT = "\uc6d0"   # 원


@dataclass(frozen=True)
class FiledFigure:
    """A figure exactly as the filing prints it: the number's own
    characters (grouping, decimals and sign included) and the unit
    DART declared for it. `approximate` is the filing's own 약 (about).
    Nothing here is scaled or rounded; the won value a parser computes
    from it is a separate field and is our calculation, not the
    filing's."""

    number: str
    unit: str
    approximate: bool = False


@dataclass(frozen=True)
class StructuredFilingFacts:
    """What the field table said. Every string is copied from the
    filing; nothing is rephrased.

    `withheld` names the fields the filing printed as "-", so a caller
    can distinguish "the contract is worth nothing we can show" from
    "we did not look"."""

    template: str
    kind: str | None = None
    amount_won: int | None = None
    ratio_percent: Decimal | None = None
    counterparty: str | None = None
    per_share_won: int | None = None
    operating_profit_won: int | None = None
    operating_profit_yoy: Decimal | None = None
    record_date: str | None = None
    shares: int | None = None
    detail: str | None = None
    region: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    withheld: tuple[str, ...] = ()
    # Read by dart_event_fields only; None/False/() everywhere else.
    relationship: str | None = None          # curated English: "subsidiary", "affiliate"
    stake_after_percent: Decimal | None = None
    non_cash: bool = False                   # derivatives: the filing says no cash left
    cause_visible: bool = False              # derivatives: the cause section was read
    approximate: bool = False                # business plan: the filing says 약
    period: str | None = None                # "2026": forecast year, plan year
    segments: tuple[tuple[str, int], ...] = ()   # business plan: (Latin segment code, won)
    previous_amount_won: int | None = None   # contract amendment: the figure before
    # The same figures exactly as filed, for the field note (G-H2). Set
    # by every parser that sets the won value beside it.
    amount_filed: FiledFigure | None = None
    operating_profit_filed: FiledFigure | None = None
    previous_amount_filed: FiledFigure | None = None
    segments_filed: tuple[tuple[str, FiledFigure], ...] = ()

    @property
    def amount_label(self) -> str:
        return AMOUNT_LABELS[self.template]

    @property
    def ratio_label(self) -> str:
        return RATIO_LABELS[self.template]

    @property
    def is_special_dividend(self) -> bool:
        """True when the filing itself calls this a special dividend.

        Currently never true in this corpus: every dividend filing in
        the store declares 배당구분 분기배당 (quarterly), including
        Samsung's ₩4,601-per-share one, which a reader would plainly
        call special against its own ₩374 quarterly. The filing does
        not say so, and this module does not infer it — comparing an
        issuer's dividend against its own previous filing is a
        cross-filing question, not a field-table one."""
        return self.template == CASH_DIVIDEND and _SPECIAL_DIVIDEND in (self.kind or "")

    @property
    def has_headline_numbers(self) -> bool:
        return self.amount_won is not None or self.ratio_percent is not None

    @property
    def has_figures(self) -> bool:
        """True when at least one number read from the filing reaches
        the headline. The bridge's one invariant rests on this: a DART
        card without a filed figure in its headline is never High."""
        return any(value is not None for value in (
            self.amount_won, self.ratio_percent, self.per_share_won, self.shares,
            self.operating_profit_won, self.stake_after_percent,
        ))


def is_amendment_body(text: str) -> bool:
    """True for a 정정신고(보고) correction table.

    Its labels are the originals', each carrying a 정정전 (before) and a
    정정후 (after) value, so picking "the" value is a coin flip between
    a superseded figure and a current one."""
    return any(marker in (text or "") for marker in _AMENDMENT_MARKERS)


def _normalise(text: str) -> str:
    return " ".join((text or "").split())


def _label_positions(text: str, template: dict[str, tuple[str, ...]]) -> list[tuple[int, int, str]]:
    """(start, end, field_key) for every label found, in document
    order. Longer labels win over shorter ones that start at the same
    place, so 자기자본대비 is never read as 자기자본."""
    found: list[tuple[int, int, str]] = []
    for key, labels in template.items():
        for label in labels:
            index = text.find(label)
            if index >= 0:
                found.append((index, index + len(label), key))
                break
    found.sort()
    deduped: list[tuple[int, int, str]] = []
    for start, end, key in found:
        if deduped and start < deduped[-1][1]:
            # Overlapping labels: keep whichever reaches further right,
            # which is the longer, more specific one.
            if end > deduped[-1][1]:
                deduped[-1] = (deduped[-1][0], end, key)
            continue
        deduped.append((start, end, key))
    return deduped


def _value_after(text: str, end: int, next_start: int | None) -> str:
    raw = text[end : next_start if next_start is not None else len(text)]
    raw = _UNIT_SUFFIX_RE.sub("", raw)
    section = _SECTION_MARKER_RE.search(raw)
    if section is not None:
        raw = raw[: section.start()]
    # A trailing bullet belongs to the NEXT field's label, not to this
    # value: "계약상대 <name> - 회사와의 관계" puts the hyphen that
    # introduces the following line at the end of the name.
    raw = re.sub(r"\s+[-\u2013\u2014\uff0d]\s*$", "", raw)
    return raw.strip(" \t:\u00b7")


#: A share class printed between a numeric label and its value —
#: "취득예정금액(원) 보통주식 14,999,999,992,000 기타주식 -". The first
#: class is the one the headline reports; the rest sit behind it.
_SHARE_CLASS_SUBLABELS: tuple[str, ...] = (
    "\ubcf4\ud1b5\uc8fc\uc2dd",   # 보통주식 common
    "\uc885\ub958\uc8fc\uc2dd",   # 종류주식 class
    "\uc6b0\uc120\uc8fc\uc2dd",   # 우선주식 preferred
    "\uae30\ud0c0\uc8fc\uc2dd",   # 기타주식 other
    "\ub2f9\ud574\uc2e4\uc801",   # 당해실적 this period
)


def _first_numeric_token(span: str) -> str | None:
    """The value of a numeric field, reading past any share-class
    sub-label. None when the field was withheld.

    Returns the FIRST token rather than scanning for any number in the
    span, deliberately: scanning is what turns a withheld contract
    value into the company's own revenue two fields later."""
    for token in span.split():
        if token in _SHARE_CLASS_SUBLABELS:
            continue
        return token
    return None


def _as_int(value: str) -> int | None:
    if not _NUMBER_RE.match(value):
        return None
    try:
        return int(Decimal(value.replace(",", "")))
    except (InvalidOperation, ValueError):
        return None


def _as_decimal(value: str) -> Decimal | None:
    if not _NUMBER_RE.match(value):
        return None
    try:
        return Decimal(value.replace(",", ""))
    except InvalidOperation:
        return None


def detect_template(text: str) -> str | None:
    for template, signature in _TEMPLATE_SIGNATURES:
        if signature in text:
            return template
    return None


def parse_structured_fields(excerpt: str | None) -> StructuredFilingFacts | None:
    """The filing's own field values, or None.

    None for an empty excerpt, an amendment body, or a document whose
    field table this module does not know. Never a partial guess from a
    document it could not identify."""
    text = _normalise(excerpt or "")
    if not text or is_amendment_body(text):
        return None
    template = detect_template(text)
    if template is None:
        # The one table-shaped disclosure, tried last so a label:value
        # template is always preferred where one exists.
        return parse_provisional_results(text)

    kosdaq_form = template == SUPPLY_CONTRACT and _KOSDAQ_SUPPLY_CONTRACT_SIGNATURE in text
    labels = _KOSDAQ_SUPPLY_CONTRACT_LABELS if kosdaq_form else _TEMPLATES[template]
    positions = _label_positions(text, labels)
    values: dict[str, str] = {}
    for index, (_, end, key) in enumerate(positions):
        next_start = positions[index + 1][0] if index + 1 < len(positions) else None
        values[key] = _value_after(text, end, next_start)
    if kosdaq_form and "counterparty" in values:
        values["counterparty"] = _cut_at_first(values["counterparty"], _KOSDAQ_COUNTERPARTY_STOPS)
    if template == DERIVATIVES_LOSS and "amount" in values:
        values["amount"] = _ALREADY_REPORTED_EXCLUDED_RE.sub("", values["amount"])

    withheld = [
        key for key in ("amount", "ratio", "counterparty", "detail")
        if key in values
        and (_first_numeric_token(values[key]) or values[key].strip()) in _WITHHELD_VALUES
    ]
    # A counterparty field holding a confidentiality sentence names no
    # one: withheld. One holding any other sentence is not shown at all.
    # Neither ever reaches a headline.
    if "counterparty" in values and "counterparty" not in withheld:
        if counterparty_is_withheld(values["counterparty"]):
            withheld.append("counterparty")
            values["counterparty"] = "-"
        elif counterparty_is_prose(values["counterparty"]):
            values["counterparty"] = "-"
    withheld = tuple(withheld)

    def present(key: str) -> str | None:
        value = values.get(key, "").strip()
        return None if value in _WITHHELD_VALUES else value

    def numeric(key: str) -> str | None:
        span = values.get(key)
        if span is None:
            return None
        token = _first_numeric_token(span)
        return None if token is None or token in _WITHHELD_VALUES else token

    non_cash, cause_visible = (
        derivatives_loss_nature(text) if template == DERIVATIVES_LOSS else (False, False)
    )
    amount_text = numeric("amount")
    ratio_text = numeric("ratio")
    per_share_text = numeric("per_share")
    shares_text = numeric("shares")
    return StructuredFilingFacts(
        template=template,
        kind=present("kind"),
        amount_won=_as_int(amount_text) if amount_text else None,
        amount_filed=(
            FiledFigure(amount_text, WON_UNIT) if amount_text and _as_int(amount_text) is not None else None
        ),
        ratio_percent=_as_decimal(ratio_text) if ratio_text else None,
        per_share_won=_as_int(per_share_text) if per_share_text else None,
        shares=_as_int(shares_text) if shares_text else None,
        counterparty=present("counterparty"),
        detail=present("detail"),
        region=present("region"),
        start_date=present("start_date"),
        end_date=present("end_date"),
        record_date=present("record_date"),
        withheld=withheld,
        non_cash=non_cash,
        cause_visible=cause_visible,
    )


#: A derivatives loss that never left the company as cash. Korea
#: batch 2's backtest and SK Hynix's own 2026-08-14 filing show the
#: pattern: a convertible or exchangeable bond's embedded option is
#: revalued as the share price rises, and the filing says so —
#: "1. 파생상품거래 종류 교환사채 … 회계적으로 인식한 손실 … 실질적인
#: 현금 유출은 없습니다". That is an accounting entry, not a trading loss.
_NON_CASH_STATEMENT_RE = re.compile(
    "\ud604\uae08\\s*\uc720\ucd9c[\uc740\uc774]?\\s*(?:\uc5c6|\ubc1c\uc0dd\ud558\uc9c0)"  # 현금 유출은 없 / 발생하지
    "|\ube44\ud604\uae08"                                                         # 비현금
)
_BOND_INSTRUMENTS: tuple[str, ...] = (
    "\uc804\ud658\uc0ac\ucc44",          # 전환사채 convertible bond
    "\uad50\ud658\uc0ac\ucc44",          # 교환사채 exchangeable bond
    "\uc2e0\uc8fc\uc778\uc218\uad8c",    # 신주인수권 warrant
)
_VALUATION_LOSS = "\ud3c9\uac00\uc190\uc2e4"     # 평가손실
#: Where the form states the loss's cause. Without it in the excerpt,
#: nothing says whether the loss was a trade or a revaluation.
_LOSS_CAUSE_LABELS: tuple[str, ...] = (
    "\uc8fc\uc694\uc6d0\uc778",           # 주요원인
    "\ubc1c\uc0dd\uc0ac\uc720",           # 발생사유
    "\uc190\uc2e4\uc0ac\uc720",           # 손실사유
)


def derivatives_loss_nature(text: str) -> tuple[bool, bool]:
    """(non_cash, cause_visible) for a derivatives-loss filing.

    Non-cash when the filing says no cash left, or names a valuation
    loss (평가손실) on a convertible or exchangeable bond or a warrant.
    cause_visible is False when the excerpt stops before the cause is
    stated: then the loss is neither shown as non-cash nor allowed High,
    because what it was cannot be read."""
    compact = _normalise(text)
    instrument = any(word in compact for word in _BOND_INSTRUMENTS)
    non_cash = bool(_NON_CASH_STATEMENT_RE.search(compact)) or (instrument and _VALUATION_LOSS in compact)
    cause_visible = any(label in compact for label in _LOSS_CAUSE_LABELS) or non_cash
    return non_cash, cause_visible


def _tracked_english_name(native: str) -> str | None:
    """The registry's English name for a company filed under its Korean
    name — resolved on TrackedCompany.native_name, never by
    transliterating anything.

    Live since the Korean native_name backfill: ten of the twelve
    DART-tracked companies now carry their name as OpenDART's own
    corpCode.xml files it, so a filing naming one of them as a
    counterparty shows the English name instead of Korean labelled "as
    filed". The other two have never been scanned and carry no native
    name, so they fall through to the later cases exactly as before.

    Resolution is on native_name and nothing else. The alternative —
    matching on a romanisation this module invents — is the thing that
    must never happen, which is why this was written before there was
    anything for it to match."""
    key = _korean_legal_name_key(native)
    if not key:
        return None
    for company in get_tracked_companies():
        if company.native_name and _korean_legal_name_key(company.native_name) == key:
            return company.name
    return None


#: The Korean legal-form markers a filing may print around a company's
#: name: KOSDAQ supply contracts name Samsung Electronics as "삼성전자
#: 주식회사" where the registry's native_name is "삼성전자". Removing
#: these (and spaces) is the only normalisation — still no romanisation.
_KOREAN_LEGAL_FORMS: tuple[str, ...] = ("\uc8fc\uc2dd\ud68c\uc0ac", "(\uc8fc)", "\u321c")  # 주식회사, (주), ㈜


def _korean_legal_name_key(name: str) -> str:
    key = name
    for form in _KOREAN_LEGAL_FORMS:
        key = key.replace(form, "")
    return re.sub(r"\s+", "", key)


@dataclass(frozen=True)
class CounterpartyName:
    """`as_filed` is True when `text` is the filing's own Korean, which
    the caller must label as such rather than present as English."""

    text: str
    as_filed: bool


def counterparty_for_display(value: str | None) -> CounterpartyName | None:
    """The counterparty as it may be shown, and whether it is Korean.

    Four cases, in order, and none of them involves this module
    producing a name of its own:

      1. the registry already knows the company in English
      2. the filing itself prints an English rendering in brackets —
         "크로아티아 국방부 (The Ministry of Defence of the Republic of
         Croatia)" — which is the FILING's English, not ours
      3. the filed name is already Latin script, as many foreign
         counterparties are
      4. otherwise the Korean exactly as filed, flagged so the card can
         say so

      4a. (2026-12-18) before 4: a Korean name or description in the
         reviewed korean_counterparty_glossary, shown as its official
         English with the filing's Korean beside it — "Public
         Procurement Service (as filed: 조달청)". The English is a
         reviewed list entry with its official source, not produced
         here; a name not in that list falls through to case 4.

    There is deliberately no romanisation and no machine translation."""
    raw = (value or "").strip()
    if not raw:
        return None

    tracked = _tracked_english_name(raw)
    if tracked:
        return CounterpartyName(tracked, as_filed=False)

    # Case 2 is for a KOREAN name with its English in brackets. A name
    # that is already Latin keeps its own brackets: "Micron
    # Semiconductor Technology India Private Limited(SEZ Unit)" is a
    # name with a qualifier, and showing just "SEZ Unit" would be wrong.
    english = _ENGLISH_PARENTHETICAL_RE.search(raw) if _HANGUL_RE.search(raw) else None
    if english and _LATIN_RE.search(english.group(1)):
        return CounterpartyName(english.group(1).strip(), as_filed=False)

    if not _HANGUL_RE.search(raw):
        return CounterpartyName(raw, as_filed=False)

    # Case 4a (2026-12-18): a Korean name or description in the reviewed
    # glossary, shown as its official English with the filing's own
    # Korean beside it — "Public Procurement Service (as filed: 조달청)".
    # The text already carries the Korean, so it is not flagged again.
    glossary = korean_counterparty_glossary.english_rendering(raw)
    if glossary:
        return CounterpartyName(glossary, as_filed=False)

    return CounterpartyName(raw, as_filed=True)


# ============================================================
# Rendering
# ============================================================

#: Won is denominated small — a mid-size contract runs to twelve
#: digits — so an exact figure cannot sit in a headline:
#: "₩641,095,389,786 supply contract" is unreadable. The headline
#: carries a rounded figure and the card carries the exact one, which
#: is why exact_won() exists alongside this.
_SCALES: tuple[tuple[int, str], ...] = (
    (1_000_000_000_000, "tn"),
    (1_000_000_000, "bn"),
    (1_000_000, "m"),
)
_WON = "₩"


def exact_won(amount: int) -> str:
    """The figure exactly as filed, grouped. For the card body, never
    the headline."""
    return f"{_WON}{amount:,}"


def rounded_won(amount: int) -> str:
    """A rounded figure for the headline — DERIVED, not verbatim, which
    is the one place this module's output is not a copy of the filing.
    Always paired with exact_won() on the card so the filed figure is
    never only available by rounding backwards."""
    for scale, suffix in _SCALES:
        if abs(amount) >= scale:
            value = Decimal(amount) / Decimal(scale)
            return f"{_WON}{value.quantize(Decimal('0.1'))}{suffix}"
    return exact_won(amount)


#: What the card calls each template's event. Curated English for a
#: fixed statutory document type, same as filing_display's tables.
EVENT_LABELS: dict[str, str] = {
    SUPPLY_CONTRACT: "supply contract",
    FACILITY_INVESTMENT: "new facility investment",
    CASH_DIVIDEND: "dividend",
    TREASURY_ACQUISITION: "treasury share buyback",
    TREASURY_DISPOSAL: "treasury share disposal",
    PROVISIONAL_RESULTS: "provisional revenue",
    DERIVATIVES_LOSS: "derivatives trading loss",
}

AS_FILED_SUFFIX = " (as filed)"
NON_CASH_DERIVATIVES_LOSS = "non-cash derivatives loss"

#: What the card says when the issuer filed "-" for the figure. A
#: filing that withholds its value but NAMES ITS COUNTERPARTY is still
#: worth a headline: who the contract is with is the news, and
#: "withheld" is the honest label for the part the issuer chose not to
#: disclose. Observed live on Hanwha Aerospace's 2026-08-31 contract
#: with INDRA SISTEMAS S.A., where both figures were "-" and the
#: counterparty was named in full.
_WITHHELD_NOTES: dict[str, str] = {
    SUPPLY_CONTRACT: "contract value withheld",
    FACILITY_INVESTMENT: "investment value withheld",
    CASH_DIVIDEND: "dividend total withheld",
    TREASURY_ACQUISITION: "buyback value withheld",
    TREASURY_DISPOSAL: "disposal value withheld",
    DERIVATIVES_LOSS: "loss amount withheld",
}

#: How a headline names a counterparty the filing withheld — filed as
#: "-", or as a sentence saying the name will be disclosed later.
UNDISCLOSED_COUNTERPARTY = "an undisclosed counterparty"


def structured_headline(
    company: str,
    facts: StructuredFilingFacts,
    change: DividendChange | None = None,
) -> str | None:
    """A headline built from the field table, or None when there is
    nothing in it worth putting on a card.

    A filing that withholds its figures but NAMES ITS COUNTERPARTY
    still gets one — "Hanwha Aerospace Co., Ltd. — supply contract
    with INDRA SISTEMAS S.A. (contract value withheld)". Who the
    contract is with is the news, and it is strictly more than the
    document-type card this would otherwise fall back to.

    Only four things ever reach it: the company name the registry
    already resolved, a curated English label for a statutory document
    type, a number copied from the filing, and a counterparty name that
    is either the registry's, the filing's own English, or the filing's
    Korean marked "(as filed)". No Korean prose is translated and no
    name is romanised — 투자대상 ("청주 M17 건설") is deliberately left
    out of the headline for that reason, and belongs on the card as
    filed."""
    event = EVENT_LABELS[facts.template]
    if facts.template == DERIVATIVES_LOSS and facts.non_cash:
        # The filing itself says no cash left (or that the loss is a
        # bond option's revaluation): it is not a trading loss.
        event = NON_CASH_DERIVATIVES_LOSS
    counterparty = counterparty_for_display(facts.counterparty)
    if facts.amount_won is None and facts.ratio_percent is None and counterparty is None:
        # No figures and nobody named: the field table said nothing the
        # document type has not already said. A withheld counterparty is
        # not a name, so it does not make a headline on its own.
        return None

    lead = f"{rounded_won(facts.amount_won)} {event}" if facts.amount_won is not None else event

    if counterparty is not None:
        name = counterparty.text + (AS_FILED_SUFFIX if counterparty.as_filed else "")
        lead = f"{lead} with {name}"
    elif "counterparty" in facts.withheld:
        # Curated English, never the filing's own sentence: the field
        # said only that the name is confidential.
        lead = f"{lead} with {UNDISCLOSED_COUNTERPARTY}"

    # Per-share and share-count sit next to the total rather than
    # replacing it: a dividend reader wants both the cheque and the
    # rate, and a buyback reader wants both the spend and the float.
    if facts.per_share_won is not None:
        lead = f"{lead}, {exact_won(facts.per_share_won)} per common share"
        if change is not None:
            # Named only when there is a change; an unchanged rate is
            # not news and saying "unchanged from ₩374" pads the card.
            moved = "up from" if change.direction == "up" else "down from"
            lead = f"{lead}, {moved} {exact_won(change.prior_per_share_won)}"
    elif facts.shares is not None:
        lead = f"{lead} ({facts.shares:,} shares)"

    if facts.ratio_percent is not None:
        # A growth rate reads as a change and carries its sign; a share
        # of revenue or of equity is a proportion and does not.
        if facts.template == PROVISIONAL_RESULTS:
            sign = "+" if facts.ratio_percent >= 0 else ""
            lead = f"{lead} ({sign}{facts.ratio_percent}% {facts.ratio_label})"
        else:
            lead = f"{lead} ({facts.ratio_percent}% {facts.ratio_label})"
    elif facts.amount_won is None and "amount" in facts.withheld:
        lead = f"{lead} ({_WITHHELD_NOTES[facts.template]})"

    if facts.operating_profit_won is not None:
        if facts.operating_profit_won < 0:
            # A percentage change on a loss is ambiguous without the
            # filing's own sign convention — 두산로보틱스 filed "12.2"
            # against a loss that narrowed — so the figure is named a
            # loss and the percentage is left off.
            lead = f"{lead}, {rounded_won(abs(facts.operating_profit_won))} operating loss"
        elif facts.operating_profit_yoy is not None:
            sign = "+" if facts.operating_profit_yoy >= 0 else ""
            lead = (
                f"{lead}, {rounded_won(facts.operating_profit_won)} operating profit "
                f"({sign}{facts.operating_profit_yoy}%)"
            )
        else:
            lead = f"{lead}, {rounded_won(facts.operating_profit_won)} operating profit"

    return f"{company} — {lead}"


EXACT_NOTE_LABELS: dict[str, str] = {
    SUPPLY_CONTRACT: "Contract value",
    FACILITY_INVESTMENT: "Investment",
    CASH_DIVIDEND: "Dividend total",
    TREASURY_ACQUISITION: "Buyback value",
    TREASURY_DISPOSAL: "Disposal value",
    PROVISIONAL_RESULTS: "Revenue",
    DERIVATIVES_LOSS: "Loss",
    EQUITY_ACQUISITION: "Acquisition value",
    BUSINESS_PLAN: "Planned investment",
    RESULTS_FORECAST: "Revenue forecast",
    CONTRACT_AMENDMENT: "Contract value",
}
#: The second figure some templates put in the headline.
OPERATING_PROFIT_NOTE_LABELS: dict[str, str] = {
    PROVISIONAL_RESULTS: "Operating profit",
    RESULTS_FORECAST: "Operating profit forecast",
}


def filed_figure_text(figure: FiledFigure) -> str:
    """A figure as the filing states it: its own digits, its 약 as
    "about", and the unit it was filed in. Never scaled."""
    about = "about " if figure.approximate else ""
    if figure.unit == WON_UNIT:
        return f"{about}{_WON}{figure.number}"
    return f"{about}{figure.number} ({FILED_UNIT_LABELS[figure.unit]})"


def _figure_sentence(label: str, figure: FiledFigure, won: int | None, *, with_calculation: bool = True) -> str:
    sentence = f"{label} as filed: {filed_figure_text(figure)}."
    if with_calculation and figure.unit != WON_UNIT and won is not None:
        # Ours, not the filing's: the conversion behind the headline's
        # rounded figure, labelled as such (R3, G-H2).
        about = "about " if figure.approximate else ""
        sentence = f"{sentence} {COMPUTED_FIGURE_LABEL}: {about}{exact_won(won)}."
    return sentence


def exact_figure_note(facts: StructuredFilingFacts) -> str | None:
    """The filed figures in full, for the card body
    (design/EVIDENCE_RULES.md, R3 and G-H2).

    The headline carries rounded figures because twelve digits of won
    cannot sit in one; this is the other half of that bargain. Each
    figure the headline rounds is shown here EXACTLY AS FILED: the
    filing's own digits, its 약 as "about", and the unit it was filed in
    ("1,952,532 (₩100 million units)", never a converted
    ₩195,253,200,000,000 under "as filed"). Where the unit is not won,
    the converted value follows as "Eeva's calculation". A figure no
    parser recorded as filed is left out, never reconstructed. None
    when there is nothing to show."""
    sentences: list[str] = []
    if facts.amount_won is not None and facts.amount_filed is not None:
        label = EXACT_NOTE_LABELS.get(facts.template, "Value")
        sentence = _figure_sentence(label, facts.amount_filed, facts.amount_won)
        if facts.previous_amount_filed is not None:
            sentence = (
                f"{sentence} Before the correction, as filed: "
                f"{filed_figure_text(facts.previous_amount_filed)}."
            )
        sentences.append(sentence)
    if facts.operating_profit_won is not None and facts.operating_profit_filed is not None:
        label = OPERATING_PROFIT_NOTE_LABELS.get(facts.template, "Operating profit")
        sentences.append(_figure_sentence(label, facts.operating_profit_filed, facts.operating_profit_won))
    for code, figure in facts.segments_filed:
        # The segment code is the filing's own Latin; the unit is the
        # one printed beside it.
        sentences.append(_figure_sentence(code, figure, None, with_calculation=False))
    if not sentences:
        return None
    note = " ".join(sentences)
    if facts.start_date and facts.end_date:
        note = f"{note} Term: {facts.start_date} to {facts.end_date}."
    if facts.record_date:
        note = f"{note} Record date: {facts.record_date}."
    return note


# ============================================================
# Provisional results (연결재무제표기준영업(잠정)실적)
# ============================================================
#
# THE ONE TEMPLATE THAT IS NOT LABEL:VALUE. This disclosure prints a
# TABLE — a header row of period columns, then one row per line item:
#
#   1. 연결실적내용 단위 : 백만원, %
#   구분 당기실적 전기실적 전기대비 증감율(%) 전년동기실적 전년동기대비 증감율(%)
#   매출액 당해실적 6,367,124 5,527,241 15.2 - 5,369,431 18.6 - 누계실적 17,429,200
#
# Positional reading of that row is exactly the kind of thing that
# silently returns the wrong column when a filing carries one extra
# "-" or omits a period. So this reads ONE cell: the first number in
# the 매출액 row, which is 당기실적 — revenue for the period just
# reported. The year-on-year percentage sits four columns further
# along and is deliberately NOT read; it is worth more than the
# revenue figure to a reader and is the single most likely cell to
# come back wrong, so it waits for a verified column contract rather
# than an inferred one.
#
# THE COLUMN CONTRACT IS CHECKED, NOT ASSUMED. The year-on-year
# percentage sits six tokens along the 매출액 row, and reading it by
# position alone is what returns the wrong column when a filing
# carries one extra "-". Two real filings establish the shape —
#
#   LG Innotek  6,367,124  5,527,241  15.2  -  5,369,431  18.6  -
#   SK Hynix   79,318,746 52,576,287  50.9  -  22,231,952 256.8  -
#
#   당기실적  전기실적  전기대비%  흑자적자  전년동기실적  전년동기대비%  흑자적자
#
# — and _year_on_year_percent() re-checks that exact shape on every
# filing before reading the sixth cell: three numbers, a non-number,
# two numbers, a non-number. Anything else and the percentage is
# dropped while the revenue figure, which is the first cell and needs
# no contract, is kept.
#
# THE UNIT IS READ, NOT ASSUMED. The filing declares "단위 : 백만원"
# and the cell is in millions of won. A filing that declares any other
# unit, or none, is skipped rather than scaled by a guess — a wrong
# multiplier here is a thousand-fold error in a headline.

#
# EVERY UNIT DART PRINTS, NOT ONE. The first version read 백만원 only,
# and the rest returned nothing — which the bridge then published at
# High under the generic "Earnings or Results Report" headline. Observed
# live: Samsung Electronics files in 억원 (2026-10-29) and in 조원 with
# two decimals (2026-10-08); Hanwha Aerospace and KAI in 억원. Each unit
# is matched as DART prints it after "단위 :" and the figure is scaled
# by exactly that unit. A figure that does not come out as a whole
# number of won is skipped rather than rounded.
#
# CONSOLIDATED OR NOT. The consolidated form's heading is "연결실적내용";
# 영업(잠정)실적(공정공시), the non-consolidated form, heads the same table
# "실적내용". Both end in 실적내용, which is what is required.

_RESULTS_TABLE_HEADING = "\uc2e4\uc801\ub0b4\uc6a9"   # 실적내용 (연결실적내용 too)
_RESULTS_UNIT_RE = re.compile(
    "\ub2e8\uc704\\s*:\\s*(\uc870\uc6d0|\uc5b5\uc6d0|\ubc31\ub9cc\uc6d0|\ucc9c\uc6d0|\uc6d0)"  # 단위 : 조원|억원|백만원|천원|원
)
_RESULTS_UNIT_MULTIPLIERS: dict[str, int] = {
    "\uc870\uc6d0": 1_000_000_000_000,   # 조원
    "\uc5b5\uc6d0": 100_000_000,         # 억원
    "\ubc31\ub9cc\uc6d0": 1_000_000,     # 백만원
    "\ucc9c\uc6d0": 1_000,               # 천원
    "\uc6d0": 1,                         # 원
}
_RESULTS_REVENUE_ROW = "매출액"                          # 매출액
_RESULTS_THIS_PERIOD = "당해실적"                    # 당해실적
_RESULTS_OPERATING_ROW = "\uc601\uc5c5\uc774\uc775"   # 영업이익


def _scaled_won(token: str, multiplier: int) -> int | None:
    """A table cell in won, or None when it is not a number or does not
    scale to a whole number of won."""
    value = _as_decimal(token)
    if value is None:
        return None
    won = value * multiplier
    if won != won.to_integral_value():
        return None
    return int(won)


def parse_provisional_results(excerpt: str | None) -> StructuredFilingFacts | None:
    """Revenue for the period just reported, or None.

    Every guard below has to hold: the table heading, the declared
    unit, the revenue row, its 당해실적 marker, and a number straight
    after it. Any one missing and this returns None rather than
    reading a neighbouring cell."""
    text = _normalise(excerpt or "")
    if not text or is_amendment_body(text):
        return None
    heading = text.find(_RESULTS_TABLE_HEADING)
    if heading < 0:
        return None
    # The unit declared for THIS table: the first after its heading.
    unit = _RESULTS_UNIT_RE.search(text, heading)
    if unit is None:
        return None
    multiplier = _RESULTS_UNIT_MULTIPLIERS[unit.group(1)]

    row = text.find(_RESULTS_REVENUE_ROW, unit.end())
    if row < 0:
        return None
    marker = text.find(_RESULTS_THIS_PERIOD, row)
    if marker < 0:
        return None
    token = _first_numeric_token(text[marker + len(_RESULTS_THIS_PERIOD):])
    if token is None or token in _WITHHELD_VALUES:
        return None
    revenue = _scaled_won(token, multiplier)
    if revenue is None:
        return None

    operating, operating_yoy, operating_token = _operating_profit(text, multiplier, start=row)
    filed_unit = unit.group(1)
    return StructuredFilingFacts(
        template=PROVISIONAL_RESULTS,
        amount_won=revenue,
        amount_filed=FiledFigure(token, filed_unit),
        ratio_percent=_year_on_year_percent(text[marker + len(_RESULTS_THIS_PERIOD):]),
        operating_profit_won=operating,
        operating_profit_filed=FiledFigure(operating_token, filed_unit) if operating_token else None,
        operating_profit_yoy=operating_yoy,
    )


def _operating_profit(
    text: str, multiplier: int, start: int = 0,
) -> tuple[int | None, Decimal | None, str | None]:
    """The 영업이익 row, read with the same contract as the revenue
    row. (None, None) when the row is absent or truncated — the
    excerpt is capped and this row sits below the revenue one, so it
    is the first thing a cap removes. Revenue is never affected by
    this returning nothing.

    The figure is signed: 두산로보틱스 filed -13,404 for the quarter,
    which is an operating LOSS, and dropping the sign would turn it
    into a profit. The third value is the cell exactly as filed."""
    row = text.find(_RESULTS_OPERATING_ROW, start)
    if row < 0:
        return None, None, None
    marker = text.find(_RESULTS_THIS_PERIOD, row)
    if marker < 0:
        return None, None, None
    rest = text[marker + len(_RESULTS_THIS_PERIOD):]
    token = _first_numeric_token(rest)
    if token is None or token in _WITHHELD_VALUES:
        return None, None, None
    won = _scaled_won(token, multiplier)
    if won is None:
        return None, None, None
    return won, _year_on_year_percent(rest), token


#: this | prior quarter | QoQ% | swing flag | year-ago | YoY% | swing flag
_RESULTS_ROW_SHAPE: tuple[bool, ...] = (True, True, True, False, True, True, False)
_YEAR_ON_YEAR_COLUMN = 5


def _year_on_year_percent(row: str) -> Decimal | None:
    """The 전년동기대비 증감율 cell, or None when the row does not have
    the exact shape the contract above describes.

    Dropping the percentage costs a reader some context. Reading the
    wrong cell tells them a company grew 50.9% when it grew 256.8%,
    which is worse than saying nothing."""
    tokens = row.split()[: len(_RESULTS_ROW_SHAPE)]
    if len(tokens) < len(_RESULTS_ROW_SHAPE):
        return None
    for token, should_be_numeric in zip(tokens, _RESULTS_ROW_SHAPE):
        if bool(_NUMBER_RE.match(token)) is not should_be_numeric:
            return None
    return _as_decimal(tokens[_YEAR_ON_YEAR_COLUMN])


# ============================================================
# A dividend against the issuer's last one
# ============================================================
#
# A dividend filing states this quarter's rate and nothing else, so a
# field table cannot tell a routine payout from Samsung's ₩4,601 a
# share against its own ₩374 the quarter before. That comparison needs
# the issuer's PREVIOUS filing, which the store has — so it is a
# lookup, not an inference, and it stays pure here: the caller supplies
# the history, this module only reads it.
#
# ORDER BY RECORD DATE, NOT FILING DATE. rcept_dt is not stored in one
# format — the same store holds "2026-10-29" and "20260730" — and
# those two sort the wrong way round as plain strings, because "-" is
# below "0" in ASCII. Samsung's October filing would then look older
# than its July one and the comparison would run backwards. 배당기준일
# is consistently ISO and is the economically right key anyway: it is
# the period the dividend is for, not the day the form was lodged.
# _period_key() normalises either shape to digits as a last resort.
#
# "THE FIRST INCREASE OR CUT VERSUS THE SAME PERIOD LAST YEAR" IS NOT
# IMPLEMENTED. Every DART filing in the store falls between 2026-07
# and 2026-10; there is no same period last year to compare against,
# so the rule could only ever be written and never exercised. It
# belongs here once the store spans a year.

#: A dividend at or above twice the issuer's last one — or at or below
#: half of it — is a change a reader should be told about rather than
#: a quarterly rate. Samsung filed 12.3x its own previous rate and SK
#: Hynix 53.3x; nothing in this corpus sits near the boundary.
DIVIDEND_CHANGE_MULTIPLE = 2


@dataclass(frozen=True)
class PriorDividend:
    """What the issuer paid last time, as filed."""

    per_share_won: int
    period: str


@dataclass(frozen=True)
class DividendChange:
    """`is_material` is the tier test; `prior_per_share_won` is what
    the headline says it rose or fell from."""

    prior_per_share_won: int
    direction: str
    is_material: bool


def _period_key(value: str | None) -> str:
    """Digits only, so "2026-10-29" and "20261029" compare equal and
    both sort above "20260730"."""
    return "".join(ch for ch in (value or "") if ch.isdigit())


def build_dividend_history(
    entries: Iterable[tuple[str, str, int]],
) -> dict[str, list[tuple[str, int]]]:
    """corp_code -> [(period key, per-share), ...] oldest first.

    `entries` is (corp_code, period, per_share_won) for every dividend
    filing the caller can see — the WHOLE store, not a recent window,
    or the previous filing is exactly the one that gets left out."""
    history: dict[str, list[tuple[str, int]]] = {}
    for corp_code, period, per_share in entries:
        key = _period_key(period)
        if not corp_code or not key or per_share is None:
            continue
        history.setdefault(corp_code, []).append((key, per_share))
    for rows in history.values():
        rows.sort()
    return history


def prior_dividend(
    history: dict[str, list[tuple[str, int]]] | None,
    corp_code: str | None,
    period: str | None,
) -> PriorDividend | None:
    """The issuer's most recent dividend STRICTLY BEFORE this one, or
    None when this is the first the store has seen."""
    rows = (history or {}).get(corp_code or "")
    key = _period_key(period)
    if not rows or not key:
        return None
    earlier = [row for row in rows if row[0] < key]
    if not earlier:
        return None
    previous_period, per_share = earlier[-1]
    return PriorDividend(per_share_won=per_share, period=previous_period)


def dividend_change(
    facts: StructuredFilingFacts, prior: PriorDividend | None,
) -> DividendChange | None:
    """How this dividend compares with the issuer's last one, or None
    when either rate is missing or there is nothing to compare to."""
    if facts.template != CASH_DIVIDEND or prior is None:
        return None
    current = facts.per_share_won
    if current is None or current <= 0 or prior.per_share_won <= 0:
        return None
    if current == prior.per_share_won:
        return None
    direction = "up" if current > prior.per_share_won else "down"
    material = (
        current >= prior.per_share_won * DIVIDEND_CHANGE_MULTIPLE
        or current * DIVIDEND_CHANGE_MULTIPLE <= prior.per_share_won
    )
    return DividendChange(
        prior_per_share_won=prior.per_share_won,
        direction=direction,
        is_material=material,
    )

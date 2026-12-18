"""Filing event category -> Signals materiality tier.

Pure: one dict, two lookups, no I/O. Kept apart from the adapters so
the question "what tier does this filing get" has exactly one answer in
exactly one place, readable without tracing three source-specific
modules.

WHY A FILING GETS A TIER AT ALL. News items earn a tier from their text
through the gates in materiality_classification.py. A filing cannot and
should not: its materiality comes from WHAT IT IS. An 8-K Item 5.02 is
a change of executive officer whether or not the headline says so, and
the headline is usually just a form name. So the statutory document
type is the classification, and the mapping below is the whole of it.

HIGH IS FOR A COMPLETED, NAMED EVENT. Watchlist is for the routine, the
preliminary and the amended. An amendment is always Watchlist on its
own: in Korean and Japanese practice an amended major-decision filing
is often where the real numbers finally land, but it is equally often a
typo fix, and the document type alone cannot tell those apart. Only an
observed change to amounts, prices or key terms lifts one — see
amendment_changes_material_terms().

NOTHING HERE INFERS. A category with no entry below is not guessed at;
tier_for_filing_category() returns None and the caller does not publish
it. Adding a document type is a deliberate edit to this file."""
from __future__ import annotations

import re
from decimal import Decimal

from src.data_access.daily_news.dart_structured_fields import (
    BUSINESS_PLAN,
    CASH_DIVIDEND,
    CONTRACT_AMENDMENT,
    DERIVATIVES_LOSS,
    EQUITY_ACQUISITION,
    FACILITY_INVESTMENT,
    DividendChange,
    PROVISIONAL_RESULTS,
    RESULTS_FORECAST,
    SUPPLY_CONTRACT,
    TREASURY_ACQUISITION,
    TREASURY_DISPOSAL,
    StructuredFilingFacts,
)
from src.data_access.daily_news.dart_event_fields import IN_GROUP_RELATIONSHIPS, counterparty_names_filer
from src.data_access.daily_news.materiality_classification import (
    states_ceo_or_cfo_change,
    states_company_president_change,
)
from src.models.daily_news_models import NewsMaterialityTier

#: Category -> tier. Source-system-agnostic on purpose: EDGAR, DART and
#: EDINET all resolve to category strings first, and a governance
#: change is a governance change in three jurisdictions.
FILING_CATEGORY_TIERS: dict[str, NewsMaterialityTier] = {
    # --- SEC EDGAR (edgar_rules.EIGHT_K_ITEM_CATEGORIES / FORM_TYPE_CATEGORIES)
    "governance_or_management_change": NewsMaterialityTier.HIGH_SIGNAL,   # 8-K 5.02
    "material_agreement": NewsMaterialityTier.HIGH_SIGNAL,                # 8-K 1.01
    "earnings_or_results": NewsMaterialityTier.HIGH_SIGNAL,               # 8-K 2.02, 10-K, 10-Q, 20-F
    "acquisition_or_disposition": NewsMaterialityTier.HIGH_SIGNAL,        # 8-K 2.01
    "financing_or_debt": NewsMaterialityTier.HIGH_SIGNAL,                 # 8-K 2.03
    # 8-K 3.02. Early rather than High: the filing reports that shares
    # were issued, not what they were issued for. Dilution and a
    # stock-funded acquisition look identical here, and only one of
    # those belongs at the top of the feed.
    "unregistered_equity_sale": NewsMaterialityTier.WATCHLIST,

    # --- OpenDART (dart_rules.KOREAN_KEYWORD_LEXICON)
    "earnings": NewsMaterialityTier.HIGH_SIGNAL,
    "guidance": NewsMaterialityTier.HIGH_SIGNAL,
    "supply_or_sales_contract": NewsMaterialityTier.HIGH_SIGNAL,
    "equity_or_jv_investment": NewsMaterialityTier.HIGH_SIGNAL,
    "capex_or_facility_investment": NewsMaterialityTier.HIGH_SIGNAL,
    "financing": NewsMaterialityTier.HIGH_SIGNAL,
    "risk_disclosure": NewsMaterialityTier.HIGH_SIGNAL,
    # v2 lexicon (2026-12-15). The 90-day backtest of the 44
    # Korea-expansion issuers put 121 filings at High; 51 of them were
    # these four document types riding on `earnings` and `financing`.
    # A quarterly or semi-annual report is routine and expected; the
    # annual 사업보고서 stays High under `earnings`.
    "interim_report": NewsMaterialityTier.WATCHLIST,
    # A notice of WHEN results will be announced. The results
    # themselves (잠정실적) are a separate filing and stay High.
    "results_date_notice": NewsMaterialityTier.BACKGROUND,
    # How an offering was placed, after the fact; the offering itself
    # was decided, and tiered, earlier.
    "securities_issuance_report": NewsMaterialityTier.BACKGROUND,
    # Debt raising is routine for an industrial issuer; an EQUITY
    # registration (증권신고서(지분증권)) stays High under `financing`.
    "debt_securities_registration": NewsMaterialityTier.WATCHLIST,
    # A bonus issue moves no money. 유무상증자 (with a rights issue)
    # stays `financing`.
    "bonus_issue": NewsMaterialityTier.WATCHLIST,
    # 연결재무제표기준영업실적등에대한전망(공정공시): an issuer's own
    # forecast, not results (Korea batch 2, 2026-12-16). Early, with
    # its figures (dart_event_fields) or without them.
    "results_forecast": NewsMaterialityTier.WATCHLIST,

    # --- EDINET (edinet_rules.DEFAULT_CODE_CATEGORY_MAP), tiers as
    #     approved 2026-11-24 after the triplet verification pass.
    "extraordinary_report": NewsMaterialityTier.HIGH_SIGNAL,              # 臨時報告書
    "annual_securities_report": NewsMaterialityTier.HIGH_SIGNAL,          # 有価証券報告書
    "semi_annual_report": NewsMaterialityTier.HIGH_SIGNAL,                # 半期報告書
    "securities_registration": NewsMaterialityTier.HIGH_SIGNAL,           # 有価証券届出書
    "ipo_registration": NewsMaterialityTier.HIGH_SIGNAL,                  # 有価証券届出書（新規公開時）
    "share_buyback_status": NewsMaterialityTier.WATCHLIST,                # routine, monthly
    "shelf_registration": NewsMaterialityTier.WATCHLIST,                  # 発行登録書 — capacity, not an issue
    "shelf_registration_supplement": NewsMaterialityTier.WATCHLIST,       # 発行登録追補書類
    "parent_company_status": NewsMaterialityTier.WATCHLIST,               # 親会社等状況報告書
}

#: Every amended_* category resolves here, so adding an amendment type
#: to the EDINET map needs no edit at all — and cannot accidentally be
#: given High by omission, which is the direction that matters.
_AMENDMENT_PREFIX = "amended_"
_AMENDMENT_TIER = NewsMaterialityTier.WATCHLIST

#: Korean amendment marker. DART prefixes an amended filing's report
#: name with this, and the base title that follows is the original
#: document's.
DART_AMENDMENT_MARKER = "[기재정정]"

#: DART categories whose published headline or tier is read from the
#: filing's own document: the field table (dart_structured_fields:
#: supply contract, facility investment, provisional results, cash
#: dividend under `financing`, treasury acquisition/disposal) or the
#: deletion-only headline span (equity investments). Published before
#: the document is read, such a filing gets the generic fallback
#: headline, and because stories are insert-only it keeps it. So the
#: projection holds these until the document has been read (filing_
#: signal_bridge.document_hold_decision), and the DART pipeline reads
#: their documents first (radar_pipeline).
DART_DOCUMENT_DEPENDENT_CATEGORIES: frozenset[str] = frozenset({
    "supply_or_sales_contract",
    "capex_or_facility_investment",
    "earnings",
    "financing",
    "treasury_stock_activity",
    "equity_or_jv_investment",
    # 장래사업ㆍ경영계획: its amount is read from the document
    # (dart_event_fields), 2026-12-16.
    "guidance",
})

#: DART report names whose card is only worth High WITH the filing's own
#: figures (Korea batch 2, 2026-12-16). Compared with whitespace removed.
#:   (잠정)실적   provisional results, consolidated or not:
#:               연결재무제표기준영업(잠정)실적(공정공시), 영업(잠정)실적(공정공시)
#:   영업실적등에대한전망   the issuer's own forecast
#:   파생상품거래손실       a derivatives trading loss
#: The annual 사업보고서 is not here: it is the full report, High as a
#: document type, and carries no field table to read.
DART_FIGURES_REQUIRED_TITLE_MARKERS: tuple[str, ...] = (
    "(\uc7a0\uc815)\uc2e4\uc801",                              # (잠정)실적
    "\uc601\uc5c5\uc2e4\uc801\ub4f1\uc5d0\ub300\ud55c\uc804\ub9dd",  # 영업실적등에대한전망
    "\ud30c\uc0dd\uc0c1\ud488\uac70\ub798\uc190\uc2e4",          # 파생상품거래손실
)


def dart_title_requires_figures(report_nm: str) -> bool:
    compact = "".join((report_nm or "").split())
    return any(marker in compact for marker in DART_FIGURES_REQUIRED_TITLE_MARKERS)


def tier_with_figures_invariant(
    tier: NewsMaterialityTier | None, *, headline_has_figures: bool,
) -> NewsMaterialityTier | None:
    """The one rule over every DART category: a story is High only if
    its headline carries figures read from the filing.

    A card that can only show the document type — "Earnings or Results
    Report — 영업(잠정)실적(공정공시)", "Risk or Incident Disclosure —
    중대재해발생" — tells a reader nothing a High card promises, however
    material the document type usually is. Korea batch 2's backtests
    found such cards at High in category after category (results,
    forecasts, a derivatives loss, equity acquisitions, a business plan);
    patching each category's tier missed the next. This replaces the
    per-category `tier_without_figures` of 2026-12-16.

    Early, not held. Filings whose headline is read from the document are
    already held until it is read (filing_signal_bridge.document_hold_
    decision). This is what happens once the document is read and yields
    no figure, or never arrives: holding longer would hide a real filing
    indefinitely, and stories are insert-only, so it is shown below High
    under its document type. Only ever lowers."""
    if tier is None or headline_has_figures:
        return tier
    return _at_most(tier, NewsMaterialityTier.WATCHLIST)


#: A parent company's filing about a subsidiary's own event. DART
#: suffixes the report name with one of these (spacing varies between
#: filers: "(자회사의 주요경영사항)", "(종속회사의주요경영사항)"), so
#: they are compared with whitespace removed.
DART_SUBSIDIARY_MARKERS: tuple[str, ...] = (
    "(자회사의주요경영사항)",
    "(종속회사의주요경영사항)",
)
SUBSIDIARY_CARD_LABEL = "Subsidiary"
_SUBSIDIARY_TIER = NewsMaterialityTier.WATCHLIST

#: Lowest first. Used only to say "never above": an amendment or a
#: subsidiary copy is Early at most, and no higher than the document
#: type it is a copy or correction of.
_TIER_RANK: dict[NewsMaterialityTier, int] = {
    NewsMaterialityTier.BACKGROUND: 0,
    NewsMaterialityTier.WATCHLIST: 1,
    NewsMaterialityTier.HIGH_SIGNAL: 2,
}


def _at_most(tier: NewsMaterialityTier, ceiling: NewsMaterialityTier | None) -> NewsMaterialityTier:
    if ceiling is None or _TIER_RANK[tier] <= _TIER_RANK[ceiling]:
        return tier
    return ceiling


def tier_at_most(tier: NewsMaterialityTier, ceiling: NewsMaterialityTier | None) -> NewsMaterialityTier:
    """`tier`, lowered to `ceiling` when above it. Never raises a tier."""
    return _at_most(tier, ceiling)


def is_dart_subsidiary_filing(report_nm: str) -> bool:
    """True for a parent's report of a subsidiary's event, read from
    the report name DART itself assigns."""
    compact = "".join((report_nm or "").split())
    return any(marker in compact for marker in DART_SUBSIDIARY_MARKERS)


def tier_for_subsidiary_filing(category: str) -> NewsMaterialityTier:
    """Early, whatever the event: the parent is relaying something that
    happened one level down, and when the subsidiary is itself tracked
    its own filing is the primary source (see the bridge's duplicate
    check). Never above the event's own document-type tier, so a
    subsidiary's results-date notice stays Background."""
    return _at_most(_SUBSIDIARY_TIER, FILING_CATEGORY_TIERS.get(base_category_of(category)))


#: A card label, not a tier input. "IPO" is shown because an IPO
#: registration reads oddly next to ordinary offerings otherwise.
CATEGORY_CARD_LABELS: dict[str, str] = {
    "ipo_registration": "IPO",
    "unregistered_equity_sale": "Financing",
    "share_buyback_status": "Routine",
    "shelf_registration": "Financing",
    "shelf_registration_supplement": "Financing",
    "parent_company_status": "Routine",
    "results_forecast": "Forecast",
}
AMENDMENT_CARD_LABEL = "Amendment"


def is_amendment_category(category: str) -> bool:
    return (category or "").startswith(_AMENDMENT_PREFIX)


def base_category_of(category: str) -> str:
    """The document type an amendment amends. "amended_semi_annual_report"
    -> "semi_annual_report". Returns the input unchanged when it is not
    an amendment."""
    if not is_amendment_category(category):
        return category
    return category[len(_AMENDMENT_PREFIX):]


# --- EDGAR 8-K Item 5.02 (2026-12-18) ---------------------------------
# High only for a change of CEO or CFO, the issuer-lane rule of PR 173
# (materiality_classification._ceo_cfo_change_hit). Production's 7-day
# High list held "Maya Bernal notified AST SpaceMobile, Inc. of her
# resignation as Chief Accounting Officer", a board seat at KLA and
# Corning, an incentive plan at Skyworks: every Item 5.02 was High by
# document type alone. Read from the filing's dated event sentence
# only (filing_event_headline.edgar_event_sentence), never the whole
# excerpt: KLA's next sentence says the new director "served as Chief
# Financial Officer ... at Broadcom", which is her past job elsewhere.
#   - a CEO/CFO change stated in that sentence: High ("President and
#     Chief Executive Officer" is a CEO change);
#   - the registrant's own President appointed or departing, with no
#     CEO title: Early (2026-12-18, product owner's rule: material, but
#     not a CEO change). "Mark Papermaster has been appointed as
#     President of AMD". A Vice President, or the President of a
#     division, segment, region or subsidiary, is another officer;
#   - any other officer, a director, a compensation arrangement: Background;
#   - no dated event sentence in the excerpt (only the statutory item
#     heading was captured): Early. The filing says a 5.02 event
#     happened and not whose, so it is neither asserted High nor
#     called routine.
EDGAR_GOVERNANCE_CATEGORY = "governance_or_management_change"
GOVERNANCE_CEO_CFO_CHANGE = "ceo_or_cfo_change"
GOVERNANCE_PRESIDENT_CHANGE = "company_president_change"
GOVERNANCE_OTHER_CHANGE = "not_ceo_or_cfo_change"
GOVERNANCE_EVENT_NOT_STATED = "event_sentence_not_in_excerpt"


def tier_for_edgar_governance(
    event_sentence: str | None, registrant_names: tuple[str, ...] = (),
) -> tuple[NewsMaterialityTier, str]:
    """(tier ceiling, reason) for an EDGAR 8-K Item 5.02 filing, from
    its dated event sentence (None or empty when the excerpt has none).
    `registrant_names` are the filer's own names, used to tell its
    President from a division's. The caller lowers the document-type
    tier to it. Pure."""
    if not (event_sentence or "").strip():
        return NewsMaterialityTier.WATCHLIST, GOVERNANCE_EVENT_NOT_STATED
    if states_ceo_or_cfo_change(event_sentence, bare_president_is_ceo=False):
        return NewsMaterialityTier.HIGH_SIGNAL, GOVERNANCE_CEO_CFO_CHANGE
    if states_company_president_change(event_sentence, registrant_names):
        return NewsMaterialityTier.WATCHLIST, GOVERNANCE_PRESIDENT_CHANGE
    return NewsMaterialityTier.BACKGROUND, GOVERNANCE_OTHER_CHANGE


def tier_for_filing_category(category: str) -> NewsMaterialityTier | None:
    """None for an unmapped category — never a guess, and never a
    default of High. The caller must not publish what this cannot
    place."""
    if not category:
        return None
    if is_amendment_category(category):
        # Known base type or not, an amendment is Watchlist. An
        # amendment of something we cannot place is still an amendment.
        return _AMENDMENT_TIER
    return FILING_CATEGORY_TIERS.get(category)


#: Terms whose presence in an amended filing's own title indicates the
#: amendment restates figures rather than correcting a clerical error.
#: Deliberately narrow: a false positive promotes a typo fix to the top
#: of the feed, which is exactly the noise this work exists to remove.
_MATERIAL_AMENDMENT_TERMS: tuple[re.Pattern[str], ...] = (
    # Korean: 정정 (correction) of 금액 (amount), 단가 (unit price),
    # 계약금액 (contract amount), 조건 (terms), 규모 (scale).
    re.compile(r"(금액|단가|계약금액|조건|규모|수량|기간)", re.IGNORECASE),
    # Japanese: 金額 (amount), 価格 (price), 条件 (terms), 数量 (quantity).
    re.compile(r"(金額|価格|条件|数量|取得価額)", re.IGNORECASE),
    # English, for an EDGAR amendment or a translated title.
    re.compile(r"\b(amount|price|pricing|consideration|terms|quantity|volume|value)\b", re.IGNORECASE),
)


def amendment_changes_material_terms(title: str, *, previous_title: str | None = None) -> bool:
    """Whether an amendment restates amounts, prices or key terms, and
    so earns its base document's tier instead of Watchlist.

    Evidence-based and deliberately conservative. The only evidence
    available at this layer is the filing's own title, so this looks
    for the vocabulary a restatement uses. When `previous_title` is
    supplied and the two titles are identical once the amendment marker
    is removed, the amendment changed nothing in the title and is
    treated as clerical regardless of vocabulary — a title that says
    "amount" because the ORIGINAL said "amount" is not evidence of a
    change.

    Returns False for anything it cannot establish. A wrongly-demoted
    amendment sits in Watchlist, fully visible; a wrongly-promoted one
    puts a typo fix at the top of the feed."""
    text = (title or "").strip()
    if not text:
        return False
    if previous_title is not None:
        stripped = text.replace(DART_AMENDMENT_MARKER, "").strip()
        if stripped and stripped == (previous_title or "").strip():
            return False
    return any(pattern.search(text) for pattern in _MATERIAL_AMENDMENT_TERMS)


def tier_for_amendment(category: str, title: str, *, previous_title: str | None = None) -> NewsMaterialityTier:
    """Watchlist, unless the title shows a change to amounts, prices or
    key terms — in which case the base document's own tier applies."""
    base_tier = FILING_CATEGORY_TIERS.get(base_category_of(category))
    if not amendment_changes_material_terms(title, previous_title=previous_title):
        # Never above the document it amends: an amended results-date
        # notice is Background like the notice. No EDGAR or EDINET base
        # category is Background, so this changes nothing there.
        return _at_most(_AMENDMENT_TIER, base_tier)
    return base_tier or _AMENDMENT_TIER


# ============================================================
# Tiers a filing's own numbers decide
# ============================================================
#
# The table above answers "what tier does this DOCUMENT TYPE get",
# which is the right question for a filing whose materiality comes
# from what it is. Four Korean disclosure types are different: a
# treasury-share decision is routine at ₩1bn and front-page at ₩15tn,
# and the document type is identical either way. Where the filing
# states the size, the size decides.
#
# This runs BEFORE the document-type table and overrides it, and only
# for the templates named below. A facility investment keeps its
# category tier. A supply contract keeps it too, except under the
# reviewed ₩5bn floor (Korea batch 2, 2026-12-16), and a derivatives
# loss is tiered on its share of equity against KRX's own line.

#: "A meaningful amount". One trillion won is roughly where a Korean
#: large-cap's treasury action stops being housekeeping: Samsung's
#: ₩15.0tn buyback and SK Hynix's ₩40.0tn clear it, Hanwha
#: Aerospace's ₩149.6bn does not.
LARGE_TREASURY_ACTION_WON = 1_000_000_000_000

#: A supply contract below this is Early whatever its share of revenue
#: (Korea batch 2, 2026-12-16): Contec's ₩4.5bn, Openedges' ₩2.3bn and
#: ROBOTIS' ₩4.0bn were High on share of revenue alone, which for a
#: small issuer is a large share of a small number.
SUPPLY_CONTRACT_HIGH_FLOOR_WON = 5_000_000_000

#: A derivatives loss at or above this share of equity is High; below it
#: Early. Tied to KRX's own line: the KOSPI disclosure rules
#: (유가증권시장 공시규정) require this filing at 5% of equity, or 2.5%
#: for a large corporation (대규모법인). A large corporation's loss
#: between 2.5% and 5% is filed early because of its size, not because
#: the loss crosses the market's ordinary line: SK Hynix's 2026-08-14
#: ₩4.0tn was 3.3% of equity, an accounting loss with no cash outflow.
#: The ratio is the filing's own 자기자본대비(%), never computed.
DERIVATIVES_LOSS_HIGH_PERCENT_OF_EQUITY = Decimal("5")

#: Deliberately absent: "≥1% of shares outstanding", which the brief
#: also offered. A Korean treasury filing does NOT state the action as
#: a percentage of shares outstanding. It states EXISTING treasury
#: holdings as a percentage ("취득 전 자기주식 보유현황 ... 비율(%)
#: 1.4"), which is a different number about a different quantity.
#: Shares outstanding could be back-computed from that pair, but 1.4%
#: carries two significant figures, so the result would be ±3% — and
#: Samsung's buyback lands at 0.93% of the implied total, right on the
#: threshold where that error decides the tier. The amount test is
#: exact; the ratio test would be a coin flip dressed as arithmetic.


def tier_for_structured_facts(
    facts: StructuredFilingFacts | None,
    dividend_change: DividendChange | None = None,
    filer_korean_name: str | None = None,
) -> NewsMaterialityTier | None:
    """The tier this filing's own figures justify, or None to leave
    the document-type table in charge.

    None rather than a default for the two templates not covered, and
    None whenever the figure the rule needs was withheld — a rule that
    cannot be evaluated must not quietly pick a side."""
    if facts is None or facts.template == FACILITY_INVESTMENT:
        return None

    if facts.template == SUPPLY_CONTRACT:
        # Only the floor: at or above it, the document type decides as
        # before. A withheld value cannot be measured, so it does not
        # pick a side either.
        if facts.amount_won is not None and facts.amount_won < SUPPLY_CONTRACT_HIGH_FLOOR_WON:
            return NewsMaterialityTier.WATCHLIST
        return None

    if facts.template == DERIVATIVES_LOSS:
        # Only a real trading loss at or above KRX's line is High. A
        # non-cash loss (a bond option revalued, or the filing saying no
        # cash left) is an accounting entry: Early at any size. So is a
        # loss whose cause the excerpt does not reach, or whose share of
        # equity was not read: what it was cannot be tested.
        if facts.non_cash or not facts.cause_visible or facts.ratio_percent is None:
            return NewsMaterialityTier.WATCHLIST
        if facts.ratio_percent >= DERIVATIVES_LOSS_HIGH_PERCENT_OF_EQUITY:
            return NewsMaterialityTier.HIGH_SIGNAL
        return NewsMaterialityTier.WATCHLIST

    if facts.template == EQUITY_ACQUISITION:
        # Money moving inside the issuer's own group — a subsidiary's
        # capital call, a stake raised in an affiliate — is Early. Any
        # other target keeps the document type's tier. In the group: the
        # filing's 회사와 관계 says so, or the target's name, as filed,
        # contains the filer's own Korean name (2026-12-18).
        if facts.relationship in IN_GROUP_RELATIONSHIPS or counterparty_names_filer(
            facts.counterparty, filer_korean_name,
        ):
            return NewsMaterialityTier.WATCHLIST
        return None

    if facts.template == RESULTS_FORECAST:
        # Guidance, not results: Early with or without figures.
        return NewsMaterialityTier.WATCHLIST

    if facts.template == BUSINESS_PLAN:
        # With its amount read, a plan keeps the document type's tier,
        # as a facility investment does. Without one there are no facts.
        return None

    if facts.template == CONTRACT_AMENDMENT:
        return NewsMaterialityTier.WATCHLIST

    if facts.template == PROVISIONAL_RESULTS:
        return NewsMaterialityTier.HIGH_SIGNAL

    if facts.template == CASH_DIVIDEND:
        # Early by default. High when the filing says it is special —
        # which nothing in this corpus does — or when it is at least
        # twice, or at most half, the issuer's previous rate. That
        # second test is what catches Samsung's ₩4,601 against its own
        # ₩374: the filing itself still calls it 분기배당, so only the
        # comparison can tell the two apart.
        material_change = dividend_change is not None and dividend_change.is_material
        return (
            NewsMaterialityTier.HIGH_SIGNAL
            if facts.is_special_dividend or material_change
            else NewsMaterialityTier.WATCHLIST
        )

    if facts.template in (TREASURY_ACQUISITION, TREASURY_DISPOSAL):
        if facts.amount_won is None:
            return None
        large = facts.amount_won >= LARGE_TREASURY_ACTION_WON
        if facts.template == TREASURY_ACQUISITION:
            return NewsMaterialityTier.HIGH_SIGNAL if large else NewsMaterialityTier.WATCHLIST
        # A disposal is the issuer selling its own shares back into
        # the market. Routine at any ordinary size, which is why it
        # starts at Background rather than Early.
        return NewsMaterialityTier.WATCHLIST if large else NewsMaterialityTier.BACKGROUND

    return None

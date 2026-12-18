"""What a Japanese (EDINET) filing says, read from its own text.

Pure: no I/O. The EDINET twin of dart_event_fields /
dart_structured_fields, for the three things an EDINET card needs and
the document type alone cannot give (2026-12-18):

* the EVENT an extraordinary report (臨時報告書) reports. Every
  extraordinary report states, in its 提出理由 (reason for submission),
  the clause of the Cabinet Office Ordinance it is filed under —
  "企業内容等の開示に関する内閣府令第19条第２項第４号". The clause IS the
  event: 第4号 is a change of major shareholder, 第9号 a change of
  representative director. ORDINANCE_CLAUSES maps each clause to a
  reviewed English label and a tier;
* the PERIOD of a periodic report, from EDINET's own document title
  ("有価証券報告書－第79期(2025/10/01－2026/09/30)" -> FY ending 2026-09);
* FIGURES, only where a field of the filing can be parsed whole: the
  major shareholder's voting-rights ratio before and after, the shares
  and total of a restricted-stock disposal, a loss or impairment amount
  under 第12号/第19号, a shelf registration's planned issue amount.

THE CLAUSE TABLE IS BUILT FROM THE ORDINANCE TEXT, NOT FROM MEMORY.
Source: 企業内容等の開示に関する内閣府令 (昭和四十八年大蔵省令第五号),
第十九条第二項各号, e-Gov 法令検索, law ID 348M50000040005, revision
348M50000040005_20261005_508M60000002079 (in force 2026-10-05), read on
2026-12-18 from https://laws.e-gov.go.jp/api/2/law_data/348M50000040005.
The official text of every item is kept in
tests/fixtures/edinet_ordinance_article19_paragraph2.json, and
tests/test_edinet_event_fields.py checks each label below against a
phrase of its item's own text, so a mislabelled clause fails a test.
(第十九条第一項 says only that the cases are "次項各号に掲げる場合",
which is why a report citing "第19条第1項及び第2項第1号" is item 1.)

TIERS (design/DECISIONS.md, 2026-12-18). The document type never makes
High on its own: an extraordinary report is High only when its clause
is a material event the ordinance itself sizes or names — a change of
representative director, of parent company, specified subsidiary or
major shareholder, an acquisition of a subsidiary, a merger, split,
share exchange or business transfer, a squeeze-out, a bankruptcy, a
disaster or lawsuit above the ordinance's own thresholds — and, for the
"significant impact" clauses (第12号, 第19号), only with a loss or
impairment figure parsed from the filing. Routine clauses (stock
compensation, AGM voting results) are Background. A clause this table
does not hold, or a report whose clause cannot be read, is Background:
there is no parsed event.

NOTHING HERE TRANSLATES. A name reaches a headline only when the filing
itself prints it in Latin letters (the major shareholder's
"（Effissimo Capital Management Pte. Ltd.）", the acquired company's
"商号 Aras Corporation"); Japanese text never does.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from src.models.daily_news_models import NewsMaterialityTier

ORDINANCE_SOURCE = (
    "企業内容等の開示に関する内閣府令 第十九条第二項, e-Gov 法令検索 "
    "law ID 348M50000040005, revision 348M50000040005_20261005_508M60000002079"
)

HIGH = NewsMaterialityTier.HIGH_SIGNAL
EARLY = NewsMaterialityTier.WATCHLIST
BACKGROUND = NewsMaterialityTier.BACKGROUND


@dataclass(frozen=True)
class OrdinanceClause:
    """One item of 第十九条第二項. `key` is the item number, "4" or
    "16-2" for 第十六号の二. `ordinance_phrase` is a phrase copied from
    the item's official text — the test that keeps `label` honest.
    `high_needs_loss_figure`: High only with a parsed loss or impairment
    figure (第12号/第19号, whose events can be gains)."""

    key: str
    label: str
    tier: NewsMaterialityTier
    ordinance_phrase: str
    high_needs_loss_figure: bool = False


def _clause(key, label, tier, phrase, high_needs_loss_figure=False):
    return key, OrdinanceClause(key, label, tier, phrase, high_needs_loss_figure)


#: 第十九条第二項 item -> event. Every item of the paragraph, in order.
ORDINANCE_CLAUSES: dict[str, OrdinanceClause] = dict((
    # 1: an offering or sale of ¥100m or more begun outside Japan.
    _clause("1", "Securities offering outside Japan", EARLY, "本邦以外の地域において開始された場合"),
    # 2: securities of ¥100m or more issued other than by public
    # offering (a private placement, or an overseas offering to fewer
    # than fifty persons).
    _clause("2", "Securities issue without a public offering", EARLY, "募集によらないで取得される提出会社が発行者である有価証券"),
    # 2-2: shares or stock acquisition rights of ¥100m or more offered
    # under the registration exemption of FIEA Art. 4(1)(i) — the route
    # restricted-stock and stock-option grants to officers take.
    _clause("2-2", "Share or stock-option grant exempt from registration", BACKGROUND, "法第四条第一項第一号の規定により募集又は売出しの届出を要しないこととなる株券等"),
    _clause("3", "Change of parent company or specified subsidiary", HIGH, "提出会社の親会社の異動"),
    _clause("4", "Change of major shareholder", HIGH, "提出会社の主要株主"),
    _clause("4-2", "Demand for sale of shares by a special controlling shareholder", HIGH, "特別支配株主"),
    _clause("4-3", "Meeting called to acquire all class shares (squeeze-out)", HIGH, "全部取得条項付種類株式"),
    _clause("4-4", "Meeting called for a share consolidation (squeeze-out)", HIGH, "株式の併合を目的とする株主総会"),
    _clause("5", "Major disaster", HIGH, "提出会社に係る重要な災害"),
    _clause("6", "Major lawsuit filed or resolved", HIGH, "提出会社に対し訴訟が提起され"),
    _clause("6-2", "Share exchange", HIGH, "株式交換"),
    _clause("6-3", "Share transfer", HIGH, "株式移転が行われること"),
    _clause("7", "Absorption-type company split", HIGH, "吸収分割"),
    _clause("7-2", "Incorporation-type company split", HIGH, "新設分割"),
    _clause("7-3", "Absorption-type merger", HIGH, "吸収合併"),
    _clause("7-4", "Consolidation-type merger", HIGH, "新設合併が行われること"),
    _clause("8", "Transfer or acquisition of a business", HIGH, "事業の譲渡若しくは譲受け"),
    _clause("8-2", "Acquisition of a subsidiary", HIGH, "提出会社による子会社取得"),
    _clause("9", "Change of representative director", HIGH, "代表取締役"),
    # 9-2: the resolutions of a shareholders' meeting — the voting
    # results every listed company files after its AGM.
    _clause("9-2", "Shareholders' meeting voting results", BACKGROUND, "株主総会において決議事項が決議された場合"),
    _clause("9-3", "Shareholders' meeting resolution amended or rejected", EARLY, "決議事項が修正され、又は否決された"),
    _clause("9-4", "Change of auditor", EARLY, "監査公認会計士等"),
    _clause("10", "Bankruptcy or rehabilitation filing", HIGH, "破産手続開始の申立て"),
    _clause("11", "Receivables at risk from a debtor's default", HIGH, "取立不能又は取立遅延のおそれ"),
    _clause("12", "Event with a significant financial impact", EARLY, "財政状態、経営成績及びキャッシュ・フローの状況に著しい影響を与える事象", True),
    _clause("12-2", "Agreement giving a shareholder governance rights", EARLY, "役員について候補者を指名する権利"),
    _clause("12-3", "Agreement with a shareholder on its shareholding", EARLY, "株式保有割合"),
    _clause("12-4", "Loan with financial covenants", EARLY, "財務上の特約"),
    _clause("12-5", "Change to or trigger of financial covenants", EARLY, "財務上の特約に定める事由の発生"),
    _clause("13", "Major disaster at a consolidated subsidiary", HIGH, "連結子会社に係る重要な災害"),
    _clause("14", "Major lawsuit against a consolidated subsidiary", HIGH, "連結子会社に対し訴訟が提起され"),
    _clause("14-2", "Share exchange by a consolidated subsidiary", HIGH, "連結子会社の株式交換"),
    _clause("14-3", "Share transfer by a consolidated subsidiary", HIGH, "連結子会社の株式移転"),
    _clause("15", "Absorption-type split by a consolidated subsidiary", HIGH, "連結子会社の吸収分割"),
    _clause("15-2", "Incorporation-type split by a consolidated subsidiary", HIGH, "連結子会社の新設分割"),
    _clause("15-3", "Absorption-type merger by a consolidated subsidiary", HIGH, "連結子会社の吸収合併"),
    _clause("15-4", "Consolidation-type merger by a consolidated subsidiary", HIGH, "連結子会社の新設合併"),
    _clause("16", "Business transfer or acquisition by a consolidated subsidiary", HIGH, "連結子会社の事業の譲渡若しくは譲受け"),
    _clause("16-2", "Acquisition of a subsidiary through a consolidated subsidiary", HIGH, "連結子会社による子会社取得"),
    _clause("17", "Bankruptcy or rehabilitation filing by a consolidated subsidiary", HIGH, "破産手続開始の申立て等があつた場合"),
    _clause("18", "Receivables at risk at a consolidated subsidiary", HIGH, "連結子会社に債務を負つている者"),
    _clause("19", "Event with a significant consolidated financial impact", EARLY, "当該連結会社の財政状態、経営成績及びキャッシュ・フローの状況に著しい影響を与える事象", True),
    _clause("20", "Consolidated subsidiary loan with financial covenants", EARLY, "連結子会社が、財務上の特約"),
    _clause("21", "Change to or trigger of a consolidated subsidiary's financial covenants", EARLY, "連結子会社が締結又は発行をした財務上の特約"),
))

#: Words in the 提出理由 that make a securities clause (1, 2, 2-2) a
#: compensation grant rather than a financing: restricted stock, RSUs,
#: stock options, stock compensation.
_COMPENSATION_TERMS = (
    "譲渡制限付株式", "株式報酬", "ストック・オプション", "ストックオプション",
    "リストリクテッド・ストック", "RSU", "業績連動型株式",
)
COMPENSATION_LABEL = "Restricted stock or stock-option compensation"

#: The tier of a filing with no parsed event (a clause outside the
#: table, or a report whose clause cannot be read).
NO_EVENT_TIER = BACKGROUND

# --- categories ------------------------------------------------------------

EXTRAORDINARY_REPORT = "extraordinary_report"
AMENDED_EXTRAORDINARY_REPORT = "amended_extraordinary_report"
ANNUAL_REPORT = "annual_securities_report"
SEMI_ANNUAL_REPORT = "semi_annual_report"
SHELF_REGISTRATION = "shelf_registration"
SHELF_SUPPLEMENT = "shelf_registration_supplement"
SECURITIES_REGISTRATION = "securities_registration"
SHARE_BUYBACK_STATUS = "share_buyback_status"

#: Periodic reports. Their results were disclosed earlier through TDnet
#: (決算短信), so the report itself is Background (2026-12-18).
PERIODIC_CATEGORIES = frozenset({ANNUAL_REPORT, SEMI_ANNUAL_REPORT})
SHELF_CATEGORIES = frozenset({SHELF_REGISTRATION, SHELF_SUPPLEMENT})


@dataclass(frozen=True)
class EdinetFacts:
    """What one EDINET filing says, as the card uses it.

    `event_label` is the clause's label (None when no clause was read);
    `body` the headline's text after "[Company] — " when the filing's
    event decides it ("Change of representative director", "Effissimo
    Capital Management Pte. Ltd. becomes a major shareholder (9.55% →
    11.15% of voting rights)"), None to use the document type; `detail`
    a structured phrase put after the document type ("planned issue
    ¥9.3bn"); `qualifier` the parenthesised period or date ("FY ending
    2026-09"). Every part is built only from parsed fields. `figures`
    and `names` are every number and Latin name parsed from THIS filing
    — what is_structured_headline_filed allows a headline to print."""

    category: str
    clauses: tuple[str, ...] = ()
    event_label: str | None = None
    body: str | None = None
    detail: str | None = None
    qualifier: str | None = None
    tier: NewsMaterialityTier = NO_EVENT_TIER
    tier_reason: str = "no_parsed_event"
    figures: frozenset[str] = field(default_factory=frozenset)
    names: tuple[str, ...] = ()

    @property
    def has_event(self) -> bool:
        return self.event_label is not None


# --- text helpers ------------------------------------------------------------

_KANJI_DIGITS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _kanji_number(text: str) -> int | None:
    """一..九十九 written in kanji, the way the ordinance numbers its
    items. None for anything else."""
    if not text or any(ch not in _KANJI_DIGITS and ch != "十" for ch in text):
        return None
    if "十" not in text:
        return _KANJI_DIGITS[text] if len(text) == 1 else None
    tens, _, ones = text.partition("十")
    value = (_KANJI_DIGITS.get(tens, 0) if tens else 1) * 10
    if ones:
        if ones not in _KANJI_DIGITS:
            return None
        value += _KANJI_DIGITS[ones]
    return value


def _number(text: str) -> int | None:
    if text.isdigit():
        return int(text)
    return _kanji_number(text)


def normalized(text: str | None) -> str:
    """NFKC (full-width digits, letters and brackets to ASCII) with
    whitespace collapsed and the byte-order mark dropped."""
    value = unicodedata.normalize("NFKC", (text or "").replace("\ufeff", ""))
    return re.sub(r"\s+", " ", value).strip()


#: Japanese script and full-width forms. A headline holding any of it
#: is not published (the fallback is used, or none).
_JAPANESE_RE = re.compile(r"[\u3000-\u303f\u3040-\u309f\u30a0-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]")


def contains_japanese(text: str | None) -> bool:
    return bool(_JAPANESE_RE.search(text or ""))


# --- 提出理由 clause ---------------------------------------------------------

_REASON_END_RE = re.compile(r"(?:\d\s*)?【\s*報告内容\s*】")
_ARTICLE19_RE = re.compile(
    r"第\s*(?:19|十九)\s*条\s*(?:第\s*(?:1|一)\s*項\s*(?:及び|並びに|ならびに)\s*(?:同条\s*)?)?第\s*(?:2|二)\s*項"
)
_ITEM_RE = re.compile(r"第\s*([0-9一二三四五六七八九十]+)\s*号\s*(?:の\s*([0-9一二三四五六七八九十]+))?")
_ITEM_SEPARATOR_RE = re.compile(r"\s*(?:、|,|及び|並びに|ならびに|・|乃至|から)\s*")


def reason_for_submission(excerpt: str | None) -> str:
    """The 提出理由 section of an extraordinary report: the text before
    【報告内容】, normalised. The whole text when that heading is not in
    it (the excerpt may stop sooner)."""
    text = normalized(excerpt)
    end = _REASON_END_RE.search(text)
    return text[: end.start()] if end else text


def cited_clauses(excerpt: str | None) -> tuple[str, ...]:
    """Every 第十九条第二項 item the 提出理由 cites, in order, as
    ORDINANCE_CLAUSES keys: "…第19条第２項第12号及び第19号…" -> ("12",
    "19"). Read only after "第19条…第2項", so a clause of another article
    ("金融商品取引法第24条の５第４項") is never taken for one."""
    reason = reason_for_submission(excerpt)
    clauses: list[str] = []
    for article in _ARTICLE19_RE.finditer(reason):
        position = article.end()
        while True:
            item = _ITEM_RE.match(reason, position)
            if item is None:
                break
            major = _number(item.group(1))
            minor = _number(item.group(2)) if item.group(2) else None
            if major is None or (item.group(2) and minor is None):
                break
            key = f"{major}-{minor}" if minor else str(major)
            if key not in clauses:
                clauses.append(key)
            position = item.end()
            separator = _ITEM_SEPARATOR_RE.match(reason, position)
            if separator is None or not _ITEM_RE.match(reason, separator.end()):
                break
            position = separator.end()
    return tuple(clauses)


# --- figures -----------------------------------------------------------------

_SCALES = ((10**12, "tn"), (10**9, "bn"), (10**6, "m"))


def rounded_yen(amount: int) -> str:
    """"¥23.9bn" — rounded for a headline, like dart_structured_fields.
    rounded_won. A figure under ¥1m is printed exactly."""
    for scale, suffix in _SCALES:
        if abs(amount) >= scale:
            value = (Decimal(amount) / Decimal(scale)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
            return f"¥{value}{suffix}"
    return f"¥{amount:,}"


def _yen_renderings(amount: int) -> set[str]:
    rounded = rounded_yen(amount)
    return {rounded, rounded.lstrip("¥"), f"¥{amount:,}", f"{amount:,}"}


#: A yen amount as these filings print it, after NFKC: "489億7百万円",
#: "22,149億円", "9,300百万円", "176,644,212円", "1,205百万円".
_YEN_RE = re.compile(
    r"(?:(?P<oku>\d{1,3}(?:,\d{3})*|\d+)億)?"
    r"(?:(?P<hyakuman>\d{1,3}(?:,\d{3})*|\d+)百万)?"
    r"(?:(?P<yen>\d{1,3}(?:,\d{3})*|\d+))?円"
)


def parse_yen(match: re.Match) -> int | None:
    oku, hyakuman, yen = match.group("oku"), match.group("hyakuman"), match.group("yen")
    if not (oku or hyakuman or yen):
        return None
    if yen and (oku or hyakuman):
        # "489億7百万円" has no trailing unit-less part; "1億2,000円"
        # would, and is not a shape these filings use: refused.
        return None
    total = 0
    if oku:
        total += int(oku.replace(",", "")) * 10**8
    if hyakuman:
        total += int(hyakuman.replace(",", "")) * 10**6
    if yen:
        total += int(yen.replace(",", ""))
    return total


#: An amount booked as a loss: "…239億14百万円を特別損失として…",
#: "…108億6百万円を減損損失…", "減損損失108億6百万円".
_LOSS_TERMS = {"特別損失": "extraordinary loss", "減損損失": "impairment loss"}
_AMOUNT = r"(?P<amount>(?:\d[\d,]*億)?(?:\d[\d,]*百万)?(?:\d[\d,]*)?円)"
_LOSS_AFTER_RE = re.compile(_AMOUNT + r"\s*を\s*(?P<term>特別損失|減損損失)")
_LOSS_BEFORE_RE = re.compile(r"(?P<term>特別損失|減損損失)\s*(?:として|に)?\s*" + _AMOUNT)


def _first_loss(text: str) -> tuple[int, str] | None:
    """(yen, English loss label) for the first amount the text books as
    an extraordinary or impairment loss, or None."""
    best = None
    for pattern in (_LOSS_AFTER_RE, _LOSS_BEFORE_RE):
        for match in pattern.finditer(text):
            yen_match = _YEN_RE.fullmatch(match.group("amount"))
            amount = parse_yen(yen_match) if yen_match else None
            if not amount:
                continue
            if best is None or match.start() < best[0]:
                best = (match.start(), amount, _LOSS_TERMS[match.group("term")])
            break
    return (best[1], best[2]) if best else None


#: 第4号: "主要株主となるもの <name> (Latin name)" … "異動前 71,448個 9.55%
#: 異動後 83,438個 11.15%".
_SHAREHOLDER_ROLE_RE = re.compile(r"主要株主(?P<role>となるもの|でなくなるもの)")
_LATIN_NAME_RE = re.compile(r"\((?P<name>[A-Za-z][A-Za-z0-9&.,'’\- ]{2,120}[A-Za-z.)])\)")
_RATIO_RE = re.compile(
    r"異動前\s*[\d,]+\s*個\s*(?P<before>\d{1,3}(?:\.\d{1,2})?)%\s*"
    r"異動後\s*[\d,]+\s*個\s*(?P<after>\d{1,3}(?:\.\d{1,2})?)%"
)

#: 第2号の2: "処分数 処分価額 処分価額の総額 … 78,404株 2,253円 176,644,212円",
#: or the issue variant "発行数 発行価額 発行価額の総額 …".
_GRANT_TABLE_RE = re.compile(
    r"(?P<kind>処分|発行)数\s*(?:処分|発行)価(?:額|格)\s*(?:処分|発行)価額の総額.{0,40}?"
    r"(?P<shares>\d{1,3}(?:,\d{3})*)\s*株\s*(?P<price>\d{1,3}(?:,\d{3})*)\s*円\s*(?P<total>\d{1,3}(?:,\d{3})*)\s*円"
)

#: 第8号の2 / 第16号の2: "取得対象子会社に関する事項 … 商号 Aras Corporation 本店".
_ACQUIRED_NAME_RE = re.compile(
    r"取得対象子会社に関する事項.{0,80}?商号\s+(?P<name>[A-Za-z][A-Za-z0-9&.,'’\- ]{1,100}?)\s+本店"
)

#: Shelf registration: "発行予定額 9,300百万円" / "発行予定額又は発行残高の上限】
#: 発行予定額 9,300百万円".
_SHELF_AMOUNT_RE = re.compile(r"発行予定額\s*" + _AMOUNT)

#: EDINET's periodic-report title: "有価証券報告書－第79期(2025/10/01－2026/09/30)".
_PERIOD_RE = re.compile(r"\(\s*(\d{4})/(\d{2})/(\d{2})\s*[-－~～]\s*(\d{4})/(\d{2})/(\d{2})\s*\)")
#: The share-buyback status report's own date: "2026年11月30日現在".
_AS_OF_RE = re.compile(r"(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日\s*現在")


def fiscal_period_end(report_title: str | None) -> str | None:
    """"2026-09" from "(2025/10/01－2026/09/30)" in EDINET's title."""
    match = _PERIOD_RE.search(normalized(report_title))
    if match is None:
        return None
    return f"{match.group(4)}-{match.group(5)}"


def as_of_date(excerpt: str | None) -> str | None:
    match = _AS_OF_RE.search(normalized(excerpt))
    if match is None:
        return None
    return f"{match.group(1)}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"


def _is_compensation(reason: str) -> bool:
    return any(term in reason for term in _COMPENSATION_TERMS)


# --- one filing ----------------------------------------------------------------

_TIER_RANK = {BACKGROUND: 0, EARLY: 1, HIGH: 2}


def _extraordinary_facts(category: str, excerpt: str | None) -> EdinetFacts:
    text = normalized(excerpt)
    reason = reason_for_submission(excerpt)
    clauses = tuple(c for c in cited_clauses(excerpt) if c in ORDINANCE_CLAUSES)
    if not clauses:
        return EdinetFacts(category=category, tier=NO_EVENT_TIER, tier_reason="no_ordinance_clause")

    compensation = _is_compensation(reason)
    figures: set[str] = set()
    names: list[str] = []
    detail = None
    loss = _first_loss(text)

    def clause_tier(clause: OrdinanceClause) -> tuple[NewsMaterialityTier, str]:
        if clause.key in ("1", "2", "2-2") and compensation:
            return BACKGROUND, "compensation_grant"
        if clause.high_needs_loss_figure:
            if loss is not None:
                return HIGH, "loss_figure_parsed"
            return clause.tier, "no_loss_figure"
        return clause.tier, f"clause_{clause.key}"

    # The clause that decides the tier, and the card's event, is the
    # highest-tier one; on a tie, the first cited.
    ranked = sorted(
        ((clause_tier(ORDINANCE_CLAUSES[key]), index, ORDINANCE_CLAUSES[key]) for index, key in enumerate(clauses)),
        key=lambda row: (-_TIER_RANK[row[0][0]], row[1]),
    )
    (tier, tier_reason), _, lead = ranked[0]
    label = COMPENSATION_LABEL if (lead.key in ("1", "2", "2-2") and compensation) else lead.label

    body = None
    if lead.key == "4":
        role = _SHAREHOLDER_ROLE_RE.search(text)
        name = _LATIN_NAME_RE.search(text, role.end()) if role else None
        ratio = _RATIO_RE.search(text)
        if role and name and not contains_japanese(name.group("name")):
            shown = name.group("name").strip()
            names.append(shown)
            verb = "becomes" if role.group("role") == "となるもの" else "ceases to be"
            # The event in the filing's own fields replaces the label:
            # "X becomes a major shareholder" says it whole.
            body = f"{shown} {verb} a major shareholder"
            if ratio:
                before, after = ratio.group("before"), ratio.group("after")
                figures |= {f"{before}%", f"{after}%"}
                body += f" ({before}% → {after}% of voting rights)"
    elif lead.key in ("1", "2", "2-2") and compensation:
        grant = _GRANT_TABLE_RE.search(text)
        if grant:
            shares = int(grant.group("shares").replace(",", ""))
            total = int(grant.group("total").replace(",", ""))
            figures |= {f"{shares:,}"} | _yen_renderings(total)
            kind = "treasury share disposal" if grant.group("kind") == "処分" else "new share issue"
            detail = f"{kind} of {shares:,} shares, {rounded_yen(total)}"
    elif lead.key in ("8-2", "16-2"):
        acquired = _ACQUIRED_NAME_RE.search(text)
        if acquired and not contains_japanese(acquired.group("name")):
            shown = acquired.group("name").strip()
            names.append(shown)
            detail = shown
    elif lead.high_needs_loss_figure and loss is not None:
        amount, loss_label = loss
        figures |= _yen_renderings(amount)
        detail = f"{rounded_yen(amount)} {loss_label}"

    if body is None:
        body = f"{label}: {detail}" if detail else label
    return EdinetFacts(
        category=category, clauses=clauses, event_label=label, body=body,
        tier=tier, tier_reason=tier_reason, figures=frozenset(figures), names=tuple(names),
    )


def parse_edinet_facts(category: str, report_title: str | None, excerpt: str | None) -> EdinetFacts:
    """One EDINET filing's facts. Never raises; never guesses: a field
    that cannot be read whole is left out, and with no parsed event the
    tier is NO_EVENT_TIER."""
    from src.data_access.daily_news.filing_signal_tiers import base_category_of, is_amendment_category

    base = base_category_of(category or "")
    amended = is_amendment_category(category or "")

    if base == EXTRAORDINARY_REPORT:
        facts = _extraordinary_facts(category, excerpt)
        if amended:
            # A correction of an extraordinary report restates its
            # event; it is not a new one. Early at most, and Background
            # when the event itself is (2026-12-18).
            capped = facts.tier if _TIER_RANK[facts.tier] <= _TIER_RANK[EARLY] else EARLY
            return EdinetFacts(
                category=category, clauses=facts.clauses, event_label=facts.event_label,
                body=facts.body, qualifier="amended report" if facts.body else None, tier=capped,
                tier_reason=f"amendment:{facts.tier_reason}", figures=facts.figures, names=facts.names,
            )
        return facts

    if base in PERIODIC_CATEGORIES:
        period = fiscal_period_end(report_title)
        figures = {period} if period else set()
        return EdinetFacts(
            category=category, qualifier=f"FY ending {period}" if period else None, tier=BACKGROUND,
            tier_reason="periodic_report", figures=frozenset(figures),
        )

    if base in SHELF_CATEGORIES:
        match = _SHELF_AMOUNT_RE.search(normalized(excerpt))
        yen = _YEN_RE.fullmatch(match.group("amount")) if match else None
        amount = parse_yen(yen) if yen else None
        if amended or not amount:
            # An amended shelf restates a programme already registered
            # (Renesas filed one only because it filed an extraordinary
            # report the same day), and a shelf with no amount is
            # capacity, not an issue.
            return EdinetFacts(
                category=category, tier=BACKGROUND,
                tier_reason="shelf_amended" if amended else "shelf_no_amount",
            )
        return EdinetFacts(
            category=category, detail=f"planned issue {rounded_yen(amount)}", tier=EARLY,
            tier_reason="shelf_amount_parsed", figures=frozenset(_yen_renderings(amount)),
        )

    if base == SECURITIES_REGISTRATION:
        compensation = _is_compensation(normalized(excerpt))
        return EdinetFacts(
            category=category, detail=COMPENSATION_LABEL.lower() if compensation else None,
            tier=BACKGROUND if (compensation or amended) else EARLY,
            tier_reason="compensation_grant" if compensation else ("amendment" if amended else "registration"),
        )

    if base == SHARE_BUYBACK_STATUS:
        as_of = as_of_date(excerpt)
        return EdinetFacts(
            category=category, qualifier=f"as of {as_of}" if as_of else None,
            tier=EARLY, tier_reason="buyback_status", figures=frozenset({as_of} if as_of else ()),
        )

    # Any other document type keeps its document-type tier, but never
    # High: the document type alone never makes High (2026-12-18).
    from src.data_access.daily_news.filing_signal_tiers import tier_for_filing_category

    table_tier = tier_for_filing_category(category or "")
    if table_tier is None:
        return EdinetFacts(category=category, tier=NO_EVENT_TIER, tier_reason="unmapped_document_type")
    capped = table_tier if _TIER_RANK[table_tier] <= _TIER_RANK[EARLY] else EARLY
    return EdinetFacts(
        category=category, tier=capped, tier_reason="document_type_at_most_early",
    )

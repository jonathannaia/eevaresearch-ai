"""The Form 6-K content classifier (design/research/fpi-coverage.md §8,
PR F2), run in shadow mode.

It classes each announcement of a 6-K document map
(six_k_document_map.py), not each 6-K. The class comes from the
announcement's own title and opening text, matched against a lexicon
built from the real titles of the 133 6-Ks sampled for the research and
then checked against every 2026 6-K of the 14 §5.1 companies (448
filings, 600 announcements): terms were added only for real titles the
first lexicon left unknown or got wrong. The classes and categories are
those of §3.1.

Pure: no I/O, no clock, no network. Nothing here tiers, headlines or
publishes. F4 tiers from these classes.

How one announcement is classed:
1. If the block was too large to read (an "oversized" block), it is
   NOT_READ. We never guess a class for text we did not read.
2. Its title is found: an "entitled: “…”" quotation (Nova), a
   "Subject:" line (ChipMOS's English MOPS mirror), an "Enclosure(s):"
   item (STMicro, Nokia), "On <date>, the Registrant …" (Tower), else
   the first headline-like line after exhibit headings, datelines,
   contact and address blocks. The title is made of the block's own
   lines, joined with spaces (a Nokia enclosure's "Stock Exchange
   Release:" label is dropped). It is for classing and review only: it
   is not a headline, and F3 decides what a headline may be.
3. The lexicon is tried on the title, rule by rule in the order below.
   The first rule with a matching term wins.
4. If no rule matches the title, the lexicon is tried on the opening
   text (the block's first OPENING_CHARS characters), in the same order,
   less what counts only in a title: the notice class, and the "CEO",
   "partnership" and "joint announcement" terms (in an opening they are a
   quoted officer, a customer, an incidental "conference call").
5. If nothing matches, the class is UNKNOWN. "Read and matched nothing"
   (UNKNOWN) is kept apart from "not read" (NOT_READ).
6. A 6-K/A's announcements are AMENDMENT, with category
   "amended_<category of the content class>".

The order matters, and each place where it matters is pinned by a test:
- notices before results ("Nova to Report Third Quarter 2026 Financial
  Results on November 5" is a date notice);
- monthly revenue before results ("ASE … Announces Monthly Net
  Revenues");
- pre-announcements before results;
- routine equipment and property purchases before acquisitions (UMC's
  "acquisition of machinery and equipment" is not an M&A deal);
- financing before agreements and buybacks (ChipMOS's "Syndicated Credit
  Facility Agreement"; UMC's "repurchase … of … Convertible Bonds");
- capital appropriations before the board's approval of statements
  (TSMC's board resolutions list both; the appropriation is the event):
  a "Board of Directors Meeting Resolutions" title reads
  RESOLUTIONS_OPENING_CHARS and tries the capex terms first;
- TSMC's and UMC's month-end report formula ("This is to report 1) the
  changes in the shareholdings …") before capex: that report repeats
  appropriations already reported (§3.1, insider reports);
- a dividend announced at an event before notices ("Announces
  First-Ever Dividend at 2026 Investor Day").

Supporting documents. A later document of the same 6-K that supports an
earlier announcement is attached to it (`attached_to`). Its expected
classes (_SUPPORTING) are tried first, so a results presentation is
read as results before its disclaimer's "agreement" can match:
- a results presentation, shareholder letter or statements after a
  results release;
- proxy, voting or notice material after a shareholder-meeting
  announcement;
- an indenture, exchange agreement or note form after a financing; an
  exhibit (the EX-4.1 warrant) after an agreement;
- an oversized document after any announcement.
Only separate documents are attached. The split announcements of one
document (UMC's bundles) are separate events even when they share a
class. F4 gives an attached block no card or tier of its own: one tier
per announcement.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from src.data_access.edgar import six_k_document_map as document_map

# Bumped whenever the lexicon, the title finder or the order changes,
# so stored classes can be told apart from the current ones.
CLASSIFIER_VERSION = "f2.1"

OPENING_CHARS = 1200
# A board-resolutions release (TSMC) lists several resolutions under one
# title; the class comes from the first lexicon class any of them matches,
# so its opening is read further.
RESOLUTIONS_OPENING_CHARS = 4000
_RESOLUTIONS_TITLE_RE = re.compile(
    r"\bboard of directors(?:’|'s)? meeting resolutions\b|\bresolutions from the board meeting\b", re.I,
)
TITLE_MAX_CHARS = 300


@dataclass(frozen=True)
class SixKClass:
    key: str
    label: str          # the §3.1 class
    category: str | None


MONTHLY_REVENUE = SixKClass("monthly_revenue", "Monthly revenue", "monthly_revenue")
RESULTS_RELEASE = SixKClass("results_release", "Quarterly or annual results release", "earnings_or_results")
INTERIM_REPORT = SixKClass("interim_report", "Interim statements or reports without a release", "interim_report")
ANNUAL_REPORT = SixKClass("annual_report", "Annual report furnished on 6-K", "annual_report_furnished")
GUIDANCE = SixKClass("guidance", "Guidance or pre-announcement on its own", "results_forecast")
CAPEX_PLAN = SixKClass("capex_plan", "Capex or investment plan", "capex_or_facility_investment")
ROUTINE_PURCHASE = SixKClass(
    "routine_purchase", "Routine equipment and property purchases", "capex_or_facility_investment",
)
ACQUISITION = SixKClass("acquisition_disposal", "Acquisitions and disposals", "acquisition_or_disposition")
AGREEMENT = SixKClass("agreement", "Agreements and partnerships", "material_agreement")
FINANCING = SixKClass("financing", "Financing", "financing_or_debt")
MANAGEMENT = SixKClass("management_change", "Management changes", "governance_or_management_change")
DIVIDEND = SixKClass("dividend", "Dividends", "cash_dividend")
MEETING = SixKClass("shareholder_meeting", "Shareholder meetings", None)
BUYBACK = SixKClass("share_buyback", "Share buybacks", "share_buyback_status")
INSIDER = SixKClass("insider_report", "Insider and month-end reports", None)
NOTICE = SixKClass("notice", "Notices", "results_date_notice")
INCIDENT = SixKClass("incident_statement", "Statements on incidents or news", "risk_disclosure")
AMENDMENT_KEY = "amendment"
UNKNOWN = SixKClass("unknown", "Unknown: read, no lexicon term matched", None)
NOT_READ = SixKClass("not_read", "Not read: over the document size cap", None)


def _term(label: str, pattern: str) -> tuple[str, re.Pattern[str]]:
    return label, re.compile(pattern, re.I)


_MONTH = r"(?:january|february|march|april|may|june|july|august|september|october|november|december)"

# (class, terms). Order is priority: the first class with a matching
# term wins. Each term's label is what is stored as the matched term.
LEXICON: tuple[tuple[SixKClass, tuple[tuple[str, re.Pattern[str]], ...]], ...] = (
    (MONTHLY_REVENUE, (
        _term("revenue report", r"\brevenue report\b"),                     # TSMC
        _term("monthly net revenues", r"\bmonthly (?:net )?revenues?\b"),   # ASE
        _term("<month> revenue", rf"\b{_MONTH},? \d{{4}} (?:net )?revenues?\b"),  # ChipMOS
        _term("net revenues for <month>", rf"\bnet revenues? for {_MONTH}\b"),
        _term("sales volume", r"\b1\)\s*sales volume\b"),                    # UMC month-start report
    )),
    # The month-end report formula (TSMC, UMC). It comes early because
    # the same report also lists capital appropriations already reported.
    (INSIDER, (
        _term("this is to report 1) the changes in the shareholdings",
              r"\bthis is to report 1\)\s*the (?:changes in the shareholdings|trading of directors)\b"),
    )),
    (MEETING, (
        _term("general meeting", r"\bgeneral meeting\b|\b(?:agm|egm)\b"),
        _term("shareholders' meeting", r"\bshareholders?[’']? meeting\b|\bmeeting of shareholders\b"),
        _term("proxy", r"\bproxy (?:statement|card)\b|\bform of proxy\b"),
        _term("voting results", r"\bvoting results\b"),
        _term("written consent in lieu of a meeting", r"\bwritten consent in lieu of a meeting\b"),
    )),
    # A dividend announced at an event ("Announces First-Ever Dividend at
    # 2026 Investor Day") is the dividend, not a notice of the event.
    (DIVIDEND, (
        _term("announces … dividend", r"\bannounces?\b.{0,30}\bdividends?\b"),
    )),
    (NOTICE, (
        _term("to report … results on", r"\bto (?:report|announce|release)\b.{0,80}\bresults\b.{0,40}\bon\b"),
        _term("conference call", r"\b(?:earnings )?conference call\b"),
        _term("investor conference", r"\binvestor (?:conferences?|day|call)\b"),
        _term("to participate", r"\bto (?:participate|present|host|attend)\b|\bwill (?:attend|convene|participate|present|host)\b"),
        _term("save the date", r"\bsave the date\b"),
        _term("financial calendar", r"\bfinancial calendar\b"),
        _term("symposium", r"\bsymposium\b|\bupcoming speech\b"),
        _term("change of address", r"\bchange of (?:address|principal executive office)\b"),
        _term("board meeting date", r"\bboard meeting date\b|\bdate of the board of directors(?:’|')? meeting\b"),
        _term("20-F filed", r"\b(?:files|filing of|availability of)\b.{0,80}\bon form 20-f\b"),
    )),
    (GUIDANCE, (
        _term("pre-announces", r"\bpre-?announce[sd]?\b"),
        _term("raises … outlook", r"\b(?:raises?|lowers?|updates?)\b.{0,40}\b(?:outlook|guidance|revenue ambition|targets?)\b"),
        _term("preliminary results", r"\bpreliminary (?:unaudited )?(?:revenues?|results)\b"),
    )),
    (ANNUAL_REPORT, (
        _term("annual report", r"\bannual reports?\b(?! on form)"),
    )),
    (CAPEX_PLAN, (
        _term("capital appropriation", r"\bcapital appropriations?\b"),
        _term("capital budget", r"\bcapital budget\b"),
        _term("plan to build", r"\bplan to build\b|\bbuild and operate\b"),
        _term("investment plan", r"\binvestment plan\b"),
        _term("new fab", r"\bnew (?:fab|plant|factory)\b"),
        # The title's own verb: "Announces Strategic Capacity Expansion",
        # "Announces Plans to Expand 300mm Capacity"; not a facility that
        # "supports capacity expansion" (ChipMOS's financing).
        _term("capacity expansion", r"\b(?:announces?|plans? to|to)\s+(?:\w+\s+){0,2}(?:capacity expansion|expand\b.{0,20}\bcapacity)\b"),
    )),
    (RESULTS_RELEASE, (
        _term("reports … results", r"\breports?\b.{0,80}\b(?:results|eps|earnings|net income|net sales)\b"),
        _term("consolidated financial summary", r"\bconsolidated financial (?:summary|results)\b"),
        _term("announces results", r"\bannounce[sd]?\b.{0,40}\bresults for\b"),
        _term("operating results for the quarter", r"\boperating results for the (?:first|second|third|fourth) quarter\b"),
        _term("financial results", r"\b(?:quarter|q[1-4]|fiscal year|full[- ]year)\b.{0,40}\bfinancial results\b"),
        _term("interim report Q<n>", r"\binterim report (?:q[1-4]|january|for the)\b"),
        _term("quarter-results", r"\b(?:first|second|third|fourth)[- ]quarter results\b"),
        _term("earnings release", r"\bearnings (?:release|conference)\b"),
        _term("results conference", r"\b(?:[1-4]q\d{2}|q[1-4] ?\d{2,4}) (?:financial |operating )?results\b"
              r"|\bresults (?:conference|presentation)\b|\bearnings presentation\b"),
        _term("letter to shareholders", r"\bletter to\s+shareholders\b|\bshareholder letter\b|\bdear shareholder\b"),
        _term("financial report for", r"\bfinancial report for (?:q[1-4]|the (?:first|second|third|fourth) quarter|full[- ]year)\b"),
    )),
    (INTERIM_REPORT, (
        _term("financial statements", r"\bfinancial statements\b"),
        _term("statements of operations", r"\bstatements? of (?:operations|income|comprehensive income|financial position)\b|\bbalance sheets?\b"),
        _term("operating and financial review", r"\boperating and financial review\b"
              r"|\bmanagement(?:’|')?s discussion and analysis\b"),
        _term("semi-annual report", r"\bsemi-annual (?:securities |financial )?(?:report|accounts)\b|\bhalf-year (?:financial )?report\b"),
        _term("interim report", r"\binterim (?:management )?report\b"),
        _term("quarterly report", r"\bquarterly (?:securities )?report\b"),
    )),
    (BUYBACK, (
        _term("share buy-back", r"\bshare buy-?backs?\b|\bbuy-?back program"),
        _term("share repurchase", r"\bshare repurchase\b|\brepurchase program\b"),
        _term("own shares", r"\bown shares\b"),
        _term("share buyback report", r"\bbuyback report\b"),
        _term("repurchase of shares", r"\brepurchase of (?:its own )?shares\b"),
    )),
    (INSIDER, (
        _term("managers' transactions", r"\bmanagers[’']? transactions\b"),
        _term("trading of directors", r"\btrading of directors\b"),
        _term("changes in the shareholdings", r"\bchanges in the shareholdings\b"),
        _term("restricted stock", r"\brestricted (?:stock|shares)\b|\b(?:rsa|rsus?)\b"),
        _term("capital reduction", r"\bcapital reduction\b"),
        _term("treasury stock disposal", r"\bdisposition of treasury\b|\bdisposal of treasury\b"),
        _term("holdings notification", r"\bnotification under chapter 9\b|\bmajor shareholder\b"),
        _term("disclosures by directors and officers", r"\bdisclosures? by directors and officers\b"),
    )),
    (FINANCING, (
        _term("financing", r"\bfinancing\b"),
        _term("credit facility", r"\b(?:credit|loan) facility\b|\bsyndicated\b|\brevolving credit\b"),
        _term("share offering", r"\bunderwrit(?:ten|ing)\b.{0,30}\b(?:offering|agreement)\b|\bsecurities issuance\b"),
        _term("convertible bonds", r"\bconvertible (?:(?:senior|corporate|unsecured) )*(?:bonds?|notes?)\b"),
        _term("notes offering", r"\b(?:notes|bonds?) offering\b|\bpricing of\b.{0,40}\b(?:notes|bonds)\b"
              r"|\b(?:proposed|closing of (?:the |its )?(?:upsized )?)offering of\b"),
        _term("senior notes", r"\bsenior (?:unsecured )?notes\b|\bindenture\b"),
        _term("credit rating", r"\bcredit rating\b|\brating compan(?:y|ies)\b"),
    )),
    (ROUTINE_PURCHASE, (
        _term("acquisition of machinery", r"\bacquisition(?: and disposal)? of (?:machinery|equipment|plant engineering)\b"
              r"|\bmachinery (?:and )?equipment\b"),
        _term("acquisition of building", r"\bacquisition of (?:the )?(?:buildings?|land|plant)\b"),
        _term("acquisition of facilities", r"\bacquisition of facilities\b"),
        _term("acquisition of intangible assets", r"\bacquisition of intangible assets\b"),
        _term("acquisition of real property", r"\bacquisition of real property\b"),
        _term("construction on leased land", r"\bconstruction\b.{0,40}\bon (?:rented|leased) land\b"),
        _term("right-of-use asset", r"\bright-of-use asset"),
    )),
    (ACQUISITION, (
        _term("acquires", r"\bacquires?\b|\bacquisition of\b|\bto acquire\b|\bacquired\b"),
        _term("disposal", r"\bdisposal\b|\bdivest|\bsale of (?:its|the|our)\b|\bto sell\b.{0,20}%"),
        _term("merger", r"\bmerger\b|\bmerge with\b"),
        _term("private placement", r"\bprivate placement\b"),
        _term("investment in a fund", r"\binvestment in\b.{0,60}\b(?:l\.?p\.?|fund)\b"),
    )),
    (AGREEMENT, (
        _term("partnership", r"\bpartner(?:s|ship)?\b|\bcollaborat|\bteams? (?:up )?with\b"),
        # Tower's joint releases: "the Registrant and <partner> Announce /
        # Deliver / Demonstrate / Ship …".
        _term("joint announcement", r"^the registrant and (?:and )?\S.{0,60}?\b(?:announce|deliver|demonstrate|ship|expand|advance)"),
        _term("agreement", r"\bagreements?\b|\bmemorandum of understanding\b|\bmou\b"),
        _term("strategic engagement", r"\bstrategic engagement\b"),
        _term("warrant", r"\bwarrant to purchase\b"),
        _term("customer contracts or orders", r"\bcustomer contracts?\b|\breceives?\b.{0,60}\borders?\b"),
    )),
    (MANAGEMENT, (
        _term("appoints", r"\bappoint(?:s|ed|ment)?\b"),
        _term("change of officer", r"\bchange of (?:general manager|director|ceo|cfo|chairman|president)\b"),
        _term("changes in the board", r"\bchanges? in the (?:members of the )?board\b"),
        _term("leadership transition", r"\bleadership transition\b|\bsuccession\b"),
        _term("resigns", r"\bresign(?:s|ed|ation)?\b|\bretire(?:s|ment)?\b|\bsteps? down\b"),
        _term("CEO", r"\b(?:ceo|chief executive officer)\b"),
        _term("non-competition", r"\bnon-competition\b"),
        _term("certifying accountant", r"\bcertifying accountant\b"),
    )),
    (DIVIDEND, (
        _term("dividend", r"\bdividends?\b"),
    )),
    (INCIDENT, (
        _term("clarify news", r"\bclarif(?:y|ies|ication)\b"),
        _term("statement regarding", r"\bstatement regarding\b"),
        _term("unauthorized access", r"\bunauthori[sz]ed access\b|\bcyber"),
        _term("incident", r"\bincident\b|\bfire\b|\bearthquake\b|\boutage\b"),
    )),
)

CLASSES: dict[str, SixKClass] = {c.key: c for c, _ in LEXICON} | {UNKNOWN.key: UNKNOWN, NOT_READ.key: NOT_READ}

# Matched on the title only. A notice says what it is in its title; in an
# opening, "to attend", "conference call" and "investor day" are
# incidental (TSMC's board resolutions, every results release).
TITLE_ONLY_CLASSES = frozenset({NOTICE.key})
# Terms matched on the title only, for the same reason: in an opening,
# "CEO" is a quoted officer and "partner" a customer or a fund's name.
TITLE_ONLY_TERMS = frozenset({"CEO", "partnership", "joint announcement"})

# For a document that follows an announcement of one of these classes in
# the same 6-K: the classes it is expected to be (tried first), and the
# classes that attach it to that announcement.
_SUPPORTING = {
    RESULTS_RELEASE.key: (RESULTS_RELEASE, INTERIM_REPORT),
    MEETING.key: (MEETING,),
    ANNUAL_REPORT.key: (ANNUAL_REPORT, INTERIM_REPORT),
    AGREEMENT.key: (AGREEMENT,),
    FINANCING.key: (FINANCING,),
}
_ATTACHES = {
    RESULTS_RELEASE.key: {RESULTS_RELEASE.key, INTERIM_REPORT.key, GUIDANCE.key, UNKNOWN.key},
    MEETING.key: {MEETING.key, UNKNOWN.key},
    ANNUAL_REPORT.key: {ANNUAL_REPORT.key, INTERIM_REPORT.key, UNKNOWN.key},
    AGREEMENT.key: {AGREEMENT.key, UNKNOWN.key},
    FINANCING.key: {FINANCING.key, AGREEMENT.key, UNKNOWN.key},
}


@dataclass(frozen=True)
class Announcement:
    announcement_index: int     # 1-based, in map order across the 6-K
    source_document: str
    document_type: str
    document_role: str
    block_kind: str
    block_ordinal: int
    split_marker: str | None
    title: str
    class_key: str
    category: str | None
    matched_term: str | None
    matched_in: str | None      # "title" | "opening" | None
    attached_to: int | None = None
    # The class of the content itself. Differs from class_key only for a
    # 6-K/A, whose class_key is "amendment".
    content_class: str = ""

    def to_dict(self) -> dict:
        return dict(self.__dict__)


# The announcement columns, in Announcement's field order, as both
# backends store them (edgar_6k_announcements).
ANNOUNCEMENT_FIELDS: tuple[str, ...] = tuple(Announcement.__dataclass_fields__)


@dataclass(frozen=True)
class FilingClassification:
    """One 6-K's row in edgar_6k_filings: what its map said, and which
    classifier version classified it. A map that did not settle as
    'mapped' has no announcements, and map_status says which of
    'no_content' or 'read_failed' it was."""
    accession_no: str
    cik: str
    form: str
    filing_date: str | None
    primary_document: str
    map_status: str
    map_problem: str | None
    mapped_at: str | None
    announcement_count: int
    classifier_version: str
    classified_at: str


FILING_FIELDS: tuple[str, ...] = tuple(FilingClassification.__dataclass_fields__)


# --- title -----------------------------------------------------------------

_SKIP_LINE_RE = re.compile(
    r"^(?:exhibit\s*(?:99(?:\.\d+)?|4\.\d+)?|99\.\d+|\d+|[ivx]+|page \d+.*|press release|news release"
    r"|for immediate release|stock|exchange release|stock exchange release(?: \d+ \(\d+\))?|\d+\s*\(\d+\)"
    r"|table|of contents|table of contents|investor relations|contacts?:?|company contact:?|media contact:?"
    r"|investor relations contact:?|in taiwan|in the u\.?s\.?|enclosures?:?|list|of materials|for immediate release"
    r"|documents attached|hereto:?|documents attached hereto:?)$",
    re.I,
)
_CONTACT_RE = re.compile(
    r"@|https?://|www\.|\btel\b|\bfax\b|\bmobile\b|\bext\.|p\.?\s?o\.?\s?box|\+\d[\d\s().-]{6,}|\(\d{3}\)\s?\d{3}",
    re.I,
)
_DATE_LINE_RE = re.compile(
    rf"^(?:\d{{1,2}}\s+{_MONTH}\s+\d{{4}}|{_MONTH}\s+\d{{1,2}},?\s+\d{{4}}|\d{{4}}/\d{{2}}/\d{{2}})\.?$", re.I,
)
_DATELINE_RE = re.compile(
    rf"\b{_MONTH}\.?\s+\d{{1,2}},?\s+(?:19|20)\d{{2}}\s*[–—-]|\b(?:19|20)\d{{2}}\s*[–—-]{{1,2}}\s"
    rf"|\b\d{{1,2}}\s+{_MONTH}\s+\d{{4}}\s+at\s+\d{{1,2}}[:.]\d{{2}}",
    re.I,
)
_NUMBERED_ITEM_RE = re.compile(r"^\(?\d{1,2}[.)]\s*\S")
_BOILERPLATE_PARAGRAPH_RE = re.compile(
    r"^(?:below is the english version|this (?:form 6-k|report on form 6-k) is hereby incorporated"
    r"|form s-8 filed|\[certain identified information)",
    re.I,
)
_ENTITLED_RE = re.compile(r"press release\b.{0,80}?\bentitled:?\s*[“\"](.+?)[”\"]", re.I | re.S)
_SUBJECT_RE = re.compile(r"^subject\s*:\s*(.+)$", re.I)
_ENCLOSURE_RE = re.compile(
    r"^enclosures?\s*:\s*(?:\(i\)\s*)?(?:a press release dated .*?\d{4},?\s*)?(.+)$", re.I | re.S,
)
_REGISTRANT_RE = re.compile(r"^on\s+.{3,40}?\d{4},\s+(the registrant\s+.+)$", re.I | re.S)
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z’'&.-]*")
_IMMEDIATE_RELEASE_RE = re.compile(r"^for immediate release\b", re.I)
_INVESTOR_RELATIONS_RE = re.compile(
    r"\binvestor relations\b|\bIR\b|^(?:contacts?|company contacts?|media contacts?|in taiwan|in the u\.?s\.?)\s*:?$",
    re.I,
)
# A title line may end in a company abbreviation ("ASE Technology
# Holding Co., Ltd.") without the title ending there.
_ABBREVIATION_END_RE = re.compile(r"\b(?:co|ltd|inc|corp|plc|n\.v|s\.a|s\.p\.a|a\.g)\.$", re.I)
_SHORT_LINE_WORDS = 20


def _words(line: str) -> int:
    return len(_WORD_RE.findall(line))


def _joined(lines) -> str:
    return " ".join(lines)


def find_title(lines: tuple[str, ...]) -> tuple[str, int]:
    """The block's title and the index of the line after it."""
    head = _joined(lines[:12])
    quoted = _ENTITLED_RE.search(head)
    if quoted:
        end = min(len(lines), 12)
        return quoted.group(1).strip()[:TITLE_MAX_CHARS], end
    for i, line in enumerate(lines[:12]):
        subject = _SUBJECT_RE.match(line)
        if subject:
            return subject.group(1).strip()[:TITLE_MAX_CHARS], i + 1
    first_text = _joined(lines[:6])
    enclosure = _ENCLOSURE_RE.match(first_text)
    if enclosure and not first_text.lower().startswith("enclosures:"):
        return enclosure.group(1).strip()[:TITLE_MAX_CHARS], min(len(lines), 6)
    if first_text.lower().startswith("enclosures:"):
        # Nokia: the first bulleted enclosure is the title.
        for i, line in enumerate(lines[1:6], start=1):
            item = re.sub(r"^[·•▪]\s*\|?\s*", "", line)
            if item != line:
                # An item can wrap onto the next line ("· | Changes" /
                # "in Nokia Corporation's own shares").
                # Or onto several ("· | Stock" / "Exchange Release: Nokia
                # provides …" / "new operating …"), up to the next bullet.
                j = i + 1
                while j < min(len(lines), i + 4) and lines[j][:1] not in "·•▪" and (
                    lines[j][:1].islower() or _words(item) <= 2 or not item.rstrip().endswith((".", ":"))
                ) and len(item) < 200:
                    item = f"{item} {lines[j]}"
                    j += 1
                item = re.sub(r"^stock\s+exchange\s+release\s*:\s*", "", item.strip(), flags=re.I)
                return item.strip()[:TITLE_MAX_CHARS], j
    registrant = _REGISTRANT_RE.match(_joined(lines[:5]))
    if registrant:
        text = registrant.group(1)
        return text.strip()[:TITLE_MAX_CHARS], min(len(lines), 5)

    begin = 0
    # A contact or address block at the top (ASE, ChipMOS, Camtek): the
    # title starts after its last contact line.
    # The block runs on while each contact line is at most three lines
    # after the previous one (names and firms sit between them).
    last = None
    for i, line in enumerate(lines[:25]):
        contact = _words(line) <= _SHORT_LINE_WORDS and (
            _CONTACT_RE.search(line) or _INVESTOR_RELATIONS_RE.search(line)
        )
        if contact and (last is not None or i < 6) and (last is None or i - last <= 3):
            last = i
        elif last is not None and i - last > 3:
            break
    if last is not None:
        begin = last + 1
    for i, line in enumerate(lines[:40]):
        if _IMMEDIATE_RELEASE_RE.match(line.strip()):
            begin = max(begin, i + 1)
            break
    i = begin
    while i < min(len(lines), 60):
        plain = lines[i].replace("|", " ").strip()
        short = _words(plain) <= _SHORT_LINE_WORDS
        if (
            not plain
            or _SKIP_LINE_RE.match(plain)
            or (short and (_CONTACT_RE.search(plain) or _INVESTOR_RELATIONS_RE.search(plain)))
            or _DATE_LINE_RE.match(plain)
            or _BOILERPLATE_PARAGRAPH_RE.match(plain)
            or _words(plain) < 1
        ):
            i += 1
            continue
        parts = [plain]
        end = i + 1
        while end < len(lines) and len(" ".join(parts)) < 160:
            nxt = lines[end].replace("|", " ").strip()
            if (
                not nxt
                or _DATELINE_RE.search(nxt)
                or nxt[:1] in "·•▪●"
                or _NUMBERED_ITEM_RE.match(nxt)
                or (nxt.endswith(",") and _words(nxt) <= 2)
                or (parts[-1].endswith((".", ":", ";")) and not _ABBREVIATION_END_RE.search(parts[-1]))
                or _CONTACT_RE.search(nxt)
                or _words(nxt) > 14
            ):
                break
            parts.append(nxt)
            end += 1
        title = " ".join(parts)
        if _words(title) >= 4:
            return title[:TITLE_MAX_CHARS], end
        i = end
    return "", 0


# --- lexicon ---------------------------------------------------------------

def match_lexicon(text: str, lexicon=LEXICON, *, opening: bool = False) -> tuple[SixKClass, str] | None:
    """The first (class, term label) whose term matches `text`. On an
    opening, the title-only classes and terms are left out."""
    for six_k_class, terms in lexicon:
        if opening and six_k_class.key in TITLE_ONLY_CLASSES:
            continue
        for label, pattern in terms:
            if opening and label in TITLE_ONLY_TERMS:
                continue
            if pattern.search(text):
                return six_k_class, label
    return None


def classify_block(
    block: document_map.ContentBlock, expected: tuple[SixKClass, ...] = (),
) -> tuple[str, SixKClass, str | None, str | None]:
    """(title, class, matched term, where it matched) for one block.

    `expected` names the classes a supporting document of this 6-K is
    likely to be (see classify_map). Their terms are tried first, on the
    title and then on the opening, before the whole lexicon is."""
    if block.kind == document_map.KIND_OVERSIZED or not block.lines:
        return "", NOT_READ, None, None
    title, _ = find_title(block.lines)
    limit = OPENING_CHARS
    if _RESOLUTIONS_TITLE_RE.search(title):
        # A board's resolutions usually include convening the meeting and
        # approving the statements; an appropriation among them is the
        # event (fpi-coverage §3.1, TSMC 0001046179-26-000797).
        limit = RESOLUTIONS_OPENING_CHARS
        expected = expected or (CAPEX_PLAN,)
    opening = _joined(block.lines)[:limit]
    passes = []
    if expected:
        passes.append(tuple(entry for entry in LEXICON if entry[0] in expected))
    passes.append(LEXICON)
    for lexicon in passes:
        hit = match_lexicon(title, lexicon) if title else None
        if hit:
            return title, hit[0], hit[1], "title"
        hit = match_lexicon(opening, lexicon, opening=True)
        if hit:
            return title, hit[0], hit[1], "opening"
    return title, UNKNOWN, None, None


def classify_map(six_k_map: document_map.SixKDocumentMap, form: str) -> tuple[Announcement, ...]:
    """One Announcement per content block of a mapped 6-K, in map order.
    A map that is not `mapped` has no announcements."""
    if six_k_map.status != document_map.STATUS_MAPPED:
        return ()
    amended = (form or "").strip().upper() == "6-K/A"
    announcements: list[Announcement] = []
    primaries: list[Announcement] = []   # first block of each document
    for index, block in enumerate(six_k_map.blocks, start=1):
        earlier = [
            a for a in primaries
            if a.source_document != block.filename and a.attached_to is None and a.content_class in _SUPPORTING
        ]
        expected = _SUPPORTING[earlier[0].content_class] if earlier else ()
        title, six_k_class, term, where = classify_block(block, expected)
        attached_to = None
        if earlier and (six_k_class is NOT_READ or six_k_class.key in _ATTACHES[earlier[0].content_class]):
            attached_to = earlier[0].announcement_index
        elif six_k_class is NOT_READ:
            others = [a for a in primaries if a.source_document != block.filename and a.attached_to is None]
            attached_to = others[0].announcement_index if others else None
        class_key, category = six_k_class.key, six_k_class.category
        if amended and six_k_class not in (UNKNOWN, NOT_READ):
            class_key, category = AMENDMENT_KEY, f"amended_{six_k_class.category or six_k_class.key}"
        announcement = Announcement(
            announcement_index=index,
            source_document=block.filename,
            document_type=block.doc_type,
            document_role=block.role,
            block_kind=block.kind,
            block_ordinal=block.ordinal,
            split_marker=block.split_marker,
            title=title,
            class_key=class_key,
            category=category,
            matched_term=term,
            matched_in=where,
            attached_to=attached_to,
            content_class=six_k_class.key,
        )
        announcements.append(announcement)
        if block.ordinal == 1:
            primaries.append(announcement)
    return tuple(announcements)

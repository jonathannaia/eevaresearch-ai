"""Signals materiality classification (design/DECISIONS.md) — pure,
deterministic, no I/O, no LLM, no opaque ranking score. Classifies an
already-admitted issuer or editorial item into exactly one
NewsMaterialityTier (HIGH_SIGNAL/WATCHLIST/BACKGROUND), reusing the same
word-boundary keyword-matching discipline
src.data_access.daily_news.editorial_matching already established for
this codebase (fixed, curated, narrow phrase tables — never a bare
overloaded single word).

Called only at story-construction time by daily_news_pipeline.py and
editorial_pipeline.py, for a NEW item being discovered right now — never
against an already-persisted story. This module never reclassifies
existing data; NewsStory.materiality_tier/EditorialStory.materiality_tier
stay None (see NewsMaterialityTier's own docstring) for every record
persisted before this module existed, by design, until a separate,
explicitly-approved backfill decision is made.

Deliberately never imports src.models.models — only
src.models.daily_news_models and source_registry.SourceCategory (both
already Daily-News-owned) — same scope-guard discipline as every other
module in this package (see tests/test_daily_news_scope_guard.py).

Calibrated once (design/DECISIONS.md, "Calibrate Signals materiality
rules against real issuer stories") against a 154-record real-issuer-
lane sample — see that commit for the before/after report. Every rule
below reflects that calibration; nothing here was tuned against
synthetic data alone.

--- The materiality gate (approved design, any ONE qualifies) ---

A. Primary disclosure:
   A1. Regulatory filing (SourceClass.REGULATORY_FILING, or editorial
       SourceCategory.OFFICIAL_FILING).
   A2. Actual (not scheduled) formal earnings/results materials — see
       "Earnings vs. scheduling" below.
   A3. Formal government/regulatory action — editorial
       SourceCategory.REGULATOR/REGULATOR_EXCHANGE/EXCHANGE qualifies by
       category alone (these sources' own admission policy already
       restricts them to regulator/exchange press releases); GOVERNMENT_
       POLICY/GOVERNMENT_PROCUREMENT additionally requires a formal-
       action keyword anchor (reusing the same "narrow source, still
       needs a topical anchor" discipline editorial_pipeline.py already
       applies to the NIST source specifically).
   A4. An explicit, material dividend action (initiated, suspended,
       resumed, materially raised, materially cut, or special) — see
       "Capital allocation" below. The action language itself is the
       qualifying signal; no separate dollar figure is required, since
       e.g. suspending a dividend is inherently material regardless of
       whether a specific amount is stated.
B. Quantified change: a materiality-anchor keyword (capacity, backlog,
   shipment, capex, financing, contract, a deploy*/deployment* form,
   order, revenue, guidance, pricing, ...) co-occurring with a real
   number/currency/percentage/unit pattern — suppressed when survey/
   research language is present (see "Survey statistics" below).
B2. Quantified capital return: a new/expanded buyback, share/stock
   repurchase, or tender-offer term co-occurring with a real number —
   same shape as Gate B, kept as its own separate anchor list so a bare
   capital-return mention can never combine with an unrelated taxonomy
   match to bypass the quantification requirement (see "Capital
   allocation" below).
C. Taxonomy-anchored consequence: a relevance-taxonomy phrase match
   (semiconductors & equipment; AI compute & data-center infrastructure;
   memory/networking/power/cooling/packaging; wafers/materials/critical
   minerals/manufacturing capacity; capital allocation/policy/trade
   controls/supply-chain) AND a materiality-anchor keyword, EXCLUDING the
   deploy-family (see "Deployment qualification" below) — same list as
   Gate B otherwise, without requiring the numeric pattern — also
   suppressed when survey/research language is present.
D. Credible editorial reporting: editorial SourceCategory.
   INDEPENDENT_NEWS, a substantive excerpt (not a one-line blurb), and
   fact-attribution language (confirmed/disclosed/revealed/filed/
   obtained documents/according to a regulatory filing/...) — a
   deterministic proxy for "new attributable facts," not true NLP fact
   extraction; documented here as a known approximation, not overclaimed
   precision.

Zero gate hits -> the item can never reach HIGH_SIGNAL (a hard, tested
invariant — see tests/test_daily_news_materiality_classification.py::
test_zero_gate_item_can_never_reach_high_signal). Among zero-gate items,
in priority order: on-taxonomy (Gate C's phrase match fired, but no
anchor) -> WATCHLIST; a capital-return mention with no qualifying action
or magnitude -> WATCHLIST; an earnings-shaped item disqualified only by
scheduling language -> WATCHLIST; otherwise -> BACKGROUND.

--- Deployment qualification (calibration finding) ---
Every deploy-family word (deploy/deploys/deployed/deploying/deployment/
deployments) fully qualifies for Gate B (a real number/currency/percent/
unit must co-occur — "Deploy Up to 2 Gigawatts", "Deploy up to 2.8 GW").
It is deliberately EXCLUDED from Gate C's taxonomy-pairing, because
Gate C never requires a number: generic product-positioning copy
("Cisco Secure AI Factory... Makes AI Easier to Deploy and Secure")
paired too readily with an incidental taxonomy match ("data center")
and nothing else, with zero quantification anywhere in the text. The
AMD/Anthropic and Bloom Energy/Oracle gigawatt-scale partnerships both
still reach HIGH_SIGNAL — via Gate B alone, since both name a real
quantity — while the Cisco item correctly falls to WATCHLIST (on-
taxonomy, no qualifying anchor).

--- Earnings vs. scheduling (calibration finding) ---
The original Gate A2 matched the bare phrase "financial results"
regardless of tense, so an investor-relations save-the-date notice
("AMD to Report Fiscal Second Quarter 2026 Financial Results") was
indistinguishable from an actual disclosure ("AMD Reports Second
Quarter 2026 Financial Results") — in the calibration sample, roughly
37% of all High Signal items were pure scheduling notices. Fixed by
requiring an _EARNINGS_KEYWORDS hit to NOT be accompanied by
_SCHEDULING_KEYWORDS, unless an unambiguous actual-disclosure phrase
(a "reports/reported {Nth} quarter" form, which real IR usage never
applies to a future event) is also present. A disqualified-by-
scheduling earnings item still lands in Watchlist, not Background.

--- Survey statistics (calibration finding) ---
Gate B/C's generic anchor+number / anchor+taxonomy co-occurrence check
does not care WHOSE number it is — in the calibration sample this let
third-party industry-survey statistics quoted inside a company's own
marketing post ("67% believe...", "New Splunk Research Reveals...")
satisfy the gate exactly like a real issuer disclosure. Fixed by
suppressing Gates B and C specifically (never A/A2/A4/B2 — the narrower,
harder-to-fool gates) when survey/research language is detected. A
story containing survey language can still reach High Signal via any of
those narrower gates — e.g. NVIDIA's real $500B financing-platform
announcement is untouched by this, since it triggers via Gate B's
"financing" anchor with zero survey-language present.

--- Capital allocation (calibration finding) ---
The original classifier had no dividend/buyback/repurchase vocabulary
at all, so six real capital-return announcements in the calibration
sample — including a $1B buyback — landed in Background. Fixed with
three distinct paths, deliberately NOT sharing a keyword list with the
general Gate B/C taxonomy-anchor mechanism (a bare "capital allocation"
taxonomy hit pairing with a bare "buyback"/"dividend" mention would
otherwise bypass the quantification requirement entirely):
  - An explicit material dividend ACTION phrase (suspend/resume/raise/
    cut/initiate/special) -> Gate A4, unconditionally (the action itself
    is material, no number needed).
  - A buyback/repurchase/tender-offer TERM co-occurring with a real
    number -> Gate B2 (mirrors Gate B's own anchor+number shape exactly,
    on its own separate, non-taxonomy-paired anchor list).
  - A bare capital-return MENTION with neither a qualifying action nor a
    number (e.g. "declares quarterly dividend", an unquantified buyback
    authorization) -> Watchlist, never Background and never High
    Signal — routine capital-return news is real and worth surfacing,
    just not material enough for the default feed.

--- Low-signal formats (Signals quality pass, 2026-09-18) ---
A HEADLINE that clearly announces a low-signal format — an IR/
conference attendance notice, an award/ranking/recognition, a sports
or venue sponsorship, a careers/CSR/community program, consumer
gaming, or a "report finds"/survey statistic — blocks the WEAK paths
only: Gate C,
Gate D, and the on-taxonomy Watchlist fallback. The hard gates (A, A2,
A4, B, B2 — results, dividend actions, quantified change/deals,
quantified buybacks) are never affected, so e.g. NVIDIA's blog-hosted
$500B financing-platform announcement still reaches High Signal via
Gate B. Two further shapes block the weak paths ONLY when the headline
carries no concrete development (a launch, result, contract, milestone,
process advance, partnership, or a number): presentation/showcase/venue
framing ("keynote", "showcases", "at Hot Chips 2026") and, on the
issuer lane only, generic essay headlines ("[AI Ecosystem] ...",
"Why ...", "How ..."). So "Intel Foundry Details Process Milestones ...
at VLSI Symposium" keeps its normal tier, and a blog-hosted technical
post is never demoted for where it is hosted. Matched against the
headline only, never the excerpt: real
release bodies routinely mention a conference call, a trade-show demo,
or a careers page in boilerplate, and that must never demote them. An
ambiguous item that matches no format stays exactly where it was.

--- Positive recall (issuer lane only, headline only, 2026-09-18) ---
Three narrow additions for material company events the gates above
missed, evaluated only when the item names its issuer and carries no
low-signal format, rumor/negation, or interview framing:
  - A definitive transaction ("to acquire", "completes acquisition of",
    "signs definitive agreement to merge", "to be acquired by") ->
    HIGH_SIGNAL. Hedged language ("in talks", "explores", "may
    acquire", "terminates") and partial/minority stakes never qualify.
  - A commitment/deal term (invest, commit, partnership, agreement,
    contract, order, financing, supply, ...) or an issuer-specific
    government/industrial-policy award (CHIPS Act, government/state
    grant, subsidy, public incentive, ministry or Department of
    Commerce funding) with a headline currency amount at or above that
    currency's floor (100 million for $/€/£; 10 billion for ¥) ->
    HIGH_SIGNAL, unless the headline is CSR/social-impact framed
    (foundation, philanthropy, donation, charity, scholarship,
    community, education, sustainability, relief, humanitarian, ...)
    or survey content. A bare "grant" without public-policy context,
    and vague partnership language without an amount, never qualify.
  - A full/volume/mass production or shipping milestone -> WATCHLIST,
    never HIGH_SIGNAL, and only where the item would otherwise be
    BACKGROUND.
The editorial lane is unchanged: its headlines include market
forecasts ("AI investment to hit $1 trillion") that are not
company-specific.

--- Issuer naming (issuer lane only, Signals quality pass) ---
classify_issuer_story() accepts the assigned issuer's name forms; when
supplied and neither the headline nor the excerpt names the issuer, the
item is BACKGROUND ("issuer_not_named") regardless of any gate — an
official feed occasionally carries a partner's or a third party's
release that is not about the issuer at all. A source bound to one
issuer (its own IR feed, source_registry.DailyNewsSourceEntry.
issuer_bound) carries nothing else, and its headlines rarely repeat the
company's name ("Notice Regarding Revisions to Earnings Forecast"), so
for those sources alone the check is skipped (source_is_issuer_bound).

--- Timely-disclosure phrasing (issuer lane only, headline only,
2026-12-15) ---
Japanese companies title their English timely disclosures in a fixed
house style the gates above mostly miss ("Consolidated Results for the
First Half ...", "Notice Regarding Revisions to Earnings Forecast",
"Announcement of Changes in Representative Directors"). Grounded in
the first 35 items of the seven Japan IR feeds (design/DECISIONS.md):
  - HIGH_SIGNAL: consolidated results / consolidated financial report;
    revision of an earnings or dividend forecast; change of
    representative directors or a new management structure; merger,
    absorption-type merger, company split or share exchange with an
    outside company.
  - WATCHLIST: a decision to repurchase or acquire own shares; a
    dividend payout; early redemption of notes or bonds.
  - BACKGROUND, before any gate: a status or results report on an own-
    share acquisition, a completion or cancellation of treasury shares,
    and a scheduled date for a results announcement. These are routine
    follow-ups to an event already disclosed (or still to come). Also a
    merger with a wholly owned subsidiary: internal to the group.
  - WATCHLIST as a cap, before any gate (2026-12-16): a reorganization
    or organizational change, a change in major shareholder, expected
    or recorded extraordinary gains or losses, and an update on an
    acquisition announced earlier. Not applied when the headline also
    carries a High event (_headline_carries_high_event).
  - Added 2026-12-16 after the live Japan backtest:
    - HIGH before any gate: a material weakness, a disclaimer of
      opinion, an impairment loss, an extraordinary loss.
    - HIGH: a capital investment or acquisition of fixed assets; a new
      listing (an F-1/S-1, a public listing, a listing on an exchange).
    - WATCHLIST as a cap: a forecast that is not a revision; a
      preliminary sales- or shipment-figures report.
    - "Financial announcement" counts as results; its date notice is
      Background.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from src.data_access.daily_news.source_registry import SourceCategory
from src.models.daily_news_models import NewsMaterialityTier, SourceClass

# --- Relevance taxonomy (5 buckets, design/DECISIONS.md) ---
# Same discipline as editorial_matching.THEME_KEYWORDS: exact, approved,
# narrow standalone terms or required multi-word compounds only — never
# a bare overloaded single word. Deliberately its own, separate table
# from THEME_KEYWORDS (that table is curated/approved for a different
# purpose — editorial admission — and this module never modifies it).
# Matched with plural_safe=True (see _boundary_pattern) so e.g. "GPU"
# also matches "GPUs" — a real word boundary is still required on both
# ends, so this can never create a substring match inside an unrelated
# word (calibration finding: "AMD Instinct MI450 Series GPUs" was
# missed because "GPU" alone didn't match its own plural).
TAXONOMY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "semiconductors_and_equipment": (
        "semiconductor", "semiconductors", "wafer fab", "foundry",
        "chip fabrication", "lithography", "EUV", "semiconductor equipment",
        "wafer fabrication equipment", "etch equipment", "deposition equipment",
        "chipmaker",
    ),
    "ai_compute_and_data_center": (
        "AI data center", "AI infrastructure", "AI chip", "AI accelerator",
        "AI cloud", "GPU cluster", "hyperscaler capex", "data center capex",
        "data center", "AI compute", "inference cluster", "training cluster",
        "GPU shortage", "GPU supply", "GPU", "CUDA",
    ),
    "memory_networking_power_cooling_packaging": (
        "HBM", "DRAM", "NAND flash", "NAND chip", "memory chip", "DDR5",
        "high-bandwidth memory", "networking switch", "optical transceiver",
        "co-packaged optics", "advanced packaging", "chiplet",
        "liquid cooling", "data center power", "power delivery",
        "substation capacity", "transformer capacity", "grid interconnect",
    ),
    "wafers_materials_manufacturing_capacity": (
        "wafer supply", "silicon wafer", "critical minerals", "rare earth",
        "photoresist", "specialty gas", "manufacturing capacity",
        "fab capacity", "new fab", "capacity expansion", "wafer capacity",
    ),
    "capital_policy_trade_controls_supply_chain": (
        "export control", "entity list", "CHIPS Act", "trade restriction",
        "tariff", "supply chain constraint", "supply chain disruption",
        "capital allocation", "capex guidance", "financing round",
    ),
    # Space taxonomy route (Signals admission/materiality precision
    # fix, design/SIGNALS_ADMISSION_MATERIALITY_CALIBRATION_2026_09_15.md
    # Rule/P2) — a deliberate, separate bucket from editorial_matching.
    # THEME_KEYWORDS' own `space` theme list (same "own, separate table"
    # discipline this module's docstring already establishes — see
    # TAXONOMY_KEYWORDS' own comment above). Narrow, multi-word compound
    # phrases only — never a bare "space"/"satellite" — so this can
    # never fire on routine personnel/leadership text or broad aerospace
    # commentary on its own; Gate C still requires a co-occurring
    # materiality anchor (contract/order/capacity/financing/expansion/
    # etc. — see _TAXONOMY_PAIRING_ANCHOR_KEYWORDS), so a bare mission/
    # spacecraft mention with no anchor still lands at Watchlist at
    # most, exactly like every other taxonomy bucket.
    "space_missions_and_launch": (
        "satellite launch", "rocket launch", "orbital launch", "launch vehicle",
        "spacecraft", "spacecraft platform", "space station", "satellite constellation",
        "ground segment", "satellite capacity", "launch contract",
        "mission award", "mission selection", "space procurement",
        "launch license", "orbital slot", "payload integration",
    ),
}

# --- Materiality anchors (Gates B & C) — the change-type vocabulary the
# user's own materiality gate names verbatim. Every deploy*/deployment*
# inflection is its own entry (calibration finding: "Deploy" doesn't
# match a "deployment"-only anchor list) rather than a suffix regex, to
# keep every entry a plain, auditable literal phrase like the rest of
# this list. ---
_MATERIALITY_ANCHOR_KEYWORDS: tuple[str, ...] = (
    "capacity", "backlog", "shipment", "shipments", "capex", "financing",
    "contract", "deploy", "deploys", "deployed", "deploying", "deployment",
    "deployments", "order", "orders", "revenue",
    "pricing", "price increase", "price cut", "expansion", "investment",
    # A priced or proposed securities offering ("Proposed $15 Billion
    # Common Stock Offering"), G-H4 (2026-12-16): once High had to come
    # from the headline, the "Upsize and Pricing of $20 Billion ...
    # Offering" headline stayed High through "pricing" while its
    # "Proposed $15 Billion ..." sibling fell to Background. Compound
    # forms only (never a bare "offering": "product offering"), and Gate
    # B still needs a number in the same sentence.
    "stock offering", "share offering", "equity offering", "notes offering",
    # "guidance" is deliberately NOT a plain member of this list —
    # financial-guidance disambiguation (Signals precision follow-up,
    # design/SIGNALS_PRECISION_FOLLOWUP_RETAIL_BOILERPLATE_GUIDANCE_
    # 2026_09_16.md): the word is a genuine homonym (financial-forecast
    # sense vs. terminal/navigation/travel/instructional senses), so it
    # is added back conditionally by _matched_anchor_keywords() below,
    # never via this plain contains-any list.
)

# Consumer-deal calibration fix (design/DECISIONS.md, "Signals editorial
# lane false-positive audit"): "pricing"/"price increase"/"price cut"
# are meant to anchor a CORPORATE pricing action ("the company announced
# a price increase across its GPU lineup"), but the same three phrases
# also appear verbatim in ordinary retail deal write-ups ("marking one
# of the biggest price cuts we've seen on this configuration"), which
# routinely co-occur with a real percentage/dollar figure (Gate B's own
# numeric-magnitude requirement) purely because the deal itself has a
# discount percentage — e.g. "Save 25% ($560) on This Gaming PC" +
# "...the biggest price cuts we've seen..." satisfies Gate B (and, via
# the same three keywords, Gate C) with zero corporate materiality
# anywhere in the text. Narrow, curated retail-deal phrasings only
# (never a bare "off"/"discount"/"%" alone, which would be far too
# broad) — a genuine corporate pricing-action story essentially never
# uses "save $X"/"$X off"/"X% off" phrasing, so this never suppresses
# one. Scoped to exactly these three ambiguous anchor keywords; every
# other anchor (capacity, contract, order, revenue, ...) is unaffected,
# so a real quantified infrastructure/capex/contract event is never
# touched by this filter.
_CONSUMER_DEAL_PRICE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsave\b.{0,20}\$\d", re.IGNORECASE),
    re.compile(r"\$\d[\d,.]*\s*(off|discount)\b", re.IGNORECASE),
    re.compile(r"\d+(\.\d+)?%\s*off\b", re.IGNORECASE),
)
_CONSUMER_PRICING_ANCHOR_KEYWORDS = frozenset({"pricing", "price increase", "price cut"})


def _is_consumer_deal_price_framing(text: str) -> bool:
    return any(pattern.search(text) for pattern in _CONSUMER_DEAL_PRICE_PATTERNS)


def _strip_consumer_pricing_anchors_if_deal_framed(text: str, anchor_hits: tuple[str, ...]) -> tuple[str, ...]:
    """Drops only "pricing"/"price increase"/"price cut" from an already-
    matched anchor_hits tuple, and only when the text itself carries a
    retail-deal price framing — see this module's own "Consumer-deal
    calibration fix" comment above _CONSUMER_DEAL_PRICE_PATTERNS. A no-op
    (returns anchor_hits unchanged) whenever no deal framing is present,
    or whenever none of the three ambiguous keywords are in anchor_hits
    at all — every other anchor keyword always survives unchanged."""
    if not _is_consumer_deal_price_framing(text):
        return anchor_hits
    return tuple(hit for hit in anchor_hits if hit not in _CONSUMER_PRICING_ANCHOR_KEYWORDS)


# --- Financial-guidance disambiguation (Signals admission/materiality
# precision follow-up, design/SIGNALS_PRECISION_FOLLOWUP_RETAIL_
# BOILERPLATE_GUIDANCE_2026_09_16.md) — "guidance" is a genuine homonym:
# its financial-forecast sense ("the company narrowed its full-year
# guidance") is completely unrelated to its operational/instructional
# senses ("terminal guidance" on a weapons system, "navigation
# guidance," "travel guidance," "user guidance"). Never a broad ban on
# the word — it remains a valid anchor by default everywhere; only a
# small, curated set of disqualifying LOCAL modifiers (checked within a
# short lookback, the same proximity-window discipline already
# established for the P0 negation-aware confirmation fix) excludes one
# specific occurrence. Per-occurrence, not whole-text: a document with
# one disqualified mention ("terminal guidance") and a separate,
# genuine "reaffirmed its full-year guidance" elsewhere is correctly
# NOT suppressed by the first — mirrors _has_rumor_or_negated_
# confirmation_language()'s own per-occurrence convention above. ---
_GUIDANCE_DISQUALIFYING_MODIFIERS: tuple[str, ...] = (
    "terminal", "navigation", "travel", "safety", "operational",
    "installation", "setup", "user", "parental", "style",
)
_GUIDANCE_WORD_PATTERN = re.compile(r"\bguidance\b", re.IGNORECASE)
_GUIDANCE_DISQUALIFYING_MODIFIER_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(m) for m in _GUIDANCE_DISQUALIFYING_MODIFIERS) + r")\b", re.IGNORECASE,
)
_GUIDANCE_MODIFIER_LOOKBACK_CHARS = 25


def _has_qualifying_guidance_mention(text: str) -> bool:
    """True when at least one "guidance" occurrence in text is not
    immediately preceded (within _GUIDANCE_MODIFIER_LOOKBACK_CHARS) by
    one of _GUIDANCE_DISQUALIFYING_MODIFIERS."""
    matches = list(_GUIDANCE_WORD_PATTERN.finditer(text))
    if not matches:
        return False
    for match in matches:
        window_start = max(0, match.start() - _GUIDANCE_MODIFIER_LOOKBACK_CHARS)
        preceding = text[window_start:match.start()]
        if not _GUIDANCE_DISQUALIFYING_MODIFIER_PATTERN.search(preceding):
            return True
    return False


def _matched_anchor_keywords(text: str, keyword_pool: tuple[str, ...]) -> tuple[str, ...]:
    """keyword_pool's own contains-any check, plus "guidance" specifically
    — added back only when _has_qualifying_guidance_mention(text) is
    True (see that function's own docstring), since "guidance" is
    deliberately excluded from both _MATERIALITY_ANCHOR_KEYWORDS and its
    deploy-family-excluded sibling _TAXONOMY_PAIRING_ANCHOR_KEYWORDS.
    Every caller that previously called _contains_any(text_or_window,
    one of those two pools) directly now calls this function instead."""
    hits = _contains_any(text, keyword_pool)
    if _has_qualifying_guidance_mention(text):
        hits = hits + ("guidance",)
    return hits

# The deploy/deploys/deployed/deploying/deployment/deployments family,
# on its own, is excluded from Gate C's taxonomy-pairing (see
# _TAXONOMY_PAIRING_ANCHOR_KEYWORDS below and "Deployment qualification"
# in the module docstring) — calibration finding: generic product-
# positioning copy ("Makes AI Easier to Deploy and Secure") pairs too
# readily with an incidental taxonomy match (e.g. "data center") with no
# quantification anywhere in the text. Deploy-family anchors still fully
# qualify via Gate B, which already requires a real co-occurring number —
# a quantified deployment (capacity/power/systems/locations/investment)
# is exactly what Gate B is for.
_DEPLOY_FAMILY_KEYWORDS = frozenset({
    "deploy", "deploys", "deployed", "deploying", "deployment", "deployments",
})
_TAXONOMY_PAIRING_ANCHOR_KEYWORDS: tuple[str, ...] = tuple(
    k for k in _MATERIALITY_ANCHOR_KEYWORDS if k not in _DEPLOY_FAMILY_KEYWORDS
)

# --- Numeric/currency/unit patterns (Gate B/B2 only — an anchor alone is
# never enough; a real magnitude must co-occur). Deliberately never
# matches a bare date/quarter/year: every pattern requires a currency
# symbol or a named unit (billion/million/%/GW/MW/wafers/chips/...), so
# "Q3 Fiscal Year 2026" or "August 4, 2026" can never satisfy this on
# its own (calibration-verified — see the scheduling-notice fixtures). ---
_NUMERIC_MAGNITUDE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\$\s?\d[\d,.]*\s?(billion|million|bn|mn|b|m)\b", re.IGNORECASE),
    re.compile(r"\d+(\.\d+)?\s?(GW|MW|gigawatts?|megawatts?)\b", re.IGNORECASE),
    re.compile(r"\d+(\.\d+)?\s?%"),
    re.compile(r"\d[\d,]*\s?(thousand|million|billion)\s?(units|wafers|chips|GPUs?|servers)\b", re.IGNORECASE),
)

# --- Gate A2: formal earnings/results materials (content-based, source-
# category-independent) — see "Earnings vs. scheduling" in the module
# docstring for why this is now paired with _SCHEDULING_KEYWORDS and
# _UNAMBIGUOUS_ACTUAL_RESULT_KEYWORDS below rather than used alone. ---
_EARNINGS_KEYWORDS: tuple[str, ...] = (
    "financial results", "quarterly results", "reports fourth quarter",
    "reports third quarter", "reports second quarter", "reports first quarter",
    "full year results", "annual results", "earnings release",
    "fiscal year results", "reports quarterly", "earnings call",
    # Japanese issuers' English wording (2026-12-16, from the saved list
    # pages): "Announcement of 3rd Quarter Business Results for Fiscal
    # Year Ending ..." (TOK); "Preliminary Report on ... Non-Consolidated
    # Earnings Results" (Disco); "Financial Statements Summary for the
    # Year Ended March 31, 2026 [IFRS] (Consolidated)" (Nidec, the
    # tanshin). A results-DATE notice using any of them is caught earlier
    # (results_date_notice), so it stays Background.
    "business results", "earnings results", "financial statements summary",
    "summary of financial statements",
    # "FY2027 Q2 Financial Announcement" (TEL), "Financial announcement
    # for the second quarter ended September 30, 2026" (SCREEN). A date
    # notice in these words is results_date_notice, caught first.
    "financial announcement",
)

# A quarterly results release named in the HEADLINE in the issuer's own
# words, with the year or "record" between the quarter and "results":
# "Applied Materials Announces Third Quarter 2026 Results", "Samsung
# Electronics Announces Third Quarter 2026 Results", "Arm delivers record
# first-quarter for total revenue" (G-H4, 2026-12-16: once High had to
# come from the headline, these fell to Background on their headline).
# Headline only, never the excerpt, so it adds no excerpt-only match.
_HEADLINE_QUARTER_RESULTS_PATTERN = re.compile(
    r"\b(?:announces|reports|posts|delivers|releases)\b[^.;:]{0,40}?"
    r"\b(?:first|second|third|fourth|1st|2nd|3rd|4th)[- ]quarter\b[^.;:]{0,30}?\b(?:results|earnings|revenue)\b"
    # "Arm Holdings plc reports results for the first quarter of ...",
    # "Samsung Electronics Announces Earnings Guidance for Third Quarter
    # 2026" (its preliminary results).
    r"|\b(?:announces|reports|posts|releases)\s+(?:its\s+)?(?:results|earnings guidance)\s+for\s+(?:the\s+)?"
    r"(?:first|second|third|fourth|1st|2nd|3rd|4th)[- ]quarter\b",
    re.IGNORECASE,
)


# A notice ABOUT a results release, not the release: "KLA Announces Third
# Quarter Fiscal Year 2026 Earnings Date", "... Earnings Date and Webcast",
# "Equinix Sets Conference Call for Third-Quarter Results".
_HEADLINE_RESULTS_LOGISTICS_PATTERN = re.compile(
    r"\b(?:earnings|results|release|announcement)\s+dates?\b|\bdates?\s+(?:for|of)\b|\bconference calls?\b|"
    r"\bwebcasts?\b|\bschedul\w*\b|\bto (?:review|report|announce)\b|\bsets?\b",
    re.IGNORECASE,
)


def _earnings_hits(text: str, headline: str) -> tuple[str, ...]:
    """_EARNINGS_KEYWORDS in the text, then a quarterly results release
    named in the headline (_HEADLINE_QUARTER_RESULTS_PATTERN), never a
    notice about one (_HEADLINE_RESULTS_LOGISTICS_PATTERN)."""
    hits = _contains_any(text, _EARNINGS_KEYWORDS)
    if not hits and headline:
        if (
            _HEADLINE_QUARTER_RESULTS_PATTERN.search(headline)
            and not _HEADLINE_RESULTS_LOGISTICS_PATTERN.search(headline)
        ):
            hits = ("quarter results in headline",)
    return hits


# A future-tense/logistics signal — its presence means _EARNINGS_KEYWORDS
# alone is not enough (see _classify_core). "webcast schedule"/"earnings
# release and/& webcast schedule" (calibration finding): a "Q2 2026
# Earnings Release & Webcast Schedule" notice is itself a logistics
# announcement (when/how to tune into the real release, not the release
# itself) despite literally containing the phrase "earnings release."
_SCHEDULING_KEYWORDS: tuple[str, ...] = (
    "to report", "to announce", "will report", "will announce",
    "schedules conference call", "conference call to review", "results on",
    "webcast schedule", "earnings release and webcast schedule",
    "earnings release & webcast schedule",
)

# Real IR usage never applies "reports"/"reported {Nth} quarter" to a
# future event — an unambiguous actual-disclosure signal strong enough
# to override a coincidental _SCHEDULING_KEYWORDS match in the same text
# (e.g. a results release that also happens to mention a follow-up call).
_UNAMBIGUOUS_ACTUAL_RESULT_KEYWORDS: tuple[str, ...] = (
    "reports fourth quarter", "reports third quarter", "reports second quarter",
    "reports first quarter", "reported fourth quarter", "reported third quarter",
    "reported second quarter", "reported first quarter",
)

# --- Gate A3: formal government/regulatory action anchor — required only
# for GOVERNMENT_POLICY/GOVERNMENT_PROCUREMENT sources (same "narrow
# source, still needs a topical anchor" discipline editorial_pipeline.py
# already applies to the NIST source specifically). ---
_FORMAL_ACTION_KEYWORDS: tuple[str, ...] = (
    "rule", "ruling", "order", "sanction", "restriction", "ban", "approve",
    "approval", "license", "revoke", "enforcement", "investigation",
    "settlement", "export control", "entity list", "tariff",
    "rate decision", "policy statement", "final rule", "proposed rule",
)

# --- Gate A4: explicit, material dividend actions — the action language
# itself is material; no dollar figure required (see "Capital
# allocation" in the module docstring). Deliberately excludes routine
# "declares quarterly dividend"/"quarterly cash dividend" phrasing.
# Proximity regexes (verb ... up to 25 chars ... dividend, or the
# reverse order), not fixed literal phrases — real headlines routinely
# wedge a word between the two ("Suspends Quarterly Dividend",
# "Dividend Cut Announced"), which a rigid 2-word phrase would miss;
# still narrow (both the action word and "dividend" itself, a real word
# boundary on each, bounded proximity) — never a bare "dividend" alone. ---
_DIVIDEND_MATERIAL_ACTION_PATTERNS: dict[str, re.Pattern[str]] = {
    "dividend_initiated": re.compile(r"\b(initiates?|initiated|declares?\s+(an?\s+)?initial)\b.{0,25}\bdividends?\b", re.IGNORECASE),
    "dividend_suspended": re.compile(r"\b(suspends?|suspended|suspending)\b.{0,25}\bdividends?\b", re.IGNORECASE),
    "dividend_resumed": re.compile(r"\b(resumes?|resumed|reinstates?|reinstated)\b.{0,25}\bdividends?\b", re.IGNORECASE),
    "dividend_raised": re.compile(r"\b(raises?|raised|increases?|increased|boosts?|boosted)\b.{0,25}\bdividends?\b", re.IGNORECASE),
    "dividend_increase_noun": re.compile(r"\bdividends?\b.{0,15}\b(increase|hike)\b", re.IGNORECASE),
    "dividend_cut": re.compile(r"\b(cuts?|cut|reduces?|reduced|slashes?|slashed)\b.{0,25}\bdividends?\b", re.IGNORECASE),
    "dividend_cut_noun": re.compile(r"\bdividends?\b.{0,15}\b(cut|reduction)\b", re.IGNORECASE),
    "special_dividend": re.compile(r"\bspecial\b.{0,10}\bdividends?\b", re.IGNORECASE),
}

# --- Gate B2: capital-return terms that require a co-occurring number
# (mirrors Gate B exactly) — kept separate from _MATERIALITY_ANCHOR_
# KEYWORDS so these can never pair with an unrelated taxonomy match
# (e.g. "capital allocation") to bypass quantification; see the module
# docstring. ---
_CAPITAL_RETURN_QUANTIFIED_KEYWORDS: tuple[str, ...] = (
    "share repurchase", "stock repurchase", "buyback", "tender offer",
)

# A bare capital-return mention with no qualifying action/magnitude —
# the Watchlist-not-Background-not-High-Signal fallback (see module
# docstring).
_CAPITAL_RETURN_MENTION_KEYWORDS: tuple[str, ...] = (
    "dividend", "repurchase", "buyback", "tender offer",
)

# --- Survey/research-statistics guard — suppresses Gates B and C only
# (see "Survey statistics" in the module docstring). Narrow, curated
# phrases plus one regex for the "NN% believe/predict/..." shape real
# survey write-ups use, since the percentage itself is what would
# otherwise satisfy Gate B. ---
_SURVEY_RESEARCH_KEYWORDS: tuple[str, ...] = (
    "survey", "leaders believe", "leaders predict", "respondents",
    "research reveals", "report finds", "according to research",
    "industry estimate", "new research",
)
_SURVEY_PERCENTAGE_PATTERN = re.compile(r"\d+%\s*(believe|predict|expect|say|plan to|report that)", re.IGNORECASE)

# --- Low-signal formats (see "Low-signal formats" in the module
# docstring). Headline-only, weak-path-only. Each pattern was taken from
# a real item in the 154-record issuer-lane sample; broad single words
# that also carry a material sense ("award" as in "awarded a contract",
# "racing" as in "racing to build") are deliberately absent. ---
_LOW_SIGNAL_HEADLINE_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    # Pure attendance/IR-calendar notices — there is never a concrete
    # development inside "to present at ..." or "... with the financial
    # community", so these demote unconditionally.
    "event_appearance": (
        re.compile(r"\bto (?:present|participate|speak) at\b", re.IGNORECASE),
        re.compile(r"\bparticipate in\b[^.]{0,60}\b(?:conferences?|events?|summit)\b", re.IGNORECASE),
        re.compile(r"\b(?:investor|financial) (?:conferences?|community)\b", re.IGNORECASE),
        re.compile(r"\b(?:webinar|livestream|fireside chat)\b", re.IGNORECASE),
    ),
    "award_or_recognition": (
        re.compile(r"\bmagic quadrant\b", re.IGNORECASE),
        re.compile(r"\bbest of show\b", re.IGNORECASE),
        re.compile(r"\bwins?\b[^.]{0,60}\bawards?\b", re.IGNORECASE),
        re.compile(r"\bnamed\b[^.]{0,80}\b(?:list|leader|best|top|most|lighthouse|winner)\b", re.IGNORECASE),
        re.compile(r"\b(?:tops|ranks?|ranked)\b[^.]{0,60}\b(?:list|ranking)\b", re.IGNORECASE),
        re.compile(r"\bmost trustworthy\b", re.IGNORECASE),
        re.compile(r"\bbest (?:ceos?|places to work|employers?|workplaces?)\b", re.IGNORECASE),
        re.compile(r"\bpositioned as a leader\b", re.IGNORECASE),
    ),
    "sponsorship": (
        re.compile(r"\bofficial\b[^.]{0,60}\bpartner\b", re.IGNORECASE),
        re.compile(r"\b(?:golf|championships?|kentucky derby|olympic games|world cup|motorsport|formula (?:1|one))\b", re.IGNORECASE),
    ),
    "careers_or_community": (
        re.compile(r"\bcareers?\b", re.IGNORECASE),
        re.compile(r"\b(?:scholarships?|internships?|apprenticeships?|workforce development)\b", re.IGNORECASE),
        re.compile(r"\b(?:feeding america|food banks?|non-?profits?|charit(?:y|able)|philanthrop\w*|volunteer\w*)\b", re.IGNORECASE),
    ),
    "consumer_gaming": (
        re.compile(r"\bgeforce now\b", re.IGNORECASE),
        re.compile(r"\bgamers?\b", re.IGNORECASE),
        re.compile(r"\b(?:pc|new|blockbuster|aaa|video) games?\b", re.IGNORECASE),
        re.compile(r"\bgames? coming to\b", re.IGNORECASE),
        re.compile(r"\b(?:gaming bundle|gamer days|gamescom)\b", re.IGNORECASE),
    ),
    "survey_or_report": (
        re.compile(r"\b(?:\d+|one|two|three|four|five|six|seven|eight|nine) in (?:10|ten)\b", re.IGNORECASE),
    ),
}

# Presentation/showcase/venue framing — demotes ONLY when the headline
# carries no concrete development (see _has_concrete_development): a
# process milestone, launch, contract, or result that merely happens to
# be announced at a conference keeps its normal classification.
_PRESENTATION_OR_VENUE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bkeynote\b", re.IGNORECASE),
    re.compile(r"\bshowcas(?:e|es|ing)\b", re.IGNORECASE),
    # Capitalized event name + year ("at AI Infra Summit 2026", "at Hot
    # Chips 2026") or an event-type noun ("at VLSI Symposium");
    # case-sensitive on purpose.
    re.compile(r"\bat (?:the )?(?:[A-Z][\w&'.-]*\s+){1,4}20\d\d\b"),
    re.compile(r"\bat (?:the )?(?:[A-Z][\w&'.-]*\s+){0,4}(?:Summit|Symposium|Conference|Expo|Congress|Forum)\b"),
    re.compile(r"^[A-Z][\w&'.-]*(?:\s+[A-Z][\w&'.-]*){0,3}\s+20\d\d:"),
)

# Issuer lane only: generic thought-leadership/essay headline shapes.
# Never applied to the editorial lane, where "Why ..."/"How ..." headlines
# are ordinary analysis journalism. Hosting (e.g. a blogs.* domain) is
# deliberately NOT a signal — companies publish real technical and
# product news on their blogs. Demotes only without a concrete
# development, like the presentation/venue patterns above.
_ISSUER_ESSAY_HEADLINE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^\[[^\]]{2,60}\]"),  # "[AI Ecosystem] ...", "[AI Infrastructure Insight] ..."
    re.compile(r"^(?:Why|How|What)\b"),
    re.compile(r"\bthe future of\b", re.IGNORECASE),
)

# Concrete-development markers: launches/availability, results and
# records, contracts/orders/deals, milestones and process/yield advances,
# partnerships, acquisitions, production. Presentation verbs (outlines,
# discusses, showcases, highlights, details) are deliberately absent —
# they describe the talk, not a development.
_CONCRETE_DEVELOPMENT_PATTERN = re.compile(
    r"\b(?:launch(?:es|ed|ing)?|introduc(?:es|ed|ing)|unveil(?:s|ed|ing)?|releas(?:es|ed|ing)|announc(?:es|ed|ing)|"
    r"availab(?:le|ility)|ships?|shipped|shipping|(?:in|mass|volume|full) production|milestones?|breakthroughs?|"
    r"achiev(?:es|ed)|records?|first|contracts?|orders?|agreements?|acqui\w+|partners?|partnerships?|"
    r"collaborat\w+|results|process(?:es)?|nodes?|yields?|tape[- ]?outs?|deliver(?:s|ed|ing)?|expands?|"
    r"invest(?:s|ed|ment)?|deploy\w*|adopts?)\b",
    re.IGNORECASE,
)


def _has_concrete_development(headline: str) -> bool:
    return bool(_CONCRETE_DEVELOPMENT_PATTERN.search(headline)) or _has_numeric_magnitude(headline)


def _low_signal_format_hit(headline: str, *, issuer_lane: bool) -> str | None:
    """The first matching low-signal format as "<kind>:<matched text>",
    or None. Headline-only by design — see the module docstring."""
    headline = (headline or "").strip()
    if not headline:
        return None
    for kind, patterns in _LOW_SIGNAL_HEADLINE_PATTERNS.items():
        for pattern in patterns:
            match = pattern.search(headline)
            if match:
                return f"{kind}:{match.group(0).strip().lower()}"
    if _contains_any(headline, _SURVEY_RESEARCH_KEYWORDS):
        return f"survey_or_report:{_contains_any(headline, _SURVEY_RESEARCH_KEYWORDS)[0]}"
    concrete = _has_concrete_development(headline)
    if not concrete:
        for pattern in _PRESENTATION_OR_VENUE_PATTERNS:
            match = pattern.search(headline)
            if match:
                return f"event_appearance:{match.group(0).strip().lower()}"
        if issuer_lane:
            for pattern in _ISSUER_ESSAY_HEADLINE_PATTERNS:
                match = pattern.search(headline)
                if match:
                    return f"issuer_essay:{match.group(0).strip().lower()}"
    return None


# --- Positive recall (issuer lane, headline only — see "Positive recall"
# in the module docstring). Never evaluated for issuer_not_named, a
# low-signal format, rumor/negation, or interview framing. ---
_DEFINITIVE_TRANSACTION_PATTERN = re.compile(
    r"\b(?:to acquire|acquires|has acquired|agrees? to acquire|completes? (?:the |its )?acquisition of|"
    r"announces? (?:the |its )?acquisition of|signs? (?:a )?definitive agreement to (?:acquire|merge|be acquired)|"
    r"to merge with|to be acquired by|agrees? to be acquired)\b",
    re.IGNORECASE,
)
# Hedged or non-definitive deal language. Modal verbs are matched only
# directly before a deal verb, so the month "May" never blocks a real
# "Completes Acquisition in May".
_TRANSACTION_HEDGE_PATTERN = re.compile(
    r"\b(?:in talks|explor(?:e|es|ing)|consider(?:s|ing)?|weighs?|plans? to|seeks? to|bids?|offer to|not|"
    r"no longer|terminat\w*|abandon\w*|withdraw\w*|cancel\w*|calls? off|"
    r"(?:may|might|could)\s+(?:acquire|buy|merge|be acquired))\b",
    re.IGNORECASE,
)
# A partial or minority holding is not a definitive acquisition.
_PARTIAL_STAKE_PATTERN = re.compile(r"\b(?:stakes?|minority interest|equity interest)\b", re.IGNORECASE)
_COMMITMENT_TERM_PATTERN = re.compile(
    r"\b(?:invest(?:s|ed|ing|ment|ments)?|commit(?:s|ted|ment|ments)?|partnership|agreement|deal|contract|"
    r"orders?|financ(?:e|es|ing)|fund(?:s|ed|ing)?|supply)\b",
    re.IGNORECASE,
)
# A money award ("... Program with $876 Million Award", L3Harris), G-H4
# 2026-12-16: once High had to come from the headline, it needs a
# headline gate. Tried last, so a CHIPS Act award keeps its "chips act"
# reason; the currency floor still applies.
_AWARD_TERM_PATTERN = re.compile(r"\b(?:awards?|awarded)\b", re.IGNORECASE)
# A capital project named with its money ("Applied Materials Unveils $5
# Billion EPIC Center in Silicon Valley"), G-H4 2026-12-16. Tried last;
# the currency floor still applies.
_CAPITAL_PROJECT_TERM_PATTERN = re.compile(
    r"\b(?:fabs?|facilit(?:y|ies)|plants?|campus(?:es)?|cent(?:er|re)s?|headquarters)\b", re.IGNORECASE,
)
# Issuer-specific government/industrial-policy awards qualify as a
# commitment term. A bare "grant" does not — only one with explicit
# public-policy context (CHIPS Act, a government/federal/state grant, a
# subsidy, a public incentive, ministry or Department of Commerce funding).
_POLICY_AWARD_PATTERN = re.compile(
    r"\b(?:CHIPS(?: and Science)? Act|(?:government|federal|state|national|public) (?:grants?|funding|awards?)|"
    r"subsid(?:y|ies)|(?:government|federal|state|public|tax) incentives?|incentive package|ministry|"
    r"department of commerce|commerce department)\b",
    re.IGNORECASE,
)
# CSR/social-impact framing never qualifies as a quantified commitment —
# checked AFTER a policy award is recognised, so charitable language
# always wins (a "CHIPS Act workforce development grant" stays excluded).
_CSR_IMPACT_PATTERN = re.compile(
    r"\b(?:foundation|philanthrop\w*|donat(?:e|es|ed|ing|ion|ions)|charit(?:y|ies|able)|non-?profits?|"
    r"scholarships?|community|communities|education(?:al)?|workforce development|sustainability|"
    r"social[- ]impact|relief|humanitarian)\b",
    re.IGNORECASE,
)
_CURRENCY_AMOUNT_PATTERN = re.compile(
    # "USD 1 Billion" / "US$1 billion" are dollars too (G-H4, 2026-12-16:
    # "Samsung To Invest USD 1 Billion in AI Infrastructure Company Helix"
    # was not read as money from its headline).
    r"(?P<currency>US\$|USD\s|[$£€¥])\s?(?P<number>\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s?(?P<unit>billion|million|bn|mn|b|m)?\b",
    re.IGNORECASE,
)
_CURRENCY_UNIT_MULTIPLIERS = {"billion": 1e9, "bn": 1e9, "b": 1e9, "million": 1e6, "mn": 1e6, "m": 1e6}
# Per-currency floors, in that currency's own units: 100 million for
# $/€/£; 10 billion for ¥ (roughly the same order of magnitude — ¥100
# million is under $1 million). A currency not listed here never counts.
_COMMITMENT_AMOUNT_FLOORS: dict[str, float] = {"$": 1e8, "€": 1e8, "£": 1e8, "¥": 1e10}
_PRODUCTION_MILESTONE_PATTERN = re.compile(
    r"\b(?:(?:in|enters?|begins?|starts?|reach(?:es)?)\s+(?:full|volume|mass)\s+production|"
    r"(?:now|begins?|starts?) shipping)\b",
    re.IGNORECASE,
)


def _headline_currency_amount(headline: str) -> str | None:
    """The first currency amount in the headline that meets its own
    currency's floor (_COMMITMENT_AMOUNT_FLOORS), written with a unit word
    or as a full comma-grouped figure, or None. A magnitude check, not a
    valuation — no exchange-rate conversion."""
    for match in _CURRENCY_AMOUNT_PATTERN.finditer(headline):
        currency = match.group("currency")
        floor = _COMMITMENT_AMOUNT_FLOORS.get("$" if currency.upper().startswith("US") else currency)
        if floor is None:
            continue
        value = float(match.group("number").replace(",", ""))
        value *= _CURRENCY_UNIT_MULTIPLIERS.get((match.group("unit") or "").lower(), 1.0)
        if value >= floor:
            return match.group(0).strip()
    return None


def _definitive_transaction_hit(headline: str) -> str | None:
    match = _DEFINITIVE_TRANSACTION_PATTERN.search(headline)
    if not match or _TRANSACTION_HEDGE_PATTERN.search(headline) or _PARTIAL_STAKE_PATTERN.search(headline):
        return None
    return match.group(0).lower()


# A unit quantity in the headline (2026-12-17): "AWS and NVIDIA to
# Deliver 2 Million Additional GPUs ..." names a quantified business
# event as surely as a dollar amount does. Units: GPUs, chips, wafers,
# units, satellites, shipments, and energy (MW/GW/TWh/MWh/GWh). Up to
# two words may stand between the number and the unit ("2 Million
# Additional GPUs"). Never a size, a node or a model number ("3 nm
# chips", "300 mm wafers", "MI450 GPUs", "Restricted Stock Units"), and
# never a bare year ("CES 2026 Chips"). A contract award with no amount
# stays where it was: a count of launches or missions is not a unit.
_HEADLINE_UNIT_QUANTITY_PATTERN = re.compile(
    r"(?<![\w.,])(?P<num>\d[\d,]*(?:\.\d+)?)(?:\s*(?P<scale>thousand|million|billion|[km])\b)?"
    r"(?P<between>(?:\s+[A-Za-z][\w-]*){0,2}?)\s+(?P<unit>GPUs?|chips|wafers|units|satellites|shipments)\b"
    r"|(?<![\w.,])\d[\d,]*(?:\.\d+)?\s?(?P<energy>GW|MW|TWh|GWh|MWh|gigawatts?|megawatts?|terawatt[- ]hours?)\b",
    re.IGNORECASE,
)
_UNIT_QUANTITY_BLOCKING_WORDS = frozenset({
    "nm", "mm", "millimeter", "millimeters", "millimetre", "millimetres", "inch", "inches",
    "layer", "layers", "high", "business", "operating", "reporting", "stock", "share",
    "restricted", "performance",
})
_YEAR_PATTERN = re.compile(r"(?:19|20)\d\d")
# A program identifier is a name, not a quantity (2026-12-17): "SDA
# Tranche 3 Missile Tracking Satellites", "Phase 2", "Block 5", "Gen 4",
# "Mission 7", "Batch 3", "Lot 12", "Series 9".
_PROGRAM_IDENTIFIER_BEFORE_PATTERN = re.compile(
    r"\b(?:tranche|phase|block|gen|generation|mission|batch|lot|series)\s*[#-]?\s*$", re.IGNORECASE,
)


def _headline_unit_quantity_hit(headline: str) -> str | None:
    """The unit of the first real unit quantity in the headline, or None."""
    if not headline:
        return None
    for match in _HEADLINE_UNIT_QUANTITY_PATTERN.finditer(headline):
        if _PROGRAM_IDENTIFIER_BEFORE_PATTERN.search(headline[:match.start()]):
            continue
        if match.group("energy"):
            return match.group("energy")
        if not match.group("scale") and _YEAR_PATTERN.fullmatch(match.group("num")):
            continue
        between = {word.lower() for word in match.group("between").split()}
        if between & _UNIT_QUANTITY_BLOCKING_WORDS:
            continue
        return match.group("unit")
    return None


def _quantified_commitment_hit(headline: str) -> str | None:
    term = (
        _COMMITMENT_TERM_PATTERN.search(headline) or _POLICY_AWARD_PATTERN.search(headline)
        or _AWARD_TERM_PATTERN.search(headline) or _CAPITAL_PROJECT_TERM_PATTERN.search(headline)
    )
    amount = _headline_currency_amount(headline)
    if not term or not amount or _CSR_IMPACT_PATTERN.search(headline):
        return None
    return f"{term.group(0).lower()}:{amount}"


def _production_milestone_hit(headline: str) -> str | None:
    match = _PRODUCTION_MILESTONE_PATTERN.search(headline)
    return match.group(0).lower() if match else None


# --- Issuer naming (see "Issuer naming" in the module docstring). A
# deliberately lenient name check — it only has to recognise the
# issuer's own releases in its own feed, so it accepts the full name,
# the legal-suffix-stripped name, a distinctive first word, and an
# alphabetic ticker (case-sensitive, so "AMD" never matches "amd" in
# prose). ---
_ISSUER_LEGAL_SUFFIX_RE = re.compile(
    r"(?:,?\s+(?:Inc\.?|Incorporated|Corp\.?|Corporation|Co\.?,?\s*Ltd\.?|Co\.?|Ltd\.?|Limited|plc|PLC|N\.?V\.?|"
    r"Holdings|Group|Company))+$",
)
_GENERIC_FIRST_WORDS = frozenset({
    "advanced", "applied", "american", "general", "global", "international", "national", "new",
    "united", "first", "micro", "texas", "the",
})


@dataclass(frozen=True)
class IssuerNameForms:
    names: tuple[str, ...]  # matched case-insensitively, whole words
    symbols: tuple[str, ...] = ()  # matched case-sensitively, whole words


def issuer_name_forms(company_name: str, ticker: str | None = None) -> IssuerNameForms:
    name = (company_name or "").strip()
    forms: list[str] = [name] if name else []
    stripped = _ISSUER_LEGAL_SUFFIX_RE.sub("", name).strip()
    if stripped and stripped not in forms:
        forms.append(stripped)
    # Trailing punctuation never belongs to a short name: "ispace, inc."
    # (lower-case suffix, so not stripped above) would otherwise give
    # "ispace," and never match "ispace Announces …" (2026-12-16).
    first_word = stripped.split()[0].rstrip(",;:") if stripped else ""
    if len(first_word) >= 3 and first_word.lower() not in _GENERIC_FIRST_WORDS and first_word not in forms:
        forms.append(first_word)
    symbols = (ticker,) if ticker and ticker.isalpha() and len(ticker) >= 2 else ()
    return IssuerNameForms(names=tuple(forms), symbols=symbols)


def _issuer_is_named(text: str, forms: IssuerNameForms) -> bool:
    if any(_boundary_pattern(name).search(text) for name in forms.names):
        return True
    return any(re.search(r"\b" + re.escape(symbol) + r"\b", text) for symbol in forms.symbols)

# --- Timely-disclosure phrasing (see "Timely-disclosure phrasing" in
# the module docstring). Issuer lane only, headline only. Each pattern is
# grounded in a real item from the seven Japan IR feeds; the comment on
# each names it. ---
# What a results-date notice is about: results, or (TEL, SCREEN) a
# "financial announcement".
_RESULTS_OBJECT = r"(?:results\b|financial announcements?\b)"
# Trade shows and technical conferences an issuer appears at (event
# appearances below). Whole names only, matched as words.
_NAMED_CONFERENCE = (
    r"(?:IEEE\s+)?(?:IEDM|ISSCC|VLSI(?:\s+Symposium)?|CES|OCP(?:\s+Global\s+Summit)?|COMPUTEX|InnoVEX|GTC|"
    r"MWC|Hot\s+Chips|SEMICON(?:\s+[A-Z][a-z]+)?|FMS|Flash\s+Memory\s+Summit|Future\s+of\s+Memory\s+and\s+Storage|"
    r"Super\s*Computing|SC\d\d|ISC(?:\s+High\s+Performance)?|OFC|ECOC|DAC|IFA|Display\s+Week|IMW|"
    r"AI\s+Infra\s+Summit|Hot\s+Interconnects|RSA\s+Conference|Embedded\s+World|electronica|"
    r"Japan\s+Mobility\s+Show|CEATEC|SEMICON\s+Japan|Nepcon|iREX|Automate)\b"
)
_TIMELY_DISCLOSURE_ROUTINE_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    # "Notice regarding Status of Acquisition of Treasury Shares" (Murata),
    # "Notice Concerning Results of Acquisition of Own Shares Through
    # Off-Auction Own Share Repurchase Trading System (ToSTNeT-3)"
    # (Shin-Etsu), "Notice Regarding the Completion of the Cancellation of
    # Treasury Shares" (Nabtesco), "Notice of the Completion of Ex Post
    # Facto Adjustment for the Fully Committed Share Repurchase (FCSR)"
    # (Shin-Etsu). The share context is required in every pattern, so
    # "Completion of Early Redemption of ... Notes" is not caught.
    "own_share_status_report": (
        re.compile(r"\bstatus of\b.{0,40}\b(?:own|treasury) shares?\b", re.IGNORECASE),
        re.compile(r"\bstatus of\b.{0,20}\bshare (?:repurchases?|buybacks?)\b", re.IGNORECASE),
        re.compile(r"\bresults? of\b.{0,20}\b(?:acquisitions?|repurchases?)\b.{0,10}\b(?:own|treasury) shares?\b", re.IGNORECASE),
        re.compile(r"\bcompletion of\b.{0,80}\b(?:share repurchases?|own shares?|treasury shares?)\b", re.IGNORECASE),
    ),
    # The noun form only: "Cancellation of Treasury Shares". The verb in
    # "to Repurchase Company Shares and Cancel Treasury Shares"
    # (Mitsubishi Electric) is part of a new repurchase decision.
    "treasury_share_cancellation": (
        re.compile(r"\bcancellation of (?:its |own )?treasury (?:shares?|stock)\b", re.IGNORECASE),
    ),
    # A date, not results: the same rule as DART's results_date_notice
    # (결산실적공시예고). "Scheduled Date for FY26 3Q Results Announcement"
    # (Yaskawa); "FY2026 3rd Quarter Financial Results is planned to be
    # announced on Jan.27th (15:30 JST)" (Advantest); "Announcement of
    # financial results for the fiscal year ended December 31, 2026 will
    # be announced at 14:00 pm on February 8" and "... is scheduled for
    # November 10, at 2:00 p.m." (TOK); "The announcement date of the
    # Consolidated Financial Results for the Third Quarter ... is now
    # available on the IR calendar." (KOKUSAI); "Notice Regarding
    # Determination of Disclosure Date for Financial Results ..." (Nidec).
    "results_date_notice": (
        re.compile(rf"\bscheduled date\b.{{0,60}}\b{_RESULTS_OBJECT}", re.IGNORECASE),
        re.compile(rf"\b{_RESULTS_OBJECT}.{{0,120}}\b(?:is|are|will be)\s+(?:planned|scheduled|expected)\s+(?:to be (?:announced|released|disclosed|made)|for)\b", re.IGNORECASE),
        re.compile(rf"\b{_RESULTS_OBJECT}.{{0,120}}\bwill be (?:announced|released|disclosed|made)\b", re.IGNORECASE),
        re.compile(rf"\b(?:announcement|disclosure|release) dates?\b.{{0,80}}\b{_RESULTS_OBJECT}", re.IGNORECASE),
        re.compile(rf"\b{_RESULTS_OBJECT}.{{0,40}}\b(?:announcement|disclosure|release) dates?\b", re.IGNORECASE),
        re.compile(r"\bschedule (?:of|for) (?:the )?(?:(?:financial|business|earnings) )?results (?:announcements?|releases?|disclosures?)\b", re.IGNORECASE),
        re.compile(r"\b(?:(?:financial|business|earnings) )?results (?:announcement|release|disclosure) schedule\b", re.IGNORECASE),
        re.compile(r"\b(?:dates?|schedules?) (?:of|for) (?:the )?(?:[\w-]+ ){0,4}financial announcements?\b", re.IGNORECASE),
        re.compile(r"\bfinancial announcements? (?:dates?|schedules?)\b", re.IGNORECASE),
        # US-style scheduling notices (2026-12-17): "Qualcomm Schedules
        # Second Quarter Fiscal 2026 Earnings Release and Conference Call",
        # "Amazon.com to Webcast Third Quarter 2026 Financial Results
        # Conference Call", "AMD to Report Fiscal Second Quarter 2026
        # Financial Results", "Arista Networks to Announce Q2 2026 Financial
        # Results on Tuesday, August 4, 2026", "NVIDIA Sets Conference Call
        # for Third-Quarter Financial Results", "L3Harris Sets Date for Third
        # Quarter 2026 Earnings Release", "Synopsys Announces Earnings
        # Release Date ...", "MaxLinear, Inc. Announces Conference Call to
        # Review ...", "Cadence Announces First Quarter 2026 Financial
        # Results Webcast", "Quanta Services Announces ... Earnings Release
        # & Webcast Schedule". A headline that reports results ("Reports",
        # "Posts", "Delivers") is never a notice: see _timely_disclosure_hit.
        re.compile(r"\bschedul(?:e|es|ed|ing)\b.{0,80}\b(?:earnings (?:releases?|calls?|announcements?)|conference calls?|webcasts?)\b", re.IGNORECASE),
        re.compile(r"\b(?:webcast|conference call) schedule\b", re.IGNORECASE),
        re.compile(r"\bto webcast\b.{0,100}\bconference calls?\b", re.IGNORECASE),
        re.compile(r"\bconference calls? notice\b", re.IGNORECASE),
        re.compile(r"(?<!expects )(?<!expected )\bto (?:report|announce|release)\b.{0,100}\b(?:results|earnings)\b", re.IGNORECASE),
        re.compile(r"\bsets? (?:the )?(?:date|conference call|webcast)\b.{0,100}\b(?:results|earnings)\b", re.IGNORECASE),
        re.compile(r"\bearnings (?:release |announcement )?dates?\b", re.IGNORECASE),
        re.compile(r"\b(?:conference calls?|webcasts?) to (?:review|discuss)\b", re.IGNORECASE),
        re.compile(r"\bresults (?:webcast|conference call)s?\b|\b(?:financial|earnings) conference calls?\b", re.IGNORECASE),
    ),
    # "DISCO Acquires SBT Validation for GHG Emissions Reduction
    # Targets": a validation, certification, approval, rating, award or
    # accreditation the company acquires, obtains or receives is not M&A.
    # A headline that also names a real acquisition (a company, shares, a
    # business) is excluded in _certification_or_award_hit.
    "certification_or_award": (
        re.compile(
            r"\b(?:acquir(?:e|es|ed|ing)|obtain(?:s|ed|ing)?|receiv(?:e|es|ed|ing))\b.{0,60}"
            r"\b(?:validations?|validated|certifications?|certificates?|certified|approvals?|ratings?|"
            r"awards?|accreditations?|accredited)\b",
            re.IGNORECASE,
        ),
        # Awards and honours (G-H4, 2026-12-16): "[CES Innovation Awards®
        # 2027 Honoree] UFS 5.0: ..." (Samsung) and "SK hynix Wins Major
        # Honor at GSA Awards ..." both reached High through a capacity
        # figure in the product copy. Any "award(s)" or "honoree" in the
        # headline is a recognition unless it names money, a contract or
        # order, public funding or a quantified business event
        # (_is_material_award_or_approval): "US Army Awards L3Harris $500M
        # IDIQ Counter-UAS Contract", "$876 Million Award" and "NASA Awards
        # L3Harris Contract ..." keep their tier.
        re.compile(r"\bhonorees?\b", re.IGNORECASE),
        re.compile(r"\bawards?\b|\bawarded\b", re.IGNORECASE),
        re.compile(r"\bwins?\b.{0,60}\bhonou?rs?\b", re.IGNORECASE),
    ),
    # Event appearances (G-H4, 2026-12-16): a keynote, plenary, panel,
    # fireside chat, a "presents its vision" talk, or an item framed by a
    # named conference ("... in IEDM 2026 plenary keynote", "... at OCP
    # Global Summit 2026"). The talk is not the news; a figure in the
    # talk's write-up lifted "SK hynix presents vision for integrated AI
    # memory platform in IEDM 2026 plenary keynote" to High. Background
    # unless the headline itself also carries a quantified business event
    # (_headline_has_quantified_business_event): "Rockwell Automation to
    # Present at Morgan Stanley Conference; Approves $1 Billion Stock
    # Repurchase" stays High. Never a bare "panel" ("display panel",
    # "solar panel") or "vision" ("Night-Vision Systems").
    "event_appearance": (
        re.compile(r"\bkeynotes?\b", re.IGNORECASE),
        re.compile(r"\bplenary\b", re.IGNORECASE),
        re.compile(r"\bfireside chats?\b", re.IGNORECASE),
        re.compile(r"\bpanel (?:discussions?|sessions?)\b|\bpanelists?\b", re.IGNORECASE),
        re.compile(r"\b(?:joins?|joined|on|hosts?|hosted|moderates?|moderated|leads?)\s+(?:an?\s+|the\s+)?(?:[\w-]+\s+){0,3}panel\b", re.IGNORECASE),
        re.compile(
            r"\b(?:presents?|presented|presenting|shares?|shared|sharing|outlines?|outlined|unveils?|unveiled)\s+"
            r"(?:its\s+|a\s+|an\s+|the\s+|their\s+|our\s+)?(?:[\w-]+\s+){0,4}visions?\b",
            re.IGNORECASE,
        ),
        re.compile(rf"\b(?:at|in|during)\s+(?:the\s+)?{_NAMED_CONFERENCE}", re.IGNORECASE),
        re.compile(rf"^\W*{_NAMED_CONFERENCE}[^:]{{0,30}}:", re.IGNORECASE),
        re.compile(rf"\[[^\]]*{_NAMED_CONFERENCE}[^\]]*\]", re.IGNORECASE),
        # "at <Capitalised Name> Summit/Symposium/Conference/Expo/
        # Congress/Forum": case-sensitive on purpose, as in
        # _PRESENTATION_OR_VENUE_PATTERNS.
        re.compile(r"\b(?:at|in|during)\s+(?:the\s+)?(?:[A-Z][\w&'.-]*\s+){0,4}(?:Summit|Symposium|Conference|Expo|Congress|Forum)\b"),
    ),
    # "Announcement Concerning Absorption-type Merger with a Wholly Owned
    # Subsidiary and Closure of its Business Site" (Murata). An internal
    # merger moves nothing outside the group. A merger with an outside
    # company stays High (merger_or_split below).
    # Also a merger between the issuer's own subsidiaries: "Notice
    # Regarding Merger of Consolidated Subsidiaries" (Kioxia), "Merger
    # between Subsidiaries".
    "internal_merger": (
        re.compile(r"\bmergers?\b.{0,60}\bwholly[- ]owned\s+subsidiar(?:y|ies)\b", re.IGNORECASE),
        re.compile(r"\bwholly[- ]owned\s+subsidiar(?:y|ies)\b.{0,40}\bmergers?\b", re.IGNORECASE),
        re.compile(
            r"\bmergers?\s+(?:of|between|among)\s+(?:(?:two|three|its|our|the|group|consolidated|"
            r"wholly[- ]owned)\s+)*subsidiaries\b",
            re.IGNORECASE,
        ),
        re.compile(r"\b(?:consolidated|group)\s+subsidiaries\b.{0,20}\bmergers?\b", re.IGNORECASE),
    ),
}
_TIMELY_DISCLOSURE_HIGH_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    # "Consolidated Results for the First Half of the Fiscal Year ..."
    # (Yaskawa), "Earnings Results Briefing for Q2 FY2026 (Consolidated
    # Financial Report)" (SoftBank Group). "Financial results" is already
    # Gate A2's.
    "results": (
        re.compile(r"\bconsolidated (?:financial )?results\b", re.IGNORECASE),
        re.compile(r"\bconsolidated financial (?:report|statements)\b", re.IGNORECASE),
    ),
    # "Notice Regarding Revisions to Earnings Forecast and Dividend
    # Forecast ..." (TOWA), "... Announces Makes Adjustment to the
    # Projected Finance Results ..." (Murata).
    "forecast_revision": (
        re.compile(r"\b(?:revis(?:ion|ions|es|ed|ing)|adjust(?:ment|ments|s|ed|ing)?)\b.{0,50}\b(?:forecasts?|projected|projections?)\b", re.IGNORECASE),
    ),
    # "Announcement of Changes in Representative Directors and Board of
    # Directors ..." and "New Management Structure and Changes in
    # Officers" (Nabtesco).
    "representative_director_change": (
        re.compile(r"\b(?:changes?|appointment|appointments)\s+(?:in|of|to)\s+(?:the\s+|a\s+)?representative\s+directors?\b", re.IGNORECASE),
        re.compile(r"\bnew management structure\b", re.IGNORECASE),
    ),
    # A merger, company split or share exchange with an outside company.
    # A merger with a wholly owned subsidiary is caught earlier, as
    # routine ("internal_merger"); a reorganization is capped at Early
    # ("organizational_change" below).
    "merger_or_split": (
        re.compile(r"\b(?:absorption-type\s+)?mergers?\b", re.IGNORECASE),
        re.compile(r"\b(?:company split|share exchange)\b", re.IGNORECASE),
    ),
    # A decision to invest in plant or equipment, like a facility
    # investment: "Notice Regarding Capital Investment for High-
    # Performance IC Package Substrates (Acquisition of Fixed Assets)"
    # (Ibiden), "Notification Regarding Acquisition of Fixed Assets"
    # (Disco), "Briefing Materials for capital expenditure for the
    # production of HVDC cable" (Furukawa).
    "capital_investment": (
        re.compile(r"\bcapital (?:investments?|expenditures?)\b", re.IGNORECASE),
        re.compile(r"\bacquisitions? of (?:non-current |tangible )?fixed assets\b", re.IGNORECASE),
    ),
    # A new listing: "Notice Regarding the Confidential Submission of a
    # Draft Registration Statement on Form F-1 for the Public Listing in
    # the U.S." and "... Preparations for Listing American Depositary
    # Shares ... on a U.S. Stock Exchange" (Kioxia). Not "continued
    # listing" (compliance with criteria) and not delisting.
    "listing": (
        re.compile(r"\bregistration statement on form [fs]-1\b", re.IGNORECASE),
        re.compile(r"\bpublic listing\b", re.IGNORECASE),
        re.compile(
            r"(?<!continued )\blisting\b.{0,100}\bon (?:the |a |an )?(?:[\w.&'-]+ ){0,3}"
            r"(?:stock exchange|nasdaq|nyse|new york stock exchange|prime market|growth market|standard market)\b",
            re.IGNORECASE,
        ),
    ),
}
# High before any gate (issuer lane): an auditor's or internal-control
# finding, or a recorded loss. Checked before the Early caps and the
# earnings gate, so "Notice Concerning Disclaimer of Opinion ... for the
# Third Quarter Financial Results" (Nidec) is High for the disclaimer,
# not for "financial results"; and "Recording of Extraordinary Losses
# and Gains ..." is High, where gains alone stay Early.
_TIMELY_DISCLOSURE_PRE_GATE_HIGH_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "audit_or_internal_control": (
        re.compile(r"\bmaterial weakness(?:es)?\b", re.IGNORECASE),
        re.compile(r"\bdisclaimers? of (?:audit |review )?(?:opinion|conclusion)\b", re.IGNORECASE),
    ),
    "impairment_loss": (
        re.compile(r"\bimpairment loss(?:es)?\b", re.IGNORECASE),
    ),
    "extraordinary_loss": (
        re.compile(r"\bextraordinary loss(?:es)?\b", re.IGNORECASE),
    ),
}
# Early, as a cap: evaluated before the gates, so a number in the body
# cannot lift these to High. Not applied when the headline also carries
# a High event (a timely-disclosure High phrase above, earnings, a
# dividend action or a definitive transaction), so "Recording of
# Extraordinary Losses and Revision of Earnings Forecast" stays High.
_TIMELY_DISCLOSURE_EARLY_CAP_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    # "Notice of Reorganization of Headquarters" (Nabtesco).
    "organizational_change": (
        re.compile(r"\breorgani[sz]ations?\b", re.IGNORECASE),
        re.compile(r"\borgani[sz]ational (?:changes?|restructuring|reform)\b", re.IGNORECASE),
        re.compile(r"\bchanges? (?:in|to) (?:the )?organi[sz]ation(?:al structure)?\b", re.IGNORECASE),
    ),
    # "Notice Regarding Change in Major Shareholder and Largest
    # Shareholder" (TOWA).
    "major_shareholder_change": (
        re.compile(r"\bchanges? (?:in|of) (?:the )?(?:major|principal|largest)\b.{0,30}\bshareholders?\b", re.IGNORECASE),
    ),
    # "Mitsubishi Electric Expects Extraordinary Gains from Partial Return
    # of Retirement Benefit Trust Assets". In the issuer lane a loss is
    # High and caught first (_TIMELY_DISCLOSURE_PRE_GATE_HIGH_PATTERNS);
    # gains or income alone stay here.
    "extraordinary_gain_or_loss": (
        re.compile(r"\bextraordinary (?:gains?|loss(?:es)?|income|profits?)\b", re.IGNORECASE),
    ),
    # "Update on Acquisition of ABB Ltd's Robotics Business" and "(Update
    # of Disclosed Matters) Change to Completion Timing for the
    # Acquisition of Shares of Consolidated Subsidiary LINE MAN ..."
    # (SoftBank Group): news about a deal announced earlier.
    # A forecast that is not a revision: "Business Forecast Notification"
    # (Disco, each quarter). A revision is "forecast_revision", High, and
    # steps over this cap.
    "forecast_notice": (
        re.compile(r"\b(?:business|earnings|financial|performance|results) forecasts?\s+(?:notification|notice|announcement)\b", re.IGNORECASE),
        re.compile(r"\b(?:notification|notice|announcement)s? (?:of|regarding|concerning|on) (?:the )?(?:business|earnings|financial|performance|results) forecasts?\b", re.IGNORECASE),
    ),
    # A shipments or sales-figures flash before the results: "Preliminary
    # Report on Non-Consolidated Sales Figures and Shipment Figures
    # (Second Quarter of Fiscal Year 2026)" (Disco). Not the old
    # "... Sales Figures and Non-Consolidated Earnings Results", which
    # are results.
    "preliminary_sales_figures": (
        re.compile(r"\bpreliminary report on (?:non-)?(?:consolidated )?(?:sales|shipment) figures(?: and (?:sales|shipment) figures)?\s*(?:\(|$)", re.IGNORECASE),
    ),
    "acquisition_update": (
        re.compile(r"\bupdates? (?:on|of|regarding|concerning|to)\b.{0,60}\bacquisitions?\b", re.IGNORECASE),
        re.compile(r"^\s*[(\[]\s*update of disclosed matters\s*[)\]].{0,80}\bacquisitions?\b", re.IGNORECASE),
    ),
}
_TIMELY_DISCLOSURE_WATCHLIST_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    # "Notice Concerning Decisions Relating to Repurchase of Shares",
    # "Notice Concerning Repurchase of Shares Based on Off-Auction ..."
    # (Shin-Etsu), "Mitsubishi Electric to Repurchase Company Shares and
    # Cancel Treasury Shares". A status report is caught earlier.
    # "Acquisition" needs "own" or "treasury": "Change to Completion
    # Timing for the Acquisition of Shares of Consolidated Subsidiary LINE
    # MAN ..." (SoftBank Group) buys another company's shares. Neither
    # pattern matches "shares of <another company>".
    "own_share_repurchase": (
        re.compile(r"\b(?:repurchases?|buy-?backs?) of (?:its |own |company )?(?:own )?shares\b(?!\s+of\b)", re.IGNORECASE),
        re.compile(r"\bacquisitions? of (?:its )?(?:own|treasury) shares\b", re.IGNORECASE),
        re.compile(r"\bto (?:repurchase|buy back) (?:its |own |company )?(?:own )?shares\b(?!\s+of\b)", re.IGNORECASE),
    ),
    # "Dividend Payout (Interim Dividend)" (SoftBank Group).
    "dividend_payout": (
        re.compile(r"\bdividend (?:payouts?|payments?)\b", re.IGNORECASE),
        re.compile(r"\b(?:payment|payout) of (?:an? )?(?:interim |year-end )?dividends?\b", re.IGNORECASE),
        re.compile(r"\b(?:interim|year-end) dividends?\b", re.IGNORECASE),
    ),
    # "Completion of Early Redemption of EUR-denominated Senior Notes
    # Issued in 2021" (SoftBank Group).
    "early_redemption": (
        re.compile(r"\bearly redemption\b", re.IGNORECASE),
        re.compile(r"\bredemption of\b.{0,50}\b(?:notes|bonds|debentures)\b", re.IGNORECASE),
    ),
}


def _headline_carries_high_event(headline: str) -> bool:
    """True when the headline itself announces an event that reaches
    High on its own: a timely-disclosure High phrase, earnings, a
    material dividend action or a definitive transaction. Keeps the
    Early caps from pulling down a combined title."""
    return (
        _timely_disclosure_hit(headline, _TIMELY_DISCLOSURE_HIGH_PATTERNS) is not None
        or bool(_earnings_hits(headline, headline))
        or bool(_matched_dividend_actions(headline))
        or _definitive_transaction_hit(headline) is not None
    )


# What keeps a "certification_or_award" headline a real deal: it also
# names an acquisition of a company, shares or a business, or a contract
# award with money attached ("Receives $1.2 Billion Contract Award").
_REAL_ACQUISITION_OBJECT_PATTERN = re.compile(
    r"\b(?:acquisitions?|shares|stakes?|business(?:es)?|subsidiar(?:y|ies)|merger|tender offer|"
    r"compan(?:y|ies) (?:of|from)|contracts?|orders?|purchase orders?)\b",
    re.IGNORECASE,
)
# A public customer awarding work ("NASA Awards ... Mission", "Space Force
# Awards ..."): an award of work, not a badge, even with no contract word.
_PUBLIC_CUSTOMER_AWARD_PATTERN = re.compile(
    r"\b(?:NASA|ESA|JAXA|DARPA|NOAA|Space Force|Air Force|U\.?S\.? Army|US Army|Navy|Marine Corps|"
    r"Department of (?:Defense|Energy|War)|DoD|DOE|Pentagon|Missile Defense Agency|Defence|Defense)\b.{0,40}"
    r"\bawards?\b|\bawarded\b.{0,60}\b(?:by|from)\s+(?:the\s+)?(?:NASA|ESA|JAXA|DARPA|NOAA|"
    r"U\.?S\.? (?:Army|Navy|Air Force|Space Force)|Department of (?:Defense|Energy|War)|Pentagon)\b",
)
# A notice that results will be disclosed late ("Notice Regarding the
# Disclosure of the Financial Results for the Second Quarter ...,
# Exceeding 45 Days After the Quarter-End", Nidec). Not results, and not
# a routine date either: a missed deadline is news, so Early.
_RESULTS_DISCLOSURE_DELAY_PATTERN = re.compile(
    r"\bexceed(?:s|ed|ing)?\s+\d+\s+days\s+after\b"
    r"|\b(?:postpone(?:s|d|ment)?|delay(?:s|ed)?)\b.{0,60}\b(?:disclosure|announcement|release)\b"
    r"|\b(?:disclosure|announcement|release)\b.{0,60}\b(?:postpone(?:s|d|ment)?|delay(?:s|ed)?)\b",
    re.IGNORECASE,
)


# A headline that reports results is a results release, not a date
# notice, even when it also names the call ("Reports Third Quarter
# Results and Schedules Conference Call").
_RESULTS_REPORTED_VERB_PATTERN = re.compile(
    r"\b(?:reports|reported|posts|posted|delivers|delivered)\b", re.IGNORECASE,
)


def _timely_disclosure_hit(headline: str, table: dict[str, tuple[re.Pattern[str], ...]]) -> str | None:
    """The first matching kind in `table` for this headline, or None."""
    if not headline:
        return None
    for kind, patterns in table.items():
        if any(pattern.search(headline) for pattern in patterns):
            if kind == "certification_or_award" and _is_material_award_or_approval(headline):
                continue
            if kind == "event_appearance" and _headline_has_quantified_business_event(
                headline, include_transactions=True,
            ):
                continue
            if kind == "results_date_notice" and _RESULTS_REPORTED_VERB_PATTERN.search(headline):
                continue
            return kind
    return None


def _headline_has_quantified_business_event(headline: str, *, include_transactions: bool = False) -> bool:
    """True when the HEADLINE ITSELF carries a quantified business event:
    money (a currency amount), a quantified commitment, earnings, a
    dividend action, a timely-disclosure High phrase, or a materiality
    anchor with a real magnitude ("2.8 GW", "40%"). A bare year ("IEDM
    2026") is never a magnitude (_has_numeric_magnitude does not match
    one). `include_transactions` adds a definitive transaction ("...
    Acquires ...") for event appearances; the award rule leaves it out,
    because "acquires" is exactly the verb of "DISCO Acquires SBT
    Validation" and a real acquisition there is already recognised by
    _REAL_ACQUISITION_OBJECT_PATTERN."""
    return bool(
        _CURRENCY_AMOUNT_PATTERN.search(headline)
        or _quantified_commitment_hit(headline)
        or _earnings_hits(headline, headline)
        or _matched_dividend_actions(headline)
        or _timely_disclosure_hit(headline, _TIMELY_DISCLOSURE_HIGH_PATTERNS) is not None
        or _timely_disclosure_hit(headline, _TIMELY_DISCLOSURE_PRE_GATE_HIGH_PATTERNS) is not None
        or (_has_numeric_magnitude(headline) and _matched_anchor_keywords(headline, _MATERIALITY_ANCHOR_KEYWORDS))
        or _headline_unit_quantity_hit(headline) is not None
        or (include_transactions and _definitive_transaction_hit(headline) is not None)
    )


# An approval that changes what the company may do — export or sell,
# close a deal, receive public money — is not a badge.
_REGULATORY_APPROVAL_CONTEXT_PATTERN = re.compile(
    r"\b(?:export|licen[cs]es?|government|regulat(?:or|ors|ory)|antitrust|competition authority|ministry|"
    r"commission|FDA|SAMR|CFIUS|FAA|FCC|to (?:sell|ship|export|build|operate|launch|acquire))\b",
    re.IGNORECASE,
)


def _is_material_award_or_approval(headline: str) -> bool:
    """True when a "certification_or_award" headline is a real event
    after all: it also names an acquisition of a company, shares or a
    business, a contract or order, money (a currency amount or public
    funding), a regulatory approval to do something, or a quantified
    business event."""
    return bool(
        _REAL_ACQUISITION_OBJECT_PATTERN.search(headline)
        or _CURRENCY_AMOUNT_PATTERN.search(headline)
        or _POLICY_AWARD_PATTERN.search(headline)
        or _REGULATORY_APPROVAL_CONTEXT_PATTERN.search(headline)
        or _PUBLIC_CUSTOMER_AWARD_PATTERN.search(headline)
        or _headline_has_quantified_business_event(headline)
    )


def _results_disclosure_delay_hit(headline: str) -> bool:
    """A notice about WHEN results will be disclosed, saying it is late:
    it names results (or their disclosure) and a delay."""
    if not headline or not _contains_any(headline, _EARNINGS_KEYWORDS + ("results",)):
        return False
    return bool(_RESULTS_DISCLOSURE_DELAY_PATTERN.search(headline))


# --- Gate D: fact-attribution language — a deterministic proxy for "new
# attributable facts," not true NLP fact extraction (see module
# docstring). ---
_REPORTING_VERB_KEYWORDS: tuple[str, ...] = (
    "confirmed", "disclosed", "revealed", "according to a regulatory filing",
    "obtained documents show", "according to sources", "filed with",
    "reported exclusively",
)

# --- Negation-aware confirmation / rumor-hedge guard (Signals admission/
# materiality precision fix, design/SIGNALS_ADMISSION_MATERIALITY_
# CALIBRATION_2026_09_15.md, P0) — suppresses Gates C and D only, the
# same two "no number required" gates the existing survey-statistics
# guard above already suppresses, via the identical mechanism (a
# suppression flag checked alongside survey_content, never a rewrite of
# either gate's own qualifying condition). Two independent sub-checks:
#
# 1. Rumor/hedge vocabulary — a curated, narrow phrase list naming the
#    real, distinctive vocabulary unconfirmed/tipster-sourced reporting
#    uses (never a bare "unconfirmed"/"rumor" substring search alone;
#    every entry here is checked with the same word-boundary discipline
#    as every other phrase table in this module).
# 2. Negated-confirmation proximity — "confirmed"/"confirms"/"confirm"
#    preceded, within a bounded word window, by a negation marker
#    ("not", "cannot", "has not", "denied", etc.) — the literal defect
#    this fix targets: "has not officially confirmed" previously
#    satisfied the exact same _REPORTING_VERB_KEYWORDS "confirmed" hit
#    as a genuine confirmation, with no negation awareness at all.
#
# Explicit override, mirroring the existing "Earnings vs. scheduling"
# _UNAMBIGUOUS_ACTUAL_RESULT_KEYWORDS pattern exactly: an unambiguous,
# non-negated strong-confirmation phrase ("officially confirmed",
# "the company confirmed", "confirmed in a statement/filing") is
# NEVER suppressed by rumor vocabulary appearing elsewhere in the same
# text (e.g. a piece that both recaps earlier speculation AND reports
# the company's own subsequent confirmation) — a genuine confirmation
# must remain eligible regardless of what led up to it. This override
# checks only for the ABSENCE of a negation marker immediately before
# the confirmation phrase; it never re-enables Gate C/D on rumor
# vocabulary alone.
_RUMOR_HEDGE_KEYWORDS: tuple[str, ...] = (
    "reportedly", "rumored", "rumor", "rumour", "said to", "purportedly",
    "allegedly", "according to a tipster", "according to tipster",
    "according to leaks", "the leaker", "a leaker", "leaked documents",
    "speculated", "speculation",
)
_CONFIRMATION_WORD_PATTERN = re.compile(r"\bconfirm(?:ed|s|ing)?\b", re.IGNORECASE)
_NEGATION_MARKER_PATTERN = re.compile(
    r"\b(not|never|cannot|can't|hasn't|has\s+not|hadn't|had\s+not|didn't|did\s+not|"
    r"doesn't|does\s+not|won't|will\s+not|unable\s+to|declined\s+to|yet\s+to)\b",
    re.IGNORECASE,
)
_DENIAL_PATTERN = re.compile(r"\bdeni(?:ed|es|al)\b", re.IGNORECASE)
_UNCONFIRMED_PATTERN = re.compile(r"\bunconfirmed\b", re.IGNORECASE)
# How far back (characters) a negation marker is still considered to be
# negating a "confirm(ed/s/ing)" occurrence — bounded, never a whole-
# document scan, so a negation elsewhere in a long article can never
# taint an unrelated, later confirmation.
_NEGATION_LOOKBACK_CHARS = 30


def _has_rumor_or_negated_confirmation_language(text: str) -> bool:
    """True when the text carries rumor/hedge vocabulary, a denial, a
    bare "unconfirmed," or every "confirm(ed/s/ing)" occurrence in the
    text is itself negated within a short preceding window ("has not
    officially confirmed," "cannot confirm," ...).

    Checked per-occurrence, not as a single whole-text override: a
    piece that both recaps earlier rumor-negated language AND separately
    reports a genuine, non-negated confirmation ("...had not confirmed
    the deal as of Monday; the company confirmed the acquisition
    today") is correctly NOT suppressed by this function on the
    confirmation-negation check alone — at least one clean, non-negated
    "confirm" occurrence is enough. Rumor/hedge vocabulary (reportedly,
    tipster, leaker, ...) and an explicit denial/"unconfirmed" are each
    independently sufficient to mark the text uncertain regardless of
    any confirmation wording elsewhere, since those signals describe
    the REPORTING itself, not one specific negatable claim."""
    if _contains_any(text, _RUMOR_HEDGE_KEYWORDS):
        return True
    if _DENIAL_PATTERN.search(text):
        return True
    if _UNCONFIRMED_PATTERN.search(text):
        return True
    confirm_matches = list(_CONFIRMATION_WORD_PATTERN.finditer(text))
    if not confirm_matches:
        return False
    for match in confirm_matches:
        window_start = max(0, match.start() - _NEGATION_LOOKBACK_CHARS)
        preceding = text[window_start:match.start()]
        if not _NEGATION_MARKER_PATTERN.search(preceding):
            return False  # at least one clean, non-negated confirmation
    return True  # every confirm(ed/s/ing) occurrence found was negated


# --- Interview/podcast-format guard (Signals admission/materiality
# precision fix, P1) — suppresses Gate C only (never Gate B, Gate D, or
# any of the A gates): an interview/podcast item may still reach High
# Signal via a genuine quantified disclosure (Gate B) or, for
# independent-news content, its own fact-attribution language (Gate D)
# — this guard exists solely to stop a purely topical, no-new-fact
# taxonomy+anchor co-occurrence (Gate C's own "no number required"
# shape) from qualifying an executive restating industry narrative in
# conversation. Narrow, curated title-shape/format markers only —
# never a bare "interview"/"podcast" ban on admission itself (that
# remains editorial_admission.py's own, separate concern). ---
_INTERVIEW_FORMAT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^[A-Z][\w.'-]+(?:\s+[A-Z][\w.'-]+){0,2},\s+"
        r"(CEO|CTO|CFO|COO|President|Founder|Co-Founder|Chairman|Chairwoman)\s+of\s+",
    ),
    re.compile(r"\bpodcast\b", re.IGNORECASE),
    re.compile(r"\binterview\b", re.IGNORECASE),
    re.compile(r"\bq\s*&\s*a\s+with\b", re.IGNORECASE),
    re.compile(r"\bin\s+conversation\s+with\b", re.IGNORECASE),
)


def _is_interview_or_podcast_format(text: str) -> bool:
    return any(pattern.search(text) for pattern in _INTERVIEW_FORMAT_PATTERNS)


# --- Gate C sentence-locality requirement (Signals admission/
# materiality precision fix, P1 — "first-party launch calibration") —
# a taxonomy phrase and a materiality anchor must co-occur in the same
# sentence, or in one of two immediately adjacent sentences, not merely
# "anywhere in the combined title+excerpt text." Closes the gap where a
# generic, boilerplate AI-infrastructure/capex paragraph elsewhere in a
# first-party release (unrelated to the specific event the piece is
# actually announcing) could pair with an anchor word anywhere else in
# the same piece to manufacture materiality for an unrelated, lower-
# materiality event. Reuses the same "require real proximity, not mere
# co-occurrence anywhere in the document" discipline editorial_
# admission.py's own _company_has_nearby_action_language() already
# established for the identical class of problem on the attribution
# side. The GLOBAL, whole-text taxonomy_hits computation in
# _classify_core is deliberately left unchanged and still drives the
# Watchlist "on_taxonomy_no_anchor" fallback — only Gate C's own
# HIGH_SIGNAL-qualifying condition is tightened to local co-occurrence.
def _sentences(text: str) -> tuple[str, ...]:
    pieces = re.split(r"(?<=[.!?])\s+", text)
    return tuple(p for p in pieces if p.strip())


def _taxonomy_anchor_local_hits(text: str) -> tuple[tuple[str, ...], tuple[str, ...]] | None:
    sentences = _sentences(text)
    windows = list(sentences) + [
        f"{sentences[i]} {sentences[i + 1]}" for i in range(len(sentences) - 1)
    ]
    for window in windows:
        window_taxonomy_hits = _matched_taxonomy_buckets(window)
        window_anchor_hits = _strip_consumer_pricing_anchors_if_deal_framed(
            window, _matched_anchor_keywords(window, _TAXONOMY_PAIRING_ANCHOR_KEYWORDS),
        )
        if window_taxonomy_hits and window_anchor_hits:
            return window_taxonomy_hits, window_anchor_hits
    return None


# Below this, an excerpt is treated as a one-line blurb, not substantive
# reporting — a deliberately conservative, documented threshold, not a
# precise measure of journalistic depth.
_SUBSTANTIVE_EXCERPT_MIN_CHARS = 200

_GOVERNMENT_CATEGORY_REQUIRES_ANCHOR = (SourceCategory.GOVERNMENT_POLICY, SourceCategory.GOVERNMENT_PROCUREMENT)
_GOVERNMENT_CATEGORY_QUALIFIES_BY_CATEGORY_ALONE = (
    SourceCategory.REGULATOR, SourceCategory.REGULATOR_EXCHANGE, SourceCategory.EXCHANGE,
)


@lru_cache(maxsize=None)
def _boundary_pattern(phrase: str, plural_safe: bool = False) -> re.Pattern[str]:
    """plural_safe appends an optional trailing "s" INSIDE the closing
    word boundary (\\bphrase s?\\b) — still requires a real, non-word
    boundary immediately after the optional "s", so this only ever
    admits the ordinary plural of the exact phrase (e.g. "GPU"/"GPUs"),
    never a substring match inside an unrelated, longer word (calibration
    finding — see TAXONOMY_KEYWORDS' own comment)."""
    suffix = r"s?" if plural_safe else ""
    return re.compile(r"\b" + re.escape(phrase) + suffix + r"\b", re.IGNORECASE)


def _contains_any(text: str, phrases: tuple[str, ...], *, plural_safe: bool = False) -> tuple[str, ...]:
    return tuple(phrase for phrase in phrases if _boundary_pattern(phrase, plural_safe).search(text))


def _has_numeric_magnitude(text: str) -> bool:
    return any(pattern.search(text) for pattern in _NUMERIC_MAGNITUDE_PATTERNS)


def _matched_taxonomy_buckets(text: str) -> tuple[str, ...]:
    matched: list[str] = []
    for bucket, phrases in TAXONOMY_KEYWORDS.items():
        if _contains_any(text, phrases, plural_safe=True):
            matched.append(bucket)
    return tuple(matched)


def _matched_dividend_actions(text: str) -> tuple[str, ...]:
    return tuple(name for name, pattern in _DIVIDEND_MATERIAL_ACTION_PATTERNS.items() if pattern.search(text))


def _is_survey_or_research_content(text: str) -> bool:
    return bool(_contains_any(text, _SURVEY_RESEARCH_KEYWORDS)) or bool(_SURVEY_PERCENTAGE_PATTERN.search(text))


def _combined_text(title: str | None, description: str | None) -> str:
    """Input robustness: a missing title/excerpt (including a literal
    None passed against this function's own type hint, e.g. by a future
    caller without the current pipelines' upstream `if not entry.title`
    gates) is treated as an empty string, never propagated as None into
    the regex matching below."""
    safe_title = title or ""
    safe_description = description or ""
    return safe_title if not safe_description else f"{safe_title}\n{safe_description}"


# --- Disqualifying formats -------------------------------------------
# Signals ranking fix (2026-11-23). These are not weak signals; they
# are not corporate events at all, and no amount of gate evidence in
# the body changes that.
#
# The existing _LOW_SIGNAL_HEADLINE_PATTERNS machinery could not
# express this. It demotes only on the WEAK path — a hard gate
# (earnings, quantified change, dividend action, capital return) still
# wins, which is deliberate and correct for a genuine disclosure that
# happens to be announced at a conference. But it meant these two
# reached live High Signals:
#
#   "Sponsored: Solving cabling challenges behind AI data center
#    growth"            -> taxonomy_anchored_consequence
#   "This week on Tom's Hardware Premium: 21 November 2026"
#                       -> quantified_change:capacity (a HARD gate)
#
# A sponsored post is advertising. A newsletter roundup is a
# publication artifact. Both will reliably contain taxonomy phrases
# and numbers, because that is what the publication is about — so the
# evidence a gate looks for is exactly what these formats are full of.
# The gates cannot distinguish them and should not be asked to.
#
# So this is a hard short-circuit, evaluated before any gate, landing
# on BACKGROUND. Not Watchlist: an advertisement is not an early or
# unquantified signal, it is not a signal, and Watchlist is a list a
# reader is expected to monitor. Items remain stored and retrievable.
#
# Every pattern is anchored to how publishers actually mark these —
# at the START of the headline, or in a bracketed label. An unanchored
# \bsponsored\b would catch "Company X sponsored research shows...",
# which is ordinary news about a real company action.
_DISQUALIFYING_FORMAT_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "sponsored_content": (
        # Start-anchored, optionally inside [] or (), as publishers label ads.
        re.compile(r"^\s*[\[(]?\s*(?:sponsored|advertorial|promoted|advertisement)\b", re.IGNORECASE),
        re.compile(r"^\s*[\[(]?\s*paid\s+(?:post|content|partnership)\b", re.IGNORECASE),
        re.compile(r"^\s*[\[(]?\s*(?:partner|branded)\s+content\b", re.IGNORECASE),
        # A bracketed label anywhere, which is the other common convention.
        re.compile(r"[\[(]\s*(?:sponsored|ad|advertorial|promoted)\s*[\])]", re.IGNORECASE),
    ),
    "newsletter_roundup": (
        re.compile(r"^\s*this week (?:on|in|at)\b", re.IGNORECASE),
        re.compile(r"^\s*the week in\b", re.IGNORECASE),
        re.compile(r"\bweek in review\b", re.IGNORECASE),
        re.compile(r"^\s*(?:daily|weekly|morning|evening)\s+(?:digest|roundup|round-up|briefing|brief|wrap)\b", re.IGNORECASE),
        re.compile(r"^\s*(?:your\s+)?(?:daily|weekly)\s+newsletter\b", re.IGNORECASE),
        re.compile(r"\bnewsletter\b", re.IGNORECASE),
        # "... Premium: 21 November 2026" — a dated subscriber bulletin.
        re.compile(r"\bpremium:\s*\d{1,2}\s+\w+\s+\d{4}\b", re.IGNORECASE),
    ),
}


def _disqualifying_format_hit(headline: str) -> str | None:
    """Pure. Returns the format name when the headline is one of these,
    otherwise None. Checked against the HEADLINE only — a body that
    merely mentions a newsletter is not a newsletter."""
    if not headline:
        return None
    for name, patterns in _DISQUALIFYING_FORMAT_PATTERNS.items():
        if any(pattern.search(headline) for pattern in patterns):
            return name
    return None


# --- Consumer and gadget news (editorial lane, 2026-12-18) ---------
# Production's 7-day High list on 2026-12-18 held hardware leaks ("Core
# Ultra 7 4850K beats last-gen flagship 270K Plus by 10% in leaked
# multi-core test"), product reviews ("Biwin M560 2TB SSD Review"),
# retail deals ("Act fast to score Intel's Core i7-14700K for its lowest
# price ever") and theft stories ("Nvidia cargo theft bust by Cali cops,
# $200M-plus in stolen chips recovered", "Foxconn fires subsidiary
# employees for stealing Nvidia B200 GPUs"). A tracked company's name,
# a dollar figure and a product name carry them through the gates, but
# none is a business event at the company. Never High: Background, on
# the editorial lane, before any gate.
#
# Headline patterns only, never the publisher: the same outlet also
# runs real industry news. Each pattern is narrow and names its own
# look-alikes that stay out:
#   - a data or trade-secret theft, a ransomware claim (a security
#     incident), and chip smuggling (export control) are not "theft";
#   - "halts review of ... IPO" and "regulatory review" are not reviews
#     (a review is "<product> review:" or a "We tested ..." piece);
#   - "Black Friday: KOSPI sinks 6%" is a market move, not a sale;
#   - a company publishing its own product benchmarks at launch ("AMD
#     shares first official benchmarks for EPYC 'Venice' CPUs") is not a
#     leak or a review.
_CONSUMER_THEFT_EXCLUSION_PATTERN = re.compile(
    r"\b(?:data|confidential|documents?|trade\s+secrets?|secrets?|ransomware|hack(?:er|ers|ed|ing)?|"
    r"breach|intellectual\s+property|technology|tech\s+to|smuggl\w*)\b",
    re.IGNORECASE,
)
_CONSUMER_LEAK_EXCLUSION_PATTERN = re.compile(
    r"\b(?:data|confidential|documents?|memo|emails?|ransomware|hack(?:er|ers|ed|ing)?|breach|"
    r"gas|oil|water|chemical|radiation|toxic)\b",
    re.IGNORECASE,
)
_CONSUMER_GADGET_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "retail_deal": (
        re.compile(r"\b(?:black\s+friday|cyber\s+monday|prime\s+day)\b.{0,60}\b(?:deals?|sales?|bundles?|discounts?)\b"
                   r"|\b(?:deals?|sales?|bundles?|discounts?)\b.{0,60}\b(?:black\s+friday|cyber\s+monday|prime\s+day)\b",
                   re.IGNORECASE),
        re.compile(r"\blowest\s+price\s+ever\b|\ball-time\s+low\s+price\b|\bat\s+(?:an|its)\s+all-time\s+low\b",
                   re.IGNORECASE),
        re.compile(r"\bis\s+a\s+steal\b|\bcheapest\s+way\s+to\s+(?:buy|get)\b|\brare\s+tech\s+deal\b", re.IGNORECASE),
        # Never "Nvidia GPU deal" (a supply or financing deal).
        re.compile(r"\b(?:best|top)\s+deals\b|\bgaming\s+(?:pc|laptop|desktop)\s+deals?\b"
                   r"|\b(?:laptop|monitor|ssd|tv)\s+deals\b", re.IGNORECASE),
        # "Save $400 on this RTX 5090 workstation", "... and save $600 —";
        # never "Customers Can Now Save $40 Million a Year" (a company's
        # own price cut).
        re.compile(r"\bsave\s+\$\d[\d,.]*\s*(?:on|when|with|at)\b|\bsave\s+\$\d[\d,.]*\s*(?:[\u2014\u2013-]|$)"
                   r"|\$\d[\d,.]*\s+off\b|\b\d+(?:\.\d+)?%\s+off\b", re.IGNORECASE),
        re.compile(r"\b(?:now|officially|goes|go|went)\s+on\s+sale\b", re.IGNORECASE),
    ),
    "hardware_leak_or_benchmark": (
        re.compile(r"\bleak(?:ed|s|ing|er|ers)?\b", re.IGNORECASE),
        re.compile(r"\b(?:geekbench|cinebench|3dmark|passmark)\b", re.IGNORECASE),
        re.compile(r"\b(?:single|multi)-core\s+(?:tests?|scores?|results?|benchmarks?)\b", re.IGNORECASE),
        re.compile(r"^\s*benchmark(?:ed|ing)\b", re.IGNORECASE),
    ),
    "product_review": (
        # "<product> review: ..." / "<product> Review \u2014 ...": a review
        # followed by its verdict. Never "Blog Review: <date>" (a
        # roundup), never "review of", never "scrapping Solidigm IPO
        # review" (a headline ending in "review").
        re.compile(r"(?<!\bblog\s)\breview\s*(?::|\s[\u2014\u2013-]\s)", re.IGNORECASE),
        re.compile(r"^\s*we\s+tested\b|\bhands-on\b|\bfirst\s+look\b|\bunboxing\b", re.IGNORECASE),
    ),
    "theft_or_crime": (
        re.compile(r"\b(?:theft|thief|thieves|stole|stolen|steal|steals|stealing|burglar\w*|robber\w*|heist)\b",
                   re.IGNORECASE),
    ),
}


def consumer_gadget_hit(headline: str | None) -> str | None:
    """Pure. The consumer/gadget kind ("retail_deal",
    "hardware_leak_or_benchmark", "product_review", "theft_or_crime")
    when the HEADLINE is consumer or gadget news, else None. See the
    comment above _CONSUMER_GADGET_PATTERNS for what stays out."""
    if not headline:
        return None
    for kind, patterns in _CONSUMER_GADGET_PATTERNS.items():
        if not any(pattern.search(headline) for pattern in patterns):
            continue
        if kind == "theft_or_crime" and _CONSUMER_THEFT_EXCLUSION_PATTERN.search(headline):
            continue
        if kind == "hardware_leak_or_benchmark" and _CONSUMER_LEAK_EXCLUSION_PATTERN.search(headline):
            continue
        return kind
    return None


_CONSUMER_GADGET_REASON = "consumer_gadget"


# --- Commentary and filler (editorial lane, 2026-12-18) ------------
# Production's High/Early list on 2026-12-18 held three kinds of item
# that report no event at a company:
#
#   1. personal-investing and market-wrap columns ("Constellation Energy
#      is more than an AI power play. Why I'm buying the stock", "Stocks
#      making the biggest moves premarket", "Here are Friday's biggest
#      analyst calls") — Background;
#   2. market-research report releases ("AI Infrastructure Market worth
#      $651.00 billion by 2032 - Exclusive Report by MarketsandMarkets")
#      — Background: the figure is a vendor's forecast for a whole
#      market, not money a company committed;
#   3. opinion, analysis, explainers, hobby projects and routine product
#      lifecycle notes ("Nvidia should do the chip sector a favor and cut
#      its guidance, Klay's Aadil Ebrahim says", "... can't fix AMD's
#      compute gap", "what it takes to put ASUS AI POD ... into
#      production", "Dev's open-source program lets Nvidia and AMD GPUs
#      share VRAM", "Windows Server 2016 ... reach end of support") —
#      never High, capped at Watchlist (Early). Such a headline that
#      ALSO reports a concrete company action with an amount (a deal,
#      contract, capex, guidance change, layoff, acquisition) keeps its
#      tier: the action is the event. An outlet's own analysis or
#      opinion label ("[Focus]", "[Analysis]", "Analysis:", "Op-ed:")
#      never gets that exception: "[Focus] TSMC's $22.6B Texas Bet Sets
#      Up 2nm Showdown" is Early.
#      Same cap, added the same day (3a-3d):
#      a. third-party estimates: market-share figures, research-firm and
#         broker numbers, analyst forecasts, price targets and rating
#         changes ("Samsung Earnings Forecast Cut as ...", "Goldman Sachs
#         Cuts Samsung, SK hynix Price Targets"). A company's own
#         guidance change ("Micron cuts its revenue forecast") is not
#         one; only a company's own deal-type action with an amount is
#         an exception, never the estimate's own "cut" or "raise";
#      b. patents: "secures/granted/files patent", never a patent suit,
#         verdict or licence;
#      c. statement-only headlines: "..., says X" / "X says ..." with no
#         company action verb anywhere ("China can have our AI chip
#         hand-me-downs ..., says Uncle Sam's bean counter"). "X says it
#         will cut 1,000 jobs" and "X says it has halted shipments" keep
#         their tier;
#      d. race / showdown / rivalry / "tests ... crown" framing with no
#         company action with an amount ("Micron-Apple Alliance Tests
#         Korea's Memory Crown"). "Samsung triples Texas chip investment
#         to $133b in 2nm race" keeps its tier.
#
# Headline patterns only, never the publisher (the same outlets run
# real news), and the editorial lane only: classify_issuer_story and
# the filing tiers (filing_signal_tiers.py) never call these. Each
# pattern is narrow and names what stays out:
#   - "Sen. Kevin Cramer says ..." is not Jim Cramer's column;
#   - "Samsung Raises HBM Market Share To 35%" is not "Market Size,
#     Share" and not a research report;
#   - "Intel upgrades bundle CPU coolers" is not a rating change;
#   - a consumer review or "hands-on" piece is already Background
#     (consumer_gadget_hit), which runs first.
_MARKET_COLUMN_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "personal_investing": (
        re.compile(r"\bwhy\s+i(?:['\u2019]|\s+a)?m\s+(?:buying|selling|adding|holding|betting|bullish|bearish|"
                   r"trimming|not\s+selling)\b", re.IGNORECASE),
        re.compile(r"\bi(?:['\u2019]|\s+a)m\s+(?:buying|selling|betting\s+on|adding\s+to|trimming)\b", re.IGNORECASE),
        re.compile(r"\bi\s+(?:just\s+)?(?:bought|sold)\s+(?:more\s+)?(?:shares|the\s+stock|this\s+stock)\b", re.IGNORECASE),
        re.compile(r"\b(?:stocks?|shares)\s+to\s+(?:buy|watch|sell|own|avoid|consider)\b", re.IGNORECASE),
        re.compile(r"\bshould\s+you\s+buy\b|\bis\s+it\s+(?:time|too\s+late)\s+to\s+buy\b|\bbuy\s+the\s+dip\b",
                   re.IGNORECASE),
        re.compile(r"\bwhat\s+investors\s+should\s+do\b|\bsays\s+it(?:['\u2019]|\si)s\s+a\s+(?:buy|sell)\b",
                   re.IGNORECASE),
        # Jim Cramer's columns, never "Sen. Kevin Cramer says ...".
        re.compile(r"\bjim\s+cramer\b|^\W*cramer(?:\s*:|\s+(?:says|sees|thinks)\b)", re.IGNORECASE),
    ),
    "market_wrap": (
        re.compile(r"\bstocks?\s+making\s+(?:the\s+)?biggest\s+moves\b", re.IGNORECASE),
        re.compile(r"\bbiggest\s+analyst\s+calls\b", re.IGNORECASE),
        re.compile(r"\bthings\s+to\s+watch\s+in\s+the\s+stock\s+market\b|\bstock\s+market\s+today\b", re.IGNORECASE),
        re.compile(r"^\W*(?:stocks?|stock\s+futures|futures|dow|s&p(?:\s+500)?|nasdaq)\b.{0,140}:\s*live\s+updates\s*$",
                   re.IGNORECASE),
        re.compile(r"\b(?:seoul|tokyo|asian|asia-pacific|european|u\.s\.|wall\s+street|global|world)\s+"
                   r"(?:stocks|shares|markets|equities)\s+(?:rise|rises|fall|falls|rally|rallies|slide|slides|"
                   r"drop|drops|climb|climbs|gain|gains|sink|sinks|tumble|tumbles|jump|jumps|edge|edges|"
                   r"end|ends|close|closes|open|opens|extend|extends)\b", re.IGNORECASE),
    ),
}

_RESEARCH_REPORT_VENDOR_PATTERN = re.compile(
    r"\b(?:markets\s*and\s*markets|marketsandmarkets|grand\s+view\s+research|precedence\s+research|"
    r"fortune\s+business\s+insights|mordor\s+intelligence|allied\s+market\s+research|research\s+and\s+markets|"
    r"researchandmarkets(?:\.com)?|imarc(?:\s+group)?|market\s+research\s+future|persistence\s+market\s+research|"
    r"verified\s+market\s+(?:research|reports)|sns\s+insider|the\s+insight\s+partners|maximize\s+market\s+research|"
    r"future\s+market\s+insights|transparency\s+market\s+research|data\s+bridge\s+market\s+research|"
    r"polaris\s+market\s+research|straits\s+research|technavio|global\s+market\s+insights|"
    r"coherent\s+market\s+insights|spherical\s+insights|market\.us|towards\s+(?:healthcare|packaging|automotive|"
    r"chem\s+and\s+materials|fnb|ev\s+solutions|food\s+and\s+beverages))\b",
    re.IGNORECASE,
)
_MARKET_FORECAST_AMOUNT = r"(?:\$|usd\s*|us\$\s*|eur\s*|\u20ac)\s?\d[\d,.]*\s*(?:billion|million|trillion|bn|mn|b)?"
_RESEARCH_REPORT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bexclusive\s+report\s+by\b", re.IGNORECASE),
    re.compile(r"\bmarket\s+size\s*,?\s*(?:&|and)?\s*share\b", re.IGNORECASE),
    # "<X> Market worth $651.00 billion by 2032", "Market Size to Reach
    # USD 54.4 Billion by 2034", "Market to Hit USD 163.7 Billion by 2034".
    re.compile(r"\bmarket\b(?:\s+size)?\s+(?:is\s+)?(?:worth|valued\s+at|projected\s+to\s+(?:reach|hit)|"
               r"expected\s+to\s+(?:reach|hit)|set\s+to\s+(?:reach|hit)|to\s+(?:reach|hit|approach|surpass|exceed|"
               r"top|cross|grow\s+to))\s+" + _MARKET_FORECAST_AMOUNT + r".{0,60}?\bby\s+20\d\d\b",
               re.IGNORECASE),
    re.compile(r"\bmarket\b.{0,120}\bcagr\b|\bcagr\b.{0,120}\bmarket\b", re.IGNORECASE),
)

# Outlets' own labels. A labelled analysis or opinion piece is Early at
# most even when it names an amount ("[Focus] TSMC's $22.6B Texas Bet
# Sets Up 2nm Showdown"): the concrete-action exception never applies.
_LABEL_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "opinion_label": (
        re.compile(r"^\W*(?:op-ed|opinion|commentary|column|editorial|viewpoint|guest\s+post)\s*[:|\u2014\u2013-]",
                   re.IGNORECASE),
        re.compile(r"^\s*\[(?:opinion|column|editorial|viewpoint|commentary|op-ed)\]", re.IGNORECASE),
    ),
    "analysis_label": (
        re.compile(r"^\W*(?:analysis|explainer|in[\s-]depth|insight|focus)\s*[:|\u2014\u2013]", re.IGNORECASE),
        re.compile(r"^\s*\[(?:focus|analysis|in-depth|in\s+depth|explainer|insight|news\s+analysis|deep\s+dive)\]",
                   re.IGNORECASE),
    ),
}

_COMMENTARY_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "opinion": (
        # "Nvidia should ... cut its guidance, Klay's Aadil Ebrahim says":
        # a recommendation, attributed to one person at the end.
        re.compile(r"\bshould\b.{0,160},\s*[^,]{2,80}\s(?:says|said|argues|writes|thinks)\s*$", re.IGNORECASE),
    ),
    "analysis_or_explainer": (
        re.compile(r"\b(?:can(?:['\u2019]|no)t|won['\u2019]t)\s+(?:fix|solve|save|close)\b", re.IGNORECASE),
        re.compile(r"\bwhat\s+it\s+takes\s+to\b|\bwhat\s+you\s+need\s+to\s+know\b|\beverything\s+we\s+know\b",
                   re.IGNORECASE),
        re.compile(r"\bexplained\b|\bexplainer\b|\bdeep\s+dive\b", re.IGNORECASE),
        re.compile(r"^\W*sponsored\s*[:|\u2014\u2013-]|\b(?:sponsored|partner)\s+content\b", re.IGNORECASE),
    ),
    "hobby_project": (
        re.compile(r"^\W*dev['\u2019]?s\b|\b(?:hobbyist|homebrew|modder|modders|enthusiast['\u2019]?s?|fan-made)\b",
                   re.IGNORECASE),
        re.compile(r"^\W*open[- ]source\s+(?:program|tool|project|app|utility|driver|software|hack)\b", re.IGNORECASE),
    ),
    "product_lifecycle": (
        re.compile(r"\bend[- ]of[- ](?:support|life|sale|servicing)\b|\bextended\s+security\s+updates\b",
                   re.IGNORECASE),
        re.compile(r"\b(?:support|updates)\s+(?:ends|end|ending)\b|\bends\s+support\b", re.IGNORECASE),
    ),
    # Rule 3b: a patent grant or filing is Early at most. Never a patent
    # lawsuit, verdict, licence or royalty, which can be a material event.
    "patent": (
        re.compile(r"\b(?:secures?|secured|securing|granted|grants?|wins?|won|receives?|received|files?|filed|"
                   r"filing|obtains?|obtained|awarded|earns?|earned|registers?|registered|acquires?\s+)"
                   r"\b.{0,50}\bpatents?\b|\bpatents?\s+(?:granted|awarded|filed|registered|approved)\b",
                   re.IGNORECASE),
    ),
    # Rule 3d: a race / showdown / rivalry frame. Never a legal, proxy,
    # takeover or bidding battle, which is a company event.
    "competition_framing": (
        re.compile(r"\b(?:race|races|showdown|rivalry|duel|head-to-head)\b", re.IGNORECASE),
        re.compile(r"\btests?\b.{0,60}\bcrown\b", re.IGNORECASE),
        re.compile(r"(?<!legal\s)(?<!court\s)(?<!proxy\s)(?<!takeover\s)(?<!bidding\s)(?<!patent\s)"
                   r"(?<!antitrust\s)\bbattles?\b", re.IGNORECASE),
    ),
}
_PATENT_EXCLUSION_PATTERN = re.compile(
    r"\b(?:infring\w*|lawsuits?|suits?|sues?|sued|suing|litigation|dispute|court|itc|verdict|damages|"
    r"royalt\w*|licen[cs]\w*|invalidat\w*)\b",
    re.IGNORECASE,
)

# A concrete company action with an amount keeps a rule-3 headline's
# tier. Both halves are needed: an action word alone ("cut its guidance"
# as advice) or a figure alone ("a $30B backlog") is not enough.
_CONCRETE_ACTION_PATTERN = re.compile(
    r"\b(?:acquir(?:e|es|ed|ing)|acquisition|takeover|buys?|bought|merg(?:e|es|ed|er)|deal|contract|"
    r"orders?|agreement|signs?|signed|wins?|won|awarded|invest(?:s|ed|ing|ment)?|bets?|commit(?:s|ted|ting|ment)?|capex|capital\s+"
    r"(?:expenditure|spending)|spend(?:s|ing)?|raises?|raised|cuts?|lifts?|lowers?|lowered|slash(?:es|ed)?|"
    r"trims?|guidance|forecast|lay(?:s|ing)?\s+off|laid\s+off|layoffs?|job\s+cuts|stake)\b",
    re.IGNORECASE,
)
_CONCRETE_AMOUNT_PATTERN = re.compile(
    r"(?:\$|us\$|usd\s?|\u20ac|eur\s?|\u00a3|\u00a5|\u20a9|krw\s?|jpy\s?)\s?\d[\d,.]*"
    r"|\b\d[\d,.]*\s*(?:billion|million|trillion|bn|mn)\s+(?:won|yen|dollars|euros|yuan)\b"
    r"|\b\d[\d,.]*\s*(?:trillion|billion)\s+won\b"
    r"|\b\d[\d,]*\s+(?:jobs|employees|workers|staff|positions|roles)\b",
    re.IGNORECASE,
)

# Rule 3a: third-party estimates. A market-share figure, a research
# firm's or a broker's number, an analyst forecast, a price target or a
# rating change is someone else's estimate, not the company's own act.
# A company's own guidance change ("Micron cuts its revenue forecast")
# names the company as the actor and is never matched here.
_BROKERS = (
    r"goldman\s+sachs|morgan\s+stanley|jp\s?morgan|j\.p\.\s+morgan|citi(?:group)?|ubs|jefferies|bernstein|"
    r"mizuho|nomura|macquarie|bofa(?:\s+securities)?|bank\s+of\s+america|barclays|hsbc|deutsche\s+bank|"
    r"evercore(?:\s+isi)?|wedbush|td\s+cowen|piper\s+sandler|needham|raymond\s+james|loop\s+capital|rosenblatt|"
    r"keybanc|oppenheimer|cantor\s+fitzgerald|bnp\s+paribas|clsa|daiwa|smbc\s+nikko|kis|"
    r"korea\s+investment(?:\s+&\s+securities)?|kb\s+securities|mirae\s+asset(?:\s+securities)?|kiwoom(?:\s+securities)?|"
    r"nh\s+investment(?:\s+&\s+securities)?|samsung\s+securities|shinhan(?:\s+securities)?|hana\s+securities|"
    r"daishin(?:\s+securities)?|meritz(?:\s+securities)?|yuanta(?:\s+securities)?"
)
_RESEARCH_FIRMS = (
    r"trendforce|counterpoint(?:\s+research)?|omdia|idc|gartner|canalys|yole(?:\s+group)?|techinsights|"
    r"dell['\u2019]oro(?:\s+group)?|strategy\s+analytics|digitimes\s+research"
)
_THIRD_PARTY_ESTIMATE_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Rating changes only: never "Intel upgrades bundle CPU coolers" or
    # "SK hynix upgrades Japan operations" (a company's own upgrade).
    re.compile(r"\bprice\s+targets?\b|\b(?:up|down)graded\s+(?:by|to)\b|\bcredit\s+(?:rating\s+)?(?:up|down)grades?\b"
               r"|\bpossible\s+downgrade\b|\b(?:up|down)grades?\b.{0,40}\b(?:rating|to\s+(?:buy|sell|hold|neutral|"
               r"overweight|underweight|equal[- ]weight|outperform|underperform|market\s+perform))\b",
               re.IGNORECASE),
    re.compile(r"\banalysts?\s+(?:expects?|sees?|says?|estimates?|forecasts?|predicts?|projects?|warns?|believes?|"
               r"thinks?)\b|\b(?:analyst|consensus|street)\s+(?:estimates?|forecasts?|expectations?)\b",
               re.IGNORECASE),
    # "Samsung Earnings Forecast Cut as ...": a forecast changed with no
    # company as the actor.
    re.compile(r"\b(?:earnings|profit|revenue|sales|eps|operating[- ]profit|net[- ]profit)\s+(?:forecasts?|"
               r"estimates?|projections?|outlook)\s+(?:cut|raised|lowered|trimmed|slashed|revised|lifted|"
               r"upgraded|downgraded)\b", re.IGNORECASE),
    # "Samsung Raises HBM Market Share To 35%": share figures come from
    # research firms, never from the company's own filing.
    re.compile(r"\bmarket\s+share\b.{0,40}?\d+(?:\.\d+)?\s*(?:%|percent\b|per\s+cent\b)"
               r"|\d+(?:\.\d+)?\s*(?:%|percent|per\s+cent)\s+(?:global\s+)?market\s+share\b",
               re.IGNORECASE),
    re.compile(r"\b(?:" + _RESEARCH_FIRMS + r")\b", re.IGNORECASE),
    re.compile(r":\s*(?:" + _BROKERS + r")\s*$", re.IGNORECASE),
    re.compile(r"^\W*(?:" + _BROKERS + r")\s+(?:cuts?|raises?|lifts?|lowers?|trims?|hikes?|slashes)\b.{0,60}"
               r"\b(?:targets?|forecasts?|estimates?|ratings?|outlook)\b"
               r"|^\W*(?:" + _BROKERS + r")\s+(?:sees?|expects?|forecasts?|predicts?|estimates?|initiates?|"
               r"upgrades?|downgrades?)\b",
               re.IGNORECASE),
)
# For a third-party estimate, only a company's own deal-type action with
# an amount is an exception. "Cuts", "raises", "forecast" and "guidance"
# are the estimate itself ("Goldman cuts Samsung price target to $80").
_FIRM_ACTION_PATTERN = re.compile(
    r"\b(?:acquir(?:e|es|ed|ing)|acquisition|takeover|merg(?:e|es|ed|er)|deal|contract|orders?|agreement|"
    r"signs?|signed|wins?|won|awarded|invest(?:s|ed|ing|ment)?|commit(?:s|ted|ting|ment)?|capex|"
    r"lay(?:s|ing)?\s+off|laid\s+off|layoffs?|job\s+cuts|stake"
    r"|cut(?:s|ting)?\s+[\d,.]+\s+(?:jobs|employees|workers|staff|positions|roles))\b",
    re.IGNORECASE,
)

# Rule 3c: statement-only headlines. An attribution ("..., says X",
# "X says ...") with no company action verb anywhere in the headline. A
# statement that announces an action keeps its tier: "X says it will cut
# 1,000 jobs", "X says it has halted shipments", "..., sources say" after
# "halts China shipments".
_STATEMENT_ATTRIBUTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?:,|['\u2019\"\u201d])\s*['\u2019\"\u201d]?\s*[^,]{1,80}?\s(?:says|said|claims|warns|argues|"
               r"insists|admits|tells\s+\w+)\s*$", re.IGNORECASE),
    re.compile(r",\s*(?:says|said|claims|warns|argues|according\s+to)\s+[^,]{1,80}$", re.IGNORECASE),
    re.compile(r"^[^,:;]{2,80}?\s(?:says|say|said|tells|told|warns|claims|argues|insists|admits|believes|thinks)\b",
               re.IGNORECASE),
)
_STATEMENT_ACTION_VERBS = (
    "acquire acquires acquired acquiring buy buys bought buying sell sells sold selling sign signs signed "
    "invest invests invested investing build builds built building open opens opened close closes closed "
    "shut shuts halt halts halted halting suspend suspends suspended cancel cancels cancelled canceled "
    "scrap scraps scrapped drop drops dropped cut cuts cutting slash slashes slashed hire hires hired "
    "fire fires fired raise raises raised lower lowers lowered launch launches launched ship ships shipped "
    "shipping order orders ordered win wins won award awards awarded sue sues sued file files filed "
    "appoint appoints appointed name names named resign resigns resigned recall recalls recalled "
    "delay delays delayed ban bans banned block blocks blocked approve approves approved settle settles "
    "settled pay pays paid merge merges merged expand expands expanded stop stops stopped pause pauses "
    "paused exit exits exited restrict restricts restricted require requires required investigate "
    "investigates investigated investigating probe probes probed charge charges charged indict indicts "
    "indicted fine fines fined release releases released unveil unveils unveiled announce announces "
    "announced commit commits committed pledge pledges pledged agree agrees agreed tap taps tapped "
    "select selects selected supply supplies supplied deliver delivers delivered deploy deploys deployed "
    "license licenses licensed partner partners partnered retire retires retired spin spins reinstate "
    "reinstates reinstated hike hikes hiked fix fixes fixed patch patches patched"
).split()
_STATEMENT_ACTION_PATTERN = re.compile(
    r"\b(?:" + "|".join(_STATEMENT_ACTION_VERBS) + r"|lay(?:s|ing)?\s+off|laid\s+off|layoffs?|job\s+cuts|"
    r"deal|contract|acquisition|takeover)\b",
    re.IGNORECASE,
)

#: Rule-3 kinds in the order they are reported. A headline is capped by
#: the first kind it matches whose exception does not apply.
_COMMENTARY_KIND_ORDER: tuple[str, ...] = (
    "opinion_label", "analysis_label", "opinion", "analysis_or_explainer", "hobby_project",
    "product_lifecycle", "third_party_estimate", "patent", "statement_only", "competition_framing",
)

_MARKET_COLUMN_REASON = "market_column"
_RESEARCH_REPORT_REASON = "research_report"
_COMMENTARY_CAP_REASON = "commentary_cap"


def market_column_hit(headline: str | None) -> str | None:
    """Pure. "personal_investing" or "market_wrap" when the HEADLINE is
    a personal-investing or market-wrap column (rule 1), else None."""
    if not headline:
        return None
    for kind, patterns in _MARKET_COLUMN_PATTERNS.items():
        if any(pattern.search(headline) for pattern in patterns):
            return kind
    return None


def research_report_hit(headline: str | None) -> str | None:
    """Pure. "vendor" or "market_forecast" when the HEADLINE is a
    market-research report release (rule 2), else None."""
    if not headline:
        return None
    if _RESEARCH_REPORT_VENDOR_PATTERN.search(headline):
        return "vendor"
    if any(pattern.search(headline) for pattern in _RESEARCH_REPORT_PATTERNS):
        return "market_forecast"
    return None


def reports_concrete_action(headline: str | None) -> bool:
    """Pure. True when the HEADLINE reports a company action AND an
    amount (money or a job count): the rule-3 exception."""
    if not headline:
        return False
    return bool(_CONCRETE_ACTION_PATTERN.search(headline) and _CONCRETE_AMOUNT_PATTERN.search(headline))


def _commentary_kind_matches(kind: str, headline: str) -> bool:
    if kind in _LABEL_PATTERNS:
        return any(p.search(headline) for p in _LABEL_PATTERNS[kind])
    if kind in _COMMENTARY_PATTERNS:
        if not any(p.search(headline) for p in _COMMENTARY_PATTERNS[kind]):
            return False
        return not (kind == "patent" and _PATENT_EXCLUSION_PATTERN.search(headline))
    if kind == "third_party_estimate":
        return any(p.search(headline) for p in _THIRD_PARTY_ESTIMATE_PATTERNS)
    if kind == "statement_only":
        return (
            any(p.search(headline) for p in _STATEMENT_ATTRIBUTION_PATTERNS)
            and not _STATEMENT_ACTION_PATTERN.search(headline)
        )
    raise ValueError(kind)


def _commentary_exception_applies(kind: str, headline: str) -> bool:
    """The concrete-action exception for one rule-3 kind. Never for an
    outlet's analysis or opinion label; for a third-party estimate only
    a company's own deal-type action with an amount."""
    if kind in _LABEL_PATTERNS:
        return False
    if kind == "third_party_estimate":
        return bool(_FIRM_ACTION_PATTERN.search(headline) and _CONCRETE_AMOUNT_PATTERN.search(headline))
    return reports_concrete_action(headline)


def commentary_matches(headline: str | None) -> tuple[tuple[str, bool], ...]:
    """Pure. Every rule-3 kind the HEADLINE matches, in report order,
    each with whether its concrete-action exception keeps the tier."""
    if not headline:
        return ()
    return tuple(
        (kind, _commentary_exception_applies(kind, headline))
        for kind in _COMMENTARY_KIND_ORDER if _commentary_kind_matches(kind, headline)
    )


def commentary_hit(headline: str | None) -> str | None:
    """Pure. The rule-3 kind that caps the HEADLINE at Watchlist: the
    first kind it matches whose exception does not apply, else None."""
    for kind, kept in commentary_matches(headline):
        if not kept:
            return kind
    return None


def filler_background_reason(headline: str | None) -> str | None:
    """Pure. The Background reason for rules 1-2 ("market_column:<kind>"
    or "research_report:<kind>"), else None."""
    column = market_column_hit(headline)
    if column is not None:
        return f"{_MARKET_COLUMN_REASON}:{column}"
    report = research_report_hit(headline)
    if report is not None:
        return f"{_RESEARCH_REPORT_REASON}:{report}"
    return None


def cap_commentary(
    tier: NewsMaterialityTier, reasons: tuple[str, ...], headline: str | None,
) -> tuple[NewsMaterialityTier, tuple[str, ...]]:
    """Pure. Rule 3: a HIGH_SIGNAL commentary headline drops to
    WATCHLIST, the original gate kept behind "commentary_cap:<kind>:".
    Never raises a tier; anything else passes through."""
    if tier is not NewsMaterialityTier.HIGH_SIGNAL:
        return tier, reasons
    kind = commentary_hit(headline)
    if kind is None:
        return tier, reasons
    capped_from = reasons[0] if reasons else "unknown"
    return NewsMaterialityTier.WATCHLIST, (f"{_COMMENTARY_CAP_REASON}:{kind}:{capped_from}",) + reasons


# --- Gate G: leadership / governance change -----------------------
# A change at the top of a company is a material event with no number
# in it, so none of the existing gates reliably catch one. Gate A2 is
# earnings, A4 dividends, B and B2 need a quantified magnitude, C needs
# a taxonomy phrase next to an anchor, D needs reporting verbs plus one
# of those. A clean "X appointed CEO" headline satisfies none of them
# and lands at Watchlist on the taxonomy fallback, or at Background.
# This is the news-lane counterpart of the 8-K Item 5.02 tier already
# agreed for the filings bridge (filing_signal_tiers.py): the same
# event arriving through a filing is High Signal, so the same event
# arriving through a publisher should be too.
#
# Headline-scoped, like every other post-headline-ceiling rule: the
# change has to be what the story is announcing, not something the body
# mentions in passing.
#
# Bare "president" is deliberately NOT a role here. "U.S. President …
# names …" is a government headline, not a governance change, and the
# role adds almost nothing in practice — corporate headlines say CEO.
_GOVERNANCE_ROLE_PATTERN = re.compile(
    r"\b(?:"
    r"chief\s+(?:executive|financial|operating|technology|technical|legal|accounting)\s+officers?|"
    r"ceo|cfo|coo|cto|"
    r"chair(?:man|woman|person)?|"
    r"board\s+of\s+directors?|board\s+members?|boardroom|"
    r"chiefs?|co-chief|executive\s+chair(?:man|woman)?"
    r")\b",
    re.IGNORECASE,
)
# The change itself. Agent verbs and the nouns that stand in for them in
# headlinese ("CEO succession", "boardroom shake-up").
_GOVERNANCE_CHANGE_PATTERN = re.compile(
    r"\b(?:"
    r"appoint(?:s|ed|ment|ments)?|names?|named|naming|"
    r"promot(?:es?|ed|ion|ions)|elevat(?:es?|ed)|"
    r"resign(?:s|ed|ation|ations)?|steps?\s+down|stepped\s+down|"
    r"depart(?:s|ed|ure|ures)?|exits?|retir(?:es?|ed|ement)|"
    r"oust(?:s|ed|er)?|replac(?:es?|ed|ing|ement)|succeed(?:s|ed)|succession|"
    r"reinstat(?:es?|ed)|returns?\s+as|takes?\s+over\s+as|to\s+lead|"
    r"hires?|retains?|shake-?up|reshuffle"
    r")\b",
    re.IGNORECASE,
)
# Aggregate HR reporting is not a governance change: "Samsung Cuts
# Executive Promotions by 18.6%" is a budget story that happens to use
# the vocabulary. A percentage or a count alongside an aggregate noun
# is the tell. (Such items can still reach High Signal through Gate B
# on their own quantified merits — this only stops Gate G claiming
# them.)
_GOVERNANCE_AGGREGATE_PATTERN = re.compile(
    r"\b(?:promotions?|layoffs?|job\s+cuts?|headcount|staff|workforce|employees?)\b",
    re.IGNORECASE,
)
_GOVERNANCE_PROXIMITY_CHARS = 60
# A Japanese company's Audit & Supervisory Board (kansayaku-kai) is a
# statutory audit body, not its board of directors or executive team.
# "Notice regarding the Resignation of an Audit & Supervisory Board
# Member" (Nabtesco, 2026-12-15 Japan IR batch) is not a change at the
# top of the company, so the phrase is removed before the role search.
# A change of representative directors is caught by the timely-
# disclosure vocabulary instead.
_AUDIT_SUPERVISORY_BOARD_PATTERN = re.compile(
    r"\baudit\s*(?:&|and)\s*supervisory\s+board(?:\s+members?)?\b", re.IGNORECASE,
)


# Issuer lane (2026-12-17): High only for a change of CEO or CFO. The
# repair dry run on 2026-12-17 showed Gate G promoting board appointments
# and retirements ("AMD Appoints Tim Ryan to Board of Directors"), other
# officers ("Equinix Names DD Dasgupta as Chief Marketing Officer") and a
# non-change ("Arm CEO Rene Haas affirms long-term commitment to lead ...")
# to High. On the issuer lane a board seat or another officer is
# Background (_board_or_officer_change_hit); "affirms" is not a change.
# "NVIDIA Board Reinstates Jensen Huang as President, CEO and Board
# Director" stays High. The editorial lane keeps the broader Gate G.
# CEO-equivalent roles (2026-12-17): at Japanese and Korean issuers the
# top executive is the President / Representative Director (代表取締役,
# 대표이사). Bare "President" is NOT a role: a US-style division or
# subsidiary head ("Appoints Dave Zack President of Space & Mission
# Systems", "Names ... President of Americas") is another officer. It
# counts only as "President and CEO", "Representative Director and
# President", or in "Change of/in President".
# A deputy, assistant or associate CFO is another officer (2026-12-18:
# Synopsys's "Chief Accounting Officer and Deputy Chief Financial
# Officer" read as a CFO change).
_CEO_CFO_ROLE_PATTERN = re.compile(
    r"(?<!deputy\s)(?<!assistant\s)(?<!associate\s)"
    r"\b(?:chief\s+(?:executive|financial)\s+officers?|co-?ceos?|ceos?|cfos?|"
    r"representative\s+directors?(?:\s*(?:,|and|&)\s*president)?|"
    r"president\s*(?:and|&)\s*(?:ceo|chief\s+executive\s+officer|representative\s+director))\b"
    r"|대표이사|代表取締役",
    re.IGNORECASE,
)
_CEO_CFO_CHANGE_PATTERN = re.compile(
    r"\b(?:"
    r"appoint(?:s|ed|ment|ments)?|names?|named|naming|"
    r"promot(?:es?|ed|ion)|elevat(?:es?|ed)|"
    r"resign(?:s|ed|ation)?|steps?\s+down|stepped\s+down|"
    r"depart(?:s|ed|ure)?|exits?|retir(?:es?|ed|ement)|"
    r"oust(?:s|ed|er)?|remov(?:es?|ed|al)|replac(?:es?|ed|ing|ement)|"
    r"succeed(?:s|ed)|successor|succession|reinstat(?:es?|ed|ement)|"
    r"interim|transition|returns?\s+as|takes?\s+over\s+as|hires?"
    r")\b"
    # Korean and Japanese change words; no word boundary inside CJK text
    # ("대표이사변경", "代表取締役の異動").
    r"|변경|선임|사임|해임|취임|교체|사퇴|異動|選任|辞任|就任|交代|退任|解任",
    re.IGNORECASE,
)
# "Change of President", "Changes in Representative Directors", "Change
# of CEO": "change" is a change word only right before a top role. It is
# never a change word on its own ("CEO Says AI Will Change ...").
_TOP_ROLE_CHANGE_PHRASE_PATTERN = re.compile(
    r"\bchanges?\s+(?:of|in|to)\s+(?:the\s+|its\s+|our\s+)?(?:new\s+)?"
    r"(?P<role>representative\s+directors?(?:\s*(?:,|and|&)\s*president)?|president(?:\s*(?:and|&)\s*(?:ceo|representative\s+director))?|"
    r"ceo|cfo|chief\s+(?:executive|financial)\s+officer)\b",
    re.IGNORECASE,
)
# Reaffirming a CEO's commitment, contract or role is not a change.
_NOT_A_LEADERSHIP_CHANGE_PATTERN = re.compile(r"\b(?:re)?affirm(?:s|ed|ing)?\b|\bcommitment\b", re.IGNORECASE)
# A seat on the board: "... Kimberly Fields to Board of Directors",
# "Ellen Rubin Joins Quanta Services Board of Directors", "Retirement of
# ... from Board of Directors". A CEO title in such a headline is the new
# director's job elsewhere ("ATI Chair, President and Chief Executive
# Officer"), not a change at this company.
_BOARD_SEAT_PATTERN = re.compile(
    r"\b(?:to|joins?|joined|from|on)\s+(?:its\s+|the\s+|our\s+)?(?:[\w&.'’-]+\s+){0,3}board\s+of\s+directors\b"
    r"|\b(?:to|joins?|joined|from)\s+(?:its|the|our)\s+board\b",
    re.IGNORECASE,
)


def _ceo_cfo_change_hit(headline: str) -> tuple[str, str] | None:
    """(role, change) when the headline announces a change of CEO or
    CFO, or of a CEO-equivalent (Representative Director, President in
    "President and CEO" / "Change of President", 대표이사, 代表取締役): the
    role and a change word within _GOVERNANCE_PROXIMITY_CHARS, or a
    "Change of/in <role>" phrase; never a board seat or a reaffirmation."""
    if not headline or _NOT_A_LEADERSHIP_CHANGE_PATTERN.search(headline) or _BOARD_SEAT_PATTERN.search(headline):
        return None
    phrase = _TOP_ROLE_CHANGE_PHRASE_PATTERN.search(headline)
    if phrase:
        return phrase.group("role"), "change"
    for role in _CEO_CFO_ROLE_PATTERN.finditer(headline):
        for change in _CEO_CFO_CHANGE_PATTERN.finditer(headline):
            if role.start() <= change.start():
                distance = change.start() - role.end()
            else:
                distance = role.start() - change.end()
            if distance <= _GOVERNANCE_PROXIMITY_CHARS:
                return role.group(0), change.group(0)
    return None


def states_ceo_or_cfo_change(text: str | None, *, bare_president_is_ceo: bool = True) -> bool:
    """Pure. True when `text` announces a change of CEO or CFO (or a
    CEO-equivalent), by the issuer-lane rule (_ceo_cfo_change_hit): a
    board seat, another officer or a reaffirmation is not. Used for the
    EDGAR 8-K Item 5.02 tier on the filing's dated event sentence
    (filing_signal_tiers.tier_for_edgar_governance, 2026-12-18).

    With bare_president_is_ceo=False (EDGAR), "Change of President"
    alone is not a CEO change: a US registrant's President is its own
    office (states_company_president_change)."""
    if not text:
        return False
    hit = _ceo_cfo_change_hit(text)
    if hit is None:
        return False
    return bare_president_is_ceo or hit[0].strip().lower() != "president"


# EDGAR 8-K Item 5.02 (2026-12-18, the product owner's rule): an
# appointment or departure of the REGISTRANT'S OWN President is material
# but not a CEO change (Watchlist / Early). "President and Chief
# Executive Officer" is a CEO change (High, above). A division, segment,
# business-unit, regional or subsidiary President is another officer
# (Background). Read on the filing's dated event sentence only.
#   company:  "appointed as President of AMD" (AMD is the sentence's
#             defined name for the registrant), "promoted to President
#             and Chief Operating Officer", "the Company's President",
#             "President of the Company", "President, effective ...";
#   not:      "Vice President" in any form, "Group President",
#             "President of the Compute and Graphics Group", "President,
#             Intel Foundry", "President of X, a wholly owned subsidiary".
# Anything that is not clearly the registrant's own office stays
# Background: the rule never raises a filing on a guess.
_PRESIDENT_WORD_PATTERN = re.compile(r"(?<!vice\s)(?<!vice-)\bpresident\b", re.IGNORECASE)
_UNIT_HEAD_BEFORE_PATTERN = re.compile(
    r"\b(?:group|division(?:al)?|segment|sector|region(?:al)?|business(?:\s+unit)?|unit|area|country|"
    r"subsidiary|executive\s+vice|senior\s+vice|vice)[\s-]+$",
    re.IGNORECASE,
)
# What follows "President" that names something it heads: "of"/"for"/a
# dash, then a name. Company-level only when that name is the registrant.
_PRESIDENT_OF_PATTERN = re.compile(r"\s*(?:,\s*)?(?:of|for|[-–—])\s+(?P<rest>.*)", re.IGNORECASE | re.DOTALL)
# After "President," an officer title, a date or a lower-case word
# continues the same office ("President, Chief Operating Officer",
# "President, effective January 1"); a capitalised name names a unit
# ("President, Intel Foundry").
_PRESIDENT_COMMA_PATTERN = re.compile(r"\s*,\s*(?P<rest>.*)", re.DOTALL)
_OFFICE_CONTINUATION_PATTERN = re.compile(
    r"(?:chief|ceo|cfo|coo|cto|treasurer|secretary|chair(?:man|woman|person)?|director|general\s+counsel|"
    r"january|february|march|april|may|june|july|august|september|october|november|december)\b",
    re.IGNORECASE,
)
# "Change of President", "a change in its President": "change" is a
# change word only right before the office (as _TOP_ROLE_CHANGE_PHRASE_PATTERN).
_PRESIDENT_CHANGE_PHRASE_BEFORE = re.compile(r"\bchanges?\s+(?:of|in|to)\s+(?:the\s+|its\s+|our\s+)?(?:new\s+)?$", re.IGNORECASE)
_GENERIC_REGISTRANT_REFERENCES = ("the company", "the corporation", "the registrant", "the bank", "the partnership")
# A name the sentence itself defines in quotes: (“AMD”), (the “Company”),
# (“Coherent” or the “Company”).
_DEFINED_NAME_PATTERN = re.compile(r"[“\"]\s*([^”\"]{2,60}?)\s*[”\"]")
_LEGAL_SUFFIX_PATTERN = re.compile(
    r"[\s,]+(?:inc|incorporated|corp|corporation|co|company|ltd|limited|plc|llc|n\.?v|s\.?a|ag|holdings)\.?$",
    re.IGNORECASE,
)


def _registrant_references(text: str, registrant_names: tuple[str, ...]) -> tuple[str, ...]:
    refs = set(_GENERIC_REGISTRANT_REFERENCES)
    candidates = list(registrant_names) + _DEFINED_NAME_PATTERN.findall(text)
    for name in candidates:
        name = (name or "").strip()
        while name:
            refs.add(name.lower())
            refs.add(f"the {name.lower()}")
            shorter = _LEGAL_SUFFIX_PATTERN.sub("", name).strip()
            if shorter == name:
                break
            name = shorter
    return tuple(sorted((r for r in refs if len(r) >= 2), key=len, reverse=True))


def _names_registrant(rest: str, refs: tuple[str, ...]) -> bool:
    """True when `rest` starts with the registrant itself, not with one
    of its units: "the Company" yes, "the Company's Americas region" no."""
    head = rest.lstrip().lower()
    for ref in refs:
        if not head.startswith(ref):
            continue
        after = head[len(ref):]
        if after and (after[0].isalnum() or after[0] == "&"):
            continue
        if after[:2] in ("'s", "’s"):
            return False
        return True
    return False


def _is_company_president(text: str, match: re.Match, refs: tuple[str, ...]) -> bool:
    if _UNIT_HEAD_BEFORE_PATTERN.search(text[: match.start()]):
        return False
    tail = text[match.end():]
    of_match = _PRESIDENT_OF_PATTERN.match(tail)
    if of_match:
        return _names_registrant(of_match.group("rest"), refs)
    comma_match = _PRESIDENT_COMMA_PATTERN.match(tail)
    if comma_match:
        rest = comma_match.group("rest")
        if not rest or not rest[0].isalpha() or rest[0].islower():
            return True
        return bool(_OFFICE_CONTINUATION_PATTERN.match(rest)) or _names_registrant(rest, refs)
    return True


def states_company_president_change(text: str | None, registrant_names: tuple[str, ...] = ()) -> bool:
    """Pure. True when `text` announces an appointment or departure of
    the registrant's own President (not a Vice President, and not the
    President of a division, segment, region or subsidiary): the office
    and a change word within _GOVERNANCE_PROXIMITY_CHARS, never a board
    seat or a reaffirmation. `registrant_names` are the filer's names
    (the sentence's own defined names are read from it as well). EDGAR
    8-K Item 5.02 only (filing_signal_tiers.tier_for_edgar_governance)."""
    if not text or _NOT_A_LEADERSHIP_CHANGE_PATTERN.search(text) or _BOARD_SEAT_PATTERN.search(text):
        return False
    refs = _registrant_references(text, registrant_names)
    for role in _PRESIDENT_WORD_PATTERN.finditer(text):
        if not _is_company_president(text, role, refs):
            continue
        if _PRESIDENT_CHANGE_PHRASE_BEFORE.search(text[: role.start()]):
            return True
        for change in _CEO_CFO_CHANGE_PATTERN.finditer(text):
            if role.start() <= change.start():
                distance = change.start() - role.end()
            else:
                distance = role.start() - change.end()
            if distance <= _GOVERNANCE_PROXIMITY_CHARS:
                return True
    return False


def _board_or_officer_change_hit(headline: str) -> bool:
    """Issuer lane: a governance headline that is not a CEO/CFO change (a
    board seat, another officer, a reaffirmation) and carries no
    quantified business event."""
    if not headline or _ceo_cfo_change_hit(headline) is not None:
        return False
    if _governance_change_hit(headline) is None and not _BOARD_SEAT_PATTERN.search(headline):
        return False
    return not _headline_has_quantified_business_event(headline, include_transactions=True)


def _governance_change_hit(headline: str) -> tuple[str, str] | None:
    """(role, change) when the headline announces a change at the top
    of a company, else None. Both terms must be present and within
    _GOVERNANCE_PROXIMITY_CHARS of one another, in either order, so
    that a role in one clause and an unrelated verb in another do not
    combine into a governance event."""
    if not headline:
        return None
    if _GOVERNANCE_AGGREGATE_PATTERN.search(headline) and _has_numeric_magnitude(headline):
        return None
    # Same-length blanking keeps every other match position unchanged.
    headline = _AUDIT_SUPERVISORY_BOARD_PATTERN.sub(lambda m: " " * len(m.group(0)), headline)
    for role in _GOVERNANCE_ROLE_PATTERN.finditer(headline):
        for change in _GOVERNANCE_CHANGE_PATTERN.finditer(headline):
            if role.start() <= change.start():
                distance = change.start() - role.end()
            else:
                distance = role.start() - change.end()
            if distance <= _GOVERNANCE_PROXIMITY_CHARS:
                return role.group(0), change.group(0)
    return None


def _classify_core(
    text: str, *, is_primary_disclosure: bool, is_independent_news: bool,
    headline: str = "", issuer_lane: bool = False,
) -> tuple[NewsMaterialityTier, tuple[str, ...]]:
    # Hard short-circuit, before any gate — see
    # _DISQUALIFYING_FORMAT_PATTERNS' own comment for why this cannot
    # live on the weak low-signal-format path.
    disqualifying_format = _disqualifying_format_hit(headline)
    if disqualifying_format is not None:
        return NewsMaterialityTier.BACKGROUND, (f"disqualifying_format:{disqualifying_format}",)
    # Issuer lane: a routine follow-up disclosure (an own-share status
    # report, a treasury-share cancellation, a results-date notice) is
    # Background before any gate, so a share count or percentage in its
    # body can never lift it.
    if issuer_lane:
        routine = _timely_disclosure_hit(headline, _TIMELY_DISCLOSURE_ROUTINE_PATTERNS)
        if routine is not None:
            return NewsMaterialityTier.BACKGROUND, (f"timely_disclosure_routine:{routine}",)
        # Before the generic Early caps: those step aside when the
        # headline says "financial results", and this one is about
        # results by definition.
        # Before the delay check and the Early caps: a disclaimer or a
        # recorded loss is High whatever else the title says.
        pre_gate_high = _timely_disclosure_hit(headline, _TIMELY_DISCLOSURE_PRE_GATE_HIGH_PATTERNS)
        if pre_gate_high is not None:
            return NewsMaterialityTier.HIGH_SIGNAL, (f"timely_disclosure:{pre_gate_high}",)
        # A board seat or another officer: Background before any gate, so
        # no excerpt figure lifts it (2026-12-17). A CEO/CFO change goes on
        # to Gate G.
        if _board_or_officer_change_hit(headline):
            return NewsMaterialityTier.BACKGROUND, ("timely_disclosure_routine:board_or_officer_change",)
        if _results_disclosure_delay_hit(headline):
            return NewsMaterialityTier.WATCHLIST, ("timely_disclosure:results_disclosure_delay",)
        early_cap = _timely_disclosure_hit(headline, _TIMELY_DISCLOSURE_EARLY_CAP_PATTERNS)
        if early_cap is not None and not _headline_carries_high_event(headline):
            return NewsMaterialityTier.WATCHLIST, (f"timely_disclosure:{early_cap}",)

    reasons: list[str] = []
    survey_content = _is_survey_or_research_content(text)
    # Computed once here rather than at Gate C, because Gate G below
    # needs the same two guards and runs first.
    uncertain_reporting_g = _has_rumor_or_negated_confirmation_language(text)
    interview_format_g = _is_interview_or_podcast_format(text)
    # Weak-path-only block (see "Low-signal formats" in the docstring).
    low_signal_format = _low_signal_format_hit(headline, issuer_lane=issuer_lane)

    if is_primary_disclosure:
        reasons.append("primary_disclosure")

    # Gate A2 — earnings, only when not disqualified by scheduling
    # language (see "Earnings vs. scheduling" in the module docstring).
    earnings_hit = _earnings_hits(text, headline)
    scheduling_hit = _contains_any(text, _SCHEDULING_KEYWORDS)
    unambiguous_actual_result = bool(_contains_any(text, _UNAMBIGUOUS_ACTUAL_RESULT_KEYWORDS))
    earnings_qualifies = bool(earnings_hit) and (not scheduling_hit or unambiguous_actual_result)
    if earnings_qualifies:
        reasons.append(f"formal_earnings_materials:{earnings_hit[0]}")

    # Gate A4 — explicit material dividend action, unconditional.
    dividend_action_hit = _matched_dividend_actions(text)
    if dividend_action_hit:
        reasons.append(f"material_dividend_action:{dividend_action_hit[0]}")

    anchor_hits = _strip_consumer_pricing_anchors_if_deal_framed(text, _matched_anchor_keywords(text, _MATERIALITY_ANCHOR_KEYWORDS))
    numeric_hit = _has_numeric_magnitude(text)
    if anchor_hits and numeric_hit and not survey_content:
        reasons.append(f"quantified_change:{anchor_hits[0]}")

    # Gate B2 — quantified capital return (buyback/repurchase/tender
    # offer + a real number), independent of survey suppression (these
    # terms are specific enough not to appear in survey write-ups).
    capital_return_quantified_hit = _contains_any(text, _CAPITAL_RETURN_QUANTIFIED_KEYWORDS)
    if capital_return_quantified_hit and numeric_hit:
        reasons.append(f"quantified_capital_return:{capital_return_quantified_hit[0]}")

    # Gate G — leadership/governance change (see _governance_change_hit).
    # Suppressed by the same rumor/interview/low-signal-format guards
    # Gates C and D use: "reportedly weighs replacing its CEO" is a
    # deliberation, not a change, and is capped to Watchlist elsewhere.
    # On the issuer lane a headline the timely-disclosure vocabulary
    # already names ("Changes in Representative Directors") keeps that
    # reason; Gate G does not add a second one for the same event.
    if issuer_lane:
        governance_hit = (
            None if _timely_disclosure_hit(headline, _TIMELY_DISCLOSURE_HIGH_PATTERNS) is not None
            else _ceo_cfo_change_hit(headline)
        )
    else:
        governance_hit = _governance_change_hit(headline)
    if governance_hit and not uncertain_reporting_g and not interview_format_g and not low_signal_format:
        reasons.append(f"governance_change:{governance_hit[0].lower()}:{governance_hit[1].lower()}")

    # Gate C uses the deploy-family-excluded anchor pool — see
    # _TAXONOMY_PAIRING_ANCHOR_KEYWORDS' own comment. A deploy-family
    # anchor still reaches High Signal here indirectly whenever it also
    # satisfies Gate B above (a real number is present).
    #
    # Signals admission/materiality precision fix (P0/P1): Gate C's own
    # qualifying condition now requires (a) the taxonomy phrase and
    # anchor to co-occur locally (same sentence or one of two adjacent
    # sentences — see _taxonomy_anchor_local_hits' own comment), (b) no
    # rumor/negated-confirmation language, and (c) no interview/podcast-
    # format marker. The GLOBAL, whole-text taxonomy_hits computation
    # below is deliberately UNCHANGED and still drives the Watchlist
    # "on_taxonomy_no_anchor" fallback further down — only whether Gate
    # C itself qualifies for HIGH_SIGNAL is tightened.
    uncertain_reporting = uncertain_reporting_g
    interview_format = interview_format_g
    taxonomy_hits = _matched_taxonomy_buckets(text)
    local_hit = _taxonomy_anchor_local_hits(text)
    if local_hit and not survey_content and not uncertain_reporting and not interview_format and not low_signal_format:
        local_taxonomy_hits, local_anchor_hits = local_hit
        reasons.append(f"taxonomy_anchored_consequence:{local_taxonomy_hits[0]}:{local_anchor_hits[0]}")

    if is_independent_news:
        reporting_hit = _contains_any(text, _REPORTING_VERB_KEYWORDS)
        substantive = len((text or "").strip()) >= _SUBSTANTIVE_EXCERPT_MIN_CHARS
        if (
            reporting_hit and substantive and (taxonomy_hits or anchor_hits)
            and not uncertain_reporting and not interview_format and not low_signal_format
        ):
            reasons.append(f"credible_editorial_reporting:{reporting_hit[0]}")

    # Positive recall (issuer lane only): appended after every existing
    # gate, so an item that already qualifies keeps its original first
    # reason; never evaluated for a low-signal format, rumor/negation,
    # or interview framing (issuer_not_named returned before this call).
    recall_allowed = issuer_lane and not low_signal_format and not uncertain_reporting and not interview_format
    if recall_allowed:
        transaction_hit = _definitive_transaction_hit(headline)
        if transaction_hit:
            reasons.append(f"definitive_transaction:{transaction_hit}")
        commitment_hit = _quantified_commitment_hit(headline)
        if commitment_hit and not survey_content:
            reasons.append(f"quantified_commitment:{commitment_hit}")
        unit_hit = _headline_unit_quantity_hit(headline)
        # Only when no quantified gate has fired already: "Deploy up to
        # 2.8 GW" keeps its single quantified_change reason.
        if unit_hit and not survey_content and not any(r.startswith("quantified_") for r in reasons):
            reasons.append(f"quantified_units:{unit_hit}")
        disclosure_hit = _timely_disclosure_hit(headline, _TIMELY_DISCLOSURE_HIGH_PATTERNS)
        if disclosure_hit:
            reasons.append(f"timely_disclosure:{disclosure_hit}")

    if reasons:
        return NewsMaterialityTier.HIGH_SIGNAL, tuple(reasons)
    # Denial/rumor fallback fix (Signals precision follow-up, design/
    # SIGNALS_PRECISION_FOLLOWUP_RETAIL_BOILERPLATE_GUIDANCE_2026_09_16.md)
    # — uncertain_reporting (computed above, already gating Gates C/D)
    # now also gates this bare taxonomy-only Watchlist fallback: a
    # denial/rumor-shaped item with no hard-gate evidence at all drops
    # to BACKGROUND instead of surfacing at Watchlist. Never touches a
    # denial that independently clears a hard gate (A/A2/A4/B/B2, all
    # entirely unaffected by uncertain_reporting) — a substantive
    # issuer/regulator/court denial with concrete consequence still
    # reaches HIGH_SIGNAL above, before this fallback is ever reached.
    if taxonomy_hits and not uncertain_reporting and not low_signal_format:
        return NewsMaterialityTier.WATCHLIST, (f"on_taxonomy_no_anchor:{taxonomy_hits[0]}",)
    if recall_allowed:
        disclosure_watch = _timely_disclosure_hit(headline, _TIMELY_DISCLOSURE_WATCHLIST_PATTERNS)
        if disclosure_watch:
            return NewsMaterialityTier.WATCHLIST, (f"timely_disclosure:{disclosure_watch}",)
    capital_return_mention_hit = _contains_any(text, _CAPITAL_RETURN_MENTION_KEYWORDS)
    if capital_return_mention_hit:
        return NewsMaterialityTier.WATCHLIST, (f"capital_return_mention_no_qualifying_action:{capital_return_mention_hit[0]}",)
    if earnings_hit and not earnings_qualifies:
        return NewsMaterialityTier.WATCHLIST, (f"scheduling_notice_not_yet_substantive:{earnings_hit[0]}",)
    if recall_allowed:
        production_hit = _production_milestone_hit(headline)
        if production_hit:
            return NewsMaterialityTier.WATCHLIST, (f"production_milestone:{production_hit}",)
    if low_signal_format:
        return NewsMaterialityTier.BACKGROUND, (f"low_signal_format:{low_signal_format}",)
    return NewsMaterialityTier.BACKGROUND, ("off_taxonomy_no_anchor",)


# --- Headline ceiling (editorial lane only) ---------------------------
# Signals ranking fix (2026-11-23). Every gate above runs over
# headline + "\n" + excerpt, and the excerpt is the publisher's lede:
# arbitrary prose, dense with numbers and jargon. That let the excerpt
# decide the tier on its own while the headline — the one line that
# actually states the event — contributed nothing.
#
# Measured on the live feed, both of these reached High Signal with a
# headline that scores BACKGROUND entirely on its own:
#   "Homelabber's second-gen Optane build uses two RTX 3090s"
#       -> taxonomy_anchored_consequence, from excerpt text alone
#   "Act fast to score Intel's Core i7-14700K for its lowest price"
#       -> quantified_change:price cut, from excerpt text alone
#
# WHAT THIS IS NOT. The first version of this fix required the headline
# to clear a full gate by itself. That broke thirteen existing positive
# controls, and they were right to break: "Nvidia Raises GPU Prices by
# 15% Amid Tariff Pressures" plainly states a material event, but the
# anchor keyword list holds the phrase "price increase", which that
# headline does not contain. Requiring a headline to satisfy a
# keyword-and-number gate on its own rejects most real corporate news,
# because headlines are written in English rather than in gate
# vocabulary.
#
# WHAT IT IS. The headline must merely CARRY A MATERIALITY SIGNAL — a
# taxonomy phrase, an anchor keyword, a number, formal-action or
# earnings language, or a definitive transaction. That is a far weaker
# test than a gate, and it is the right one: it asks "is this headline
# about a corporate event at all", not "does this headline prove the
# event is material". The excerpt keeps every bit of its power to
# SUPPLY the proof; what it can no longer do is supply the subject too.
#
# ISSUER LANE IS EXEMPT. A company's own disclosure carries its
# materiality in the body by convention — the headline is the issuer's
# framing, often promotional, and "NVIDIA AI Factory Compute Is
# Becoming an Investable Asset Class" introduces a real $500bn
# financing commitment. Third-party editorial is where the noise was
# measured and where this applies.
#
# Capping never goes below WATCHLIST. An item whose excerpt shows real
# relevance is relevant; it just has not shown that the headline event
# is material, and Watchlist is exactly that statement.

_HEADLINE_CEILING_REASON_PREFIX = "headline_ceiling_applied"

# Headlines state events with VERBS; every other vocabulary in this
# module is nouns, which is why a headline-only test built from them
# rejected "KSAT Selected by Intuitive Machines..." — a real contract
# award with no anchor noun in it. Agent verbs only: a company doing
# something. Deliberately excludes "launch" (a product word, and
# already a space-taxonomy noun) and "report" (covered by the earnings
# vocabulary), both of which would otherwise match hedged geopolitical
# headlines like "Reports: Russia may launch...".
_CORPORATE_ACTION_HEADLINE_PATTERN = re.compile(
    r"\b(?:select(?:s|ed)?|award(?:s|ed)?|wins?|won|sign(?:s|ed)?|order(?:s|ed)?|"
    r"acquir(?:es?|ed)|buys?|bought|sells?|sold|divests?|appoint(?:s|ed)?|names?|named|"
    r"promot(?:es?|ed)|reinstat(?:es?|ed)|resigns?|steps? down|ousts?|"
    r"rais(?:es?|ed)|cuts?|lowers?|hikes?|expand(?:s|ed)|invest(?:s|ed)|"
    r"partner(?:s|ed)|secur(?:es?|ed)|agree(?:s|d)|complet(?:es?|ed)|"
    r"halts?|paus(?:es?|ed)|suspend(?:s|ed)|recalls?|settl(?:es?|ed)|"
    r"approv(?:es?|ed)|files?|filed|unveils?|commits?|committed|"
    r"announc(?:es?|ed)|discloses?|disclosed|"

    # Litigation. A lawsuit is a corporate event with a balance-sheet
    # consequence, and the vocabulary had none of it: "Japan's Furukawa
    # Electric Sues LG Chem Over DDF Patent Infringement" was demoted
    # for want of the word "sues".
    r"sues?|sued|suing|lawsuits?|countersues?|litigat(?:es?|ed|ion)|"
    r"appeals?|appealed|indicts?|indicted|fines?|fined|"
    # Deploy and test. Both describe something a company DID, as
    # distinct from something it is thinking about.
    r"tests?|tested|deploys?|deployed|certifi(?:es|ed)|qualifies|qualified|"
    r"ships?|shipping|shipped|delivers?|delivered)\b",
    re.IGNORECASE,
)

# "wins/loses a ruling" and "files suit" need two words to mean
# anything — bare "wins" is already in the list above, but bare
# "ruling" or "suit" is not an action.
_LITIGATION_PHRASE_PATTERN = re.compile(
    r"\b(?:files?|filed|filing)\s+(?:a\s+)?(?:suit|lawsuit|complaint|claim)\b"
    r"|\b(?:wins?|won|loses?|lost)\s+(?:a\s+|the\s+)?(?:ruling|appeal|case|verdict|judgment|judgement)\b"
    r"|\b(?:court|judge|jury|tribunal|regulator)\s+(?:rules?|ruled|orders?|ordered|finds?|found)\b",
    re.IGNORECASE,
)


def _headline_carries_materiality_signal(headline: str) -> bool:
    """Pure. True when the headline alone shows any sign of describing a
    corporate event. Deliberately permissive — this decides only
    whether the excerpt is allowed to carry an item to the top of the
    feed, so a false positive here costs one Watchlist-worthy item
    appearing as High Signal, while a false negative hides real news."""
    if not headline:
        return False
    return bool(
        _matched_taxonomy_buckets(headline)
        or _matched_anchor_keywords(headline, _MATERIALITY_ANCHOR_KEYWORDS)
        or _has_numeric_magnitude(headline)
        or _contains_any(headline, _FORMAL_ACTION_KEYWORDS)
        or _contains_any(headline, _EARNINGS_KEYWORDS)
        or _matched_dividend_actions(headline)
        or _definitive_transaction_hit(headline)
        or _CORPORATE_ACTION_HEADLINE_PATTERN.search(headline)
        or _LITIGATION_PHRASE_PATTERN.search(headline)
    )


# --- Watchlist caps ---------------------------------------------------
# Signals ranking calibration (2026-11-24). A tier below the
# disqualifying formats: these headlines ARE about something, so
# Background would hide real content, but none of them states a
# completed corporate event, so none belongs at the top of the feed.
#
# Each entry below is a shape observed in the live High Signal feed
# after the headline ceiling, the format block and deduplication had
# already run. The ceiling asks "is this headline about a corporate
# event at all"; these ask the narrower question "has the event
# actually happened".
_WATCHLIST_CAP_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    # DELIBERATIVE / SPECULATIVE. A company weighing a deal has not
    # done one. These words are the difference between an event and
    # somebody's account of a possible event, and the gates read them
    # as equivalent: "SoftBank's Son Weighed $1 Trillion Acquisition of
    # SK hynix" scored High Signal on the number alone.
    "deliberative_or_speculative": (
        re.compile(r"\b(?:weigh(?:s|ed|ing)|consider(?:s|ed|ing)|mulls?|mulling|explor(?:es|ing))\b", re.IGNORECASE),
        re.compile(r"\b(?:could|might|may)\s+\w+", re.IGNORECASE),
        re.compile(r"\b(?:reportedly|rumou?red|allegedly|said to be|is said to)\b", re.IGNORECASE),
        re.compile(r"\bin (?:advanced )?talks\b", re.IGNORECASE),
        re.compile(r"\b(?:eyeing|eyes)\s+(?:a\s+|an\s+)?\w+", re.IGNORECASE),
    ),
    # CONSUMER RETAIL PRICING. A genuine corporate pricing action
    # ("Nvidia Raises GPU Prices by 15%") must keep its tier, so this
    # matches the RETAIL framing — the sale, the bundle, the shopping
    # event — never the word "price" on its own.
    "consumer_retail_pricing": (
        re.compile(r"\b(?:black friday|cyber monday|prime day|boxing day|singles'? day)\b", re.IGNORECASE),
        re.compile(r"\b(?:deals?|discounts?|coupons?|vouchers?|bundles?)\b", re.IGNORECASE),
        re.compile(r"\b(?:lowest|best|cheapest)\s+price\b", re.IGNORECASE),
        re.compile(r"\b(?:save|saving)\s+\$?\d|\b\d+%\s+off\b|\$\d[\d,.]*\s+off\b", re.IGNORECASE),
        re.compile(r"\b(?:act fast|grab|score|snag|shop)\b", re.IGNORECASE),
        re.compile(r"\bon sale\b|\bsale\b(?!\s*(?:of|and)\b)", re.IGNORECASE),
    ),
    # TRADE-SHOW DEMONSTRATION. A product shown at a conference is a
    # product shown at a conference. Capped UNLESS the headline also
    # states a commercial outcome — see _states_commercial_outcome.
    "trade_show_demo": (
        re.compile(r"\bshows? off\b|\bshowcas(?:es|ing)\b|\bdemo(?:s|es|ing|nstrates)\b", re.IGNORECASE),
        re.compile(r"\bon display at\b|\bat its booth\b|\bbooth\b", re.IGNORECASE),
        re.compile(r"\bteas(?:es|ed|ing)\b|\bpreviews?\b", re.IGNORECASE),
    ),
    # VAGUE PROGRESS. Momentum language describing no discrete event:
    # "Google's Korea Maps push gains pace with investment plans".
    "vague_progress": (
        re.compile(r"\b(?:gains?|gather(?:s|ing)?|pick(?:s|ing)? up)\s+(?:pace|steam|momentum|speed|ground)\b", re.IGNORECASE),
        re.compile(r"\bmomentum (?:builds?|grows?|continues?)\b", re.IGNORECASE),
        re.compile(r"\b(?:push|drive|effort|bid)\s+(?:gains?|gather|continues?|accelerates?)\b", re.IGNORECASE),
        re.compile(r"\benters? its\b.{0,24}\bera\b", re.IGNORECASE),
    ),
}

#: A trade-show headline keeps its tier when it ALSO states a
#: commercial outcome — an order, a contract, a named customer, a
#: shipping date, general availability, a design win. Showing a
#: product is not news; selling it is.
_COMMERCIAL_OUTCOME_PATTERN = re.compile(
    # Transactions and commitments.
    r"\b(?:orders?|contracts?|design win|supply agreement|purchase agreement|"
    r"letter of intent|signs?|signed)\b"
    # Shipping for real, not a plan to sample later.
    r"|\b(?:general availability|now shipping|begins? shipping|starts? shipping|"
    r"volume production|mass production)\b"
    # A customer, but only where one is actually engaged. Bare
    # "customer" is far too loose: "customer samples expected in 2027"
    # is a sampling plan, and it kept the live Penguin trade-show item
    # at High Signal through this very exception.
    r"|\b(?:with|for|to)\s+(?:its\s+|three\s+|two\s+|several\s+|major\s+)?customers?\b"
    r"|\bcustomer (?:order|contract|win|agreement|commitment)s?\b",
    re.IGNORECASE,
)


def _states_commercial_outcome(headline: str) -> bool:
    return bool(_COMMERCIAL_OUTCOME_PATTERN.search(headline or ""))


def _watchlist_cap_hit(headline: str) -> str | None:
    """Pure. Returns the cap name when the headline matches one of
    these shapes, otherwise None. Headline only: a body that mentions a
    conference is not a conference announcement."""
    if not headline:
        return None
    for name, patterns in _WATCHLIST_CAP_PATTERNS.items():
        if not any(pattern.search(headline) for pattern in patterns):
            continue
        if name == "trade_show_demo" and _states_commercial_outcome(headline):
            # Shown AND sold. The commercial outcome is the event.
            continue
        return name
    return None


def _apply_headline_ceiling(
    combined: tuple[NewsMaterialityTier, tuple[str, ...]], headline: str,
    *, is_primary_disclosure: bool = False,
) -> tuple[NewsMaterialityTier, tuple[str, ...]]:
    """Pure. Returns `combined` unchanged unless it reached HIGH_SIGNAL
    on a headline that carries no materiality signal at all — in which
    case the tier drops to WATCHLIST and the original gate is preserved
    in the reasons, behind a marker naming what happened. Nothing is
    ever raised here, so this can only reduce what reaches the top of
    the feed."""
    combined_tier, combined_reasons = combined
    if combined_tier is not NewsMaterialityTier.HIGH_SIGNAL:
        return combined
    if is_primary_disclosure:
        # A filing or a regulator action is material because of WHAT IT
        # IS. Its headline is a form name or a docket line and was never
        # written to carry the event, so a headline test says nothing
        # about it.
        return combined

    # Checked BEFORE the signal test, because these shapes usually do
    # carry a signal — that is exactly why they reached High Signal.
    # "Black Friday" headlines carry pricing anchors; "weighed a $1
    # trillion acquisition" carries a number. The signal is real; the
    # completed event is not.
    cap_hit = _watchlist_cap_hit(headline)
    if cap_hit is not None:
        capped_from = combined_reasons[0] if combined_reasons else "unknown"
        return NewsMaterialityTier.WATCHLIST, (
            f"watchlist_cap:{cap_hit}:{capped_from}",
        ) + combined_reasons

    if _headline_carries_materiality_signal(headline):
        return combined
    capped_from = combined_reasons[0] if combined_reasons else "unknown"
    return NewsMaterialityTier.WATCHLIST, (
        f"{_HEADLINE_CEILING_REASON_PREFIX}:{capped_from}",
    ) + combined_reasons


def _editorial_is_primary_disclosure(text: str, source_category: SourceCategory) -> bool:
    """Extracted only so the shape of the primary-disclosure test stays
    readable now that classify_editorial_story does more than one thing."""
    return (
        source_category == SourceCategory.OFFICIAL_FILING
        or source_category in _GOVERNMENT_CATEGORY_QUALIFIES_BY_CATEGORY_ALONE
        or (
            source_category in _GOVERNMENT_CATEGORY_REQUIRES_ANCHOR
            and bool(_contains_any(text, _FORMAL_ACTION_KEYWORDS))
        )
    )


# --- Tracked-company requirement --------------------------------------
# Signals ranking (2026-11-24). A High Signal is a claim that something
# material happened to a company this product tracks. An item with no
# attributed tracked company cannot be that claim, however material its
# text reads.
#
# Measured on the live feed: 8 of 32 High Signals had NO identified
# company at all — both Russia satellite items, a Tuya earnings
# release (Tuya is not tracked), "AI server makers hike prices up to
# 45%", "Korea's exports forecast to exceed $1 tril.". Each is real
# news; none is news about a tracked issuer.
#
# WHY THIS IS A CAP AND NOT A REJECTION. An item with no tracked
# company can still be the first sign of something — a supply-chain
# constraint, a policy change, a price move across a sector. Watchlist
# is where a reader goes looking for that. Background would hide it.
#
# WHY matched_companies AND NOT identified_companies. The story's
# matched_companies field is the admission-VETTED subset; its
# identified_companies field is the raw, pre-attribution text match
# that this project's own design documents say must never drive a
# visible tag. Requiring the vetted list is the whole point: 25% of
# live High Signals had an empty raw match, and several of the rest
# had a WRONG one ("Nintendo Switch 2 bundles" attributed to NVIDIA),
# which is a separate defect this rule deliberately does not pretend
# to fix.

_NO_TRACKED_COMPANY_REASON = "no_tracked_company"


def cap_without_tracked_company(
    tier: NewsMaterialityTier,
    reasons: tuple[str, ...],
    attributed_companies: tuple[str, ...],
) -> tuple[NewsMaterialityTier, tuple[str, ...]]:
    """Pure. HIGH_SIGNAL requires at least one attributed tracked
    company; everything else passes through untouched. Never raises
    a tier, so this can only reduce what reaches the top of the feed.
    The original gate is preserved behind the marker, so the cap is
    auditable rather than an unexplained demotion."""
    if tier is not NewsMaterialityTier.HIGH_SIGNAL:
        return tier, reasons
    if attributed_companies:
        return tier, reasons
    capped_from = reasons[0] if reasons else "unknown"
    return NewsMaterialityTier.WATCHLIST, (f"{_NO_TRACKED_COMPANY_REASON}:{capped_from}",) + reasons


# --- Vague-headline flag ----------------------------------------------
# A marker, not a demotion. These headlines name a company and an
# approximate direction without a discrete event: "Nvidia gets more
# supplier capacity to meet AI demand", "Google's Korea Maps push
# gains pace". Some are genuinely the first report of something real,
# so demoting them all would lose signal — but they are worth counting
# before deciding, and worth showing to whoever reviews the feed.
#
# Recorded in materiality_reasons so it is queryable and visible on a
# card, and changes no tier. If the count turns out to be large and
# the items turn out to be noise, turning this into a cap is a
# one-line change to the caller.

_VAGUE_HEADLINE_REASON = "vague_headline"

_VAGUE_HEADLINE_PATTERNS: tuple[re.Pattern[str], ...] = (
    # "gets more X", "sees more X", "adds more X" — a direction with no
    # quantity, no counterparty and no date.
    re.compile(r"\b(?:gets?|sees?|adds?|gains?|wins?)\s+(?:more|further|additional|extra)\b", re.IGNORECASE),
    # "to meet demand", "amid demand", "on strong demand" — a reason
    # offered in place of an event.
    re.compile(r"\b(?:to meet|amid|on(?: strong| rising| weak)?)\s+\w*\s*demand\b", re.IGNORECASE),
    # "eyes", "looks to", "set to", "poised to", "on track to" — an
    # intention rather than an act. Distinct from the deliberative cap
    # above, which fires on explicit speculation.
    re.compile(r"\b(?:looks? to|set to|poised to|on track to|aims? to|plans? to)\b", re.IGNORECASE),
    # "ramps up", "doubles down", "steps up" without a figure.
    re.compile(r"\b(?:ramps?|steps?|scales?)\s+up\b|\bdoubles? down\b", re.IGNORECASE),
)


def headline_is_vague(headline: str) -> bool:
    """Pure. True when the headline describes a direction rather than a
    discrete event. Deliberately a flag and not a gate."""
    if not headline:
        return False
    if _has_numeric_magnitude(headline):
        # A number makes it concrete enough to stop calling it vague,
        # whatever the surrounding wording.
        return False
    return any(pattern.search(headline) for pattern in _VAGUE_HEADLINE_PATTERNS)


def flag_vague_headline(headline: str, reasons: tuple[str, ...]) -> tuple[str, ...]:
    """Appends the marker when the headline is vague. Never removes or
    reorders an existing reason, so reasons[0] stays the operative
    gate for every caller that reads it."""
    if not headline_is_vague(headline):
        return reasons
    if any(r.startswith(_VAGUE_HEADLINE_REASON) for r in reasons):
        return reasons
    return reasons + (_VAGUE_HEADLINE_REASON,)


_EXCERPT_ONLY_REASON_PREFIX = "excerpt_only_capped"


def classify_issuer_story(
    headline: str | None, excerpt: str | None, source_class: SourceClass,
    *, issuer_names: IssuerNameForms | None = None, source_is_issuer_bound: bool = False,
) -> tuple[NewsMaterialityTier, tuple[str, ...]]:
    """Issuer-lane classification (daily_news_pipeline.py). SourceClass is
    always OFFICIAL_COMPANY in this pipeline today (see SourceClass's own
    docstring) — REGULATORY_FILING is handled here for forward
    compatibility only, since the type itself already allows it.
    `headline`/`excerpt` accept None for input-robustness (see
    _combined_text) even though both live pipelines already guarantee a
    non-empty title before ever calling this function.

    `issuer_names` is optional (Signals quality pass): when supplied, an
    item that names the issuer in neither its headline nor its excerpt
    is BACKGROUND ("issuer_not_named"). Omitted, that check is off.
    `source_is_issuer_bound` (the item's source is one issuer's own IR
    feed) also turns it off: such a feed names its issuer by being that
    issuer's feed.
    Issuer-lane essay headlines are recognised either way (see "Low-
    signal formats" in the module docstring).

    High must be reachable from the headline alone, for EVERY issuer
    source (EVIDENCE_RULES G-H4, 2026-12-16; it was opt-in per source
    before). The Today High list and the Company timeline show no
    release excerpt at all, and a card shows at most its first 400
    characters, so an excerpt-only match ("battery capacity" deep in a
    product release, "reports third quarter" in a partner's boilerplate)
    is a tier the reader cannot check. When High is reached only with
    the excerpt, the tier is capped at Early and the original reasons
    are kept behind an "excerpt_only_capped:<reason>" marker. Nothing
    is ever raised here."""
    combined = _classify_issuer_text(
        headline, excerpt, source_class, issuer_names=issuer_names, source_is_issuer_bound=source_is_issuer_bound,
    )
    tier, reasons = combined
    if tier is not NewsMaterialityTier.HIGH_SIGNAL or not (excerpt or "").strip():
        return combined
    headline_tier, _ = _classify_issuer_text(
        headline, None, source_class, issuer_names=issuer_names, source_is_issuer_bound=source_is_issuer_bound,
    )
    if headline_tier is NewsMaterialityTier.HIGH_SIGNAL:
        return combined
    return NewsMaterialityTier.WATCHLIST, (f"{_EXCERPT_ONLY_REASON_PREFIX}:{reasons[0]}",) + reasons


def _classify_issuer_text(
    headline: str | None, excerpt: str | None, source_class: SourceClass,
    *, issuer_names: IssuerNameForms | None, source_is_issuer_bound: bool,
) -> tuple[NewsMaterialityTier, tuple[str, ...]]:
    text = _combined_text(headline, excerpt)
    if issuer_names is not None and not source_is_issuer_bound and not _issuer_is_named(text, issuer_names):
        return NewsMaterialityTier.BACKGROUND, ("issuer_not_named",)
    # No headline ceiling here — see its own comment above for why a
    # first-party issuer disclosure is exempt.
    return _classify_core(
        text, is_primary_disclosure=(source_class == SourceClass.REGULATORY_FILING),
        is_independent_news=False, headline=headline or "", issuer_lane=True,
    )


def classify_editorial_story(
    headline: str | None, excerpt: str | None, source_category: SourceCategory,
) -> tuple[NewsMaterialityTier, tuple[str, ...]]:
    """Editorial-lane classification (editorial_pipeline.py). The caller
    already has the item's own DailyNewsSourceEntry in scope at
    construction time, so its real `.category` is passed directly —
    never re-derived from source_feed_id here. `headline`/`excerpt`
    accept None for input-robustness — see classify_issuer_story's own
    docstring."""
    # Consumer and gadget news is never High (2026-12-18): Background
    # before any gate, so no figure or product name lifts it.
    consumer = consumer_gadget_hit(headline)
    if consumer is not None:
        return NewsMaterialityTier.BACKGROUND, (f"{_CONSUMER_GADGET_REASON}:{consumer}",)
    text = _combined_text(headline, excerpt)
    is_independent_news = source_category == SourceCategory.INDEPENDENT_NEWS
    is_primary_disclosure = _editorial_is_primary_disclosure(text, source_category)
    # Personal-investing / market-wrap columns and market-research
    # report releases are Background (2026-12-18, rules 1-2). A filing
    # or regulator action is never one, whatever its headline says.
    filler = None if is_primary_disclosure else filler_background_reason(headline)
    if filler is not None:
        return NewsMaterialityTier.BACKGROUND, (filler,)
    combined = _classify_core(
        text, is_primary_disclosure=is_primary_disclosure,
        is_independent_news=is_independent_news, headline=headline or "",
    )
    tier, reasons = _apply_headline_ceiling(
        combined, headline or "", is_primary_disclosure=is_primary_disclosure,
    )
    if is_primary_disclosure:
        # A filing or regulator action on the editorial lane keeps its
        # tier: its headline is a form or docket line, not commentary.
        return tier, reasons
    # Opinion, analysis, explainers, hobby projects and lifecycle notes
    # are never High (2026-12-18, rule 3).
    return cap_commentary(tier, reasons, headline)

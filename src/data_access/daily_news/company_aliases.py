"""Editorial Daily News v1 (design/DECISIONS.md) — deterministic company
alias generation for editorial-feed matching. Two independent alias
sources per company, kept in separate fields so each stays independently
auditable:

1. `aliases` — exactly one or two MECHANICAL, auto-derived aliases for
   every company in the Daily News universe (see `daily_news_company_names()`
   below): the exact company name, plus that same name with the single
   longest matching legal-suffix pattern stripped from its end (one pass
   only — never recursive, never a shorter "brand name" heuristic beyond
   this one mechanical rule). Unchanged behavior/shape from before the
   company-matched-news system-wide fix.
2. `brand_aliases` — a small, explicitly CURATED overlay (see
   `_BRAND_ALIAS_OVERLAY` below) of documented brand/common-name aliases
   for a company whose real-world editorial coverage commonly uses a name
   that a mechanical legal-suffix strip alone can't reach. Every entry
   requires an explicit human review and a real-world justification —
   never auto-derived, never guessed. Deliberately excludes any bare,
   ambiguous single-word brand name (e.g. bare "Amazon", "Meta",
   "Facebook") — those carry real false-positive risk (e.g. "Amazon"
   also names a river/rainforest) that capitalization alone does not
   remove; only low-ambiguity, multi-word or well-established-acronym
   aliases are added here, each with its own false-positive test in
   tests/test_company_aliases.py and tests/test_editorial_matching.py.
   A future broader brand-alias expansion is a separate, later reviewed
   decision, not part of this pass.

Every alias (mechanical or curated) is matched by editorial_matching.py
with regex word boundaries on both ends of the full (possibly
multi-word) phrase, so an alias never matches inside an unrelated word
or as a fragment of a longer word.

Deliberately excludes src.config.tracked_companies.TrackedCompany.
krx_code entirely — that field is a ticker/exchange code, not a company
name, and Editorial Daily News v1's own approved scope removes ticker
matching altogether.

Company universe (system-wide company-matched-news fix, design/
DECISIONS.md): `daily_news_company_names()` is the one shared,
data-driven source of truth for "every company Daily News should be
able to match editorial coverage for" — every active tracked company
(Radar's own scan universe) plus every `issuer_registry.DISCOVERY_STUBS`
entry added via the established Daily News source-admission process,
identified by that entry's own already-real `discovered_via` provenance
string (never a newly-invented marker), that is not already present in
tracked_companies.py. This is also what `src.ui.pages.daily_news`'s
company selector reads, so any company addable via either supported
mechanism — a real tracked-company addition, or a Daily-News-only
`DISCOVERY_STUBS` addition following the same established pattern
already used for Hewlett Packard Enterprise Company — is automatically
selectable and alias-matched with zero further code change. The ~21
unrelated 2026-08-20 portfolio-map seed-list `DISCOVERY_STUBS`
candidates (unverified, never part of Daily News, several explicitly
flagged ambiguous, no working feed) are deliberately excluded — only the
`discovered_via` marker already used for Quanta Services/nVent Electric/
Arista Networks/Cisco Systems/Hewlett Packard Enterprise is read."""
from __future__ import annotations

from dataclasses import dataclass

from src.config.issuer_registry import DISCOVERY_STUBS
from src.config.tracked_companies import TrackedCompany, get_tracked_companies

# The exact, already-real provenance string every Daily-News-only
# DISCOVERY_STUBS entry carries (Quanta Services, nVent Electric, Arista
# Networks, Cisco Systems, Hewlett Packard Enterprise Company) — never a
# newly-invented marker. A future Daily-News-only stub addition that
# follows this same established convention is picked up automatically.
_DAILY_NEWS_STUB_PROVENANCE = "Daily News official-feed verification (design/DECISIONS.md)"

# Curated brand-alias overlay (system-wide company-matched-news fix,
# design/DECISIONS.md) — every entry explicitly reviewed and approved;
# never auto-derived. Deliberately excludes bare "Amazon", "Meta",
# "Facebook" (real ambiguity risk a capitalization-only mitigation does
# not remove) — only low-ambiguity, multi-word or well-established-
# acronym aliases are included this pass.
_BRAND_ALIAS_OVERLAY: dict[str, tuple[str, ...]] = {
    # Multi-word, essentially zero real-world ambiguity.
    "Amazon.com, Inc.": ("Amazon Web Services", "AWS"),
    # Well-established, low-ambiguity in business/tech editorial
    # coverage; still matched case-sensitively (see editorial_matching.py)
    # as an additional deterministic mitigation.
    "Alphabet Inc.": ("Google",),
    "International Business Machines Corporation": ("IBM",),
    # Korea DART batch 2 (2026-12-16, design/DECISIONS.md), each approved
    # by the user by name. DART's own Korean name for Koh Young is "고영",
    # two characters and a common surname, so it is never matched; the
    # company's former and still-common Korean name "고영테크놀러지" and
    # its English short name "Koh Young" are (the latter not when a hyphen
    # follows: "Koh Young-ho" is a person — see _ALIAS_NOT_FOLLOWED_BY).
    # Lightron's DART Korean name "빛과전자" ("light and electronics") is
    # a generic phrase and is never matched; its brand "Lightron" is.
    "Koh Young Technology Inc.": ("Koh Young", "고영테크놀러지"),
    "LIGHTRON FIBER-OPTIC DEVICES INC.": ("Lightron",),
    # Bare common names (2026-12-18). Editorial headlines name these two
    # companies by the bare name almost always ("Marvell to buy Lumentum
    # in $115 billion all-stock deal", "Samsung expands Taylor, Texas
    # site to five fabs"), and neither mechanical alias ("Marvell
    # Technology", "Samsung Electronics") is in such a headline, so the
    # headline-actor veto (editorial_admission.py) found no tracked actor
    # and the stories lost every tag. Case-sensitive like every brand
    # alias. "Samsung" is guarded against the separate Samsung group
    # companies (_ALIAS_NOT_FOLLOWED_BY): "Samsung Group", "Samsung SDI",
    # "Samsung Electro-Mechanics" (tracked on its own) are not Samsung
    # Electronics.
    "Marvell Technology, Inc.": ("Marvell",),
    "Samsung Electronics": ("Samsung",),
    # A wholly owned subsidiary's own brand names its parent (subsidiary-
    # alias rule, design/DECISIONS.md 2026-12-18): Solidigm is SK hynix's
    # wholly owned NAND subsidiary, so "Solidigm confirms plans to build
    # a fab in the US" is an SK Hynix story.
    "SK Hynix": ("Solidigm",),
    # More bare names (2026-12-18, same rule as "Marvell"/"Samsung"
    # above). "Micron-Apple Alliance Tests Korea's Memory Crown", "Micron
    # announces $25 billion HBM packaging facility in New York state",
    # "AMD Shares Slide 8% on China Export-Control and Financing
    # Concerns" and "Hyosung Heavy deepens US push with local circuit
    # breaker production" name each company only this way.
    #   "Micron" is guarded against "Hana Micron" (a separate tracked
    #   company, _ALIAS_NOT_PRECEDED_BY) and "Micron Solutions" (an
    #   unrelated US company, _ALIAS_NOT_FOLLOWED_BY).
    #   "AMD" is the company's own ticker and short name; case-sensitive,
    #   so "amd" in a URL or word does not match.
    #   "Hyosung Heavy" is how Korean business media shorten Hyosung Heavy
    #   Industries; the mechanical alias needs "Industries".
    "Micron Technology": ("Micron",),
    "Advanced Micro Devices": ("AMD",),
    "Hyosung Heavy Industries Corporation": ("Hyosung Heavy",),
}

# Short-alias guard (Korea DART expansion, 2026-12-15, design/
# DECISIONS.md). For these registry names the mechanical suffix strip
# would leave a bare form that is also a common word, an unrelated
# acronym, an exchange, a tax or an event — "ISC" (the HPC conference),
# "TSE" (the Tokyo exchange), "LS", "PSK" (phase-shift keying), "SKC",
# "HPSP", "ZEUS", "TES", "Park Systems" ("state park systems"), "KOREA
# CIRCUIT" (the racing circuit), "OE Solutions" (original-equipment
# solutions). Matched case-insensitively, each would attribute unrelated
# news to the company. So the bare form is never generated: the second
# alias is the fuller form given here (the name with its legal-form word,
# no trailing period, so the word boundary after it still holds).
#
# Scope is deliberately narrow: only issuers added in the 2026-12-15
# batch and the 2026-12-16 batch 2, and only those reviewed as colliding. Every other company's
# aliases are produced exactly as before — pinned by
# tests/test_tracked_companies_dart_expansion.py.
#
# The bool says whether the company's DART Korean name (TrackedCompany.
# native_name, never typed here) is also matched. It is False where the
# DART name is itself the bare form ("ISC", "LS", "SKC", "HPSP") or the
# Korean word for something else ("제우스", Zeus).
_FULLER_FORM_ONLY: dict[str, tuple[str, bool]] = {
    "PSK INC.": ("PSK Inc", True),
    "ISC Co., LTD.": ("ISC Co", False),
    "LS Corp.": ("LS Corp", False),
    "TES Co., Ltd.": ("TES Co", True),
    "TSE Co., Ltd.": ("TSE Co", True),
    "ZEUS Co., Ltd.": ("ZEUS Co", False),
    "SKC LTD": ("SKC Ltd", False),
    "HPSP Co., Ltd.": ("HPSP Co", False),
    "Park Systems Corp.": ("Park Systems Corp", True),
    "KOREA CIRCUIT Co., Ltd.": ("KOREA CIRCUIT Co", True),
    "OE Solutions Co., Ltd.": ("OE Solutions Co", True),
    # Korea DART batch 2 (2026-12-16). Each collision named here was found
    # in DART's own corpCode.xml listed-company list or is a common word:
    #   PSK Holdings  "PSK" is phase-shift keying, and PSK Inc. (319660)
    #                 is a separate tracked company.
    #   Mirae         "Mirae"/"미래" is in 30+ listed names (Mirae Asset
    #                 and its funds, Mirae Technology, Mirae SCI ...), and
    #                 "미래산업" also means "future industry". Neither the
    #                 bare form nor the Korean name is matched.
    #   ProTec        "Protec" is a token of Protec Mems Technology (147760).
    #   S&S Tech      "S&S" begins S&SYS (0008Z0).
    #   DNF, SPG      "did not finish"; Simon Property Group's ticker.
    #   Contec        Japan's CONTEC Co., Ltd. and US Contec share the
    #                 English name; "컨텍" is matched as an exact token only,
    #                 which 마이크로컨텍솔 and 신화콘텍 never are.
    #   Solus         ends WebSolus and Iljin Hysolus in English; DART's
    #                 "Co. Ltd." is not a listed suffix, so the strip would
    #                 leave "...Materials Co." with a trailing period.
    #   Sanil         "산일" is in two listed real-estate fund names; only
    #                 the full "산일전기" is matched.
    #   AP Satellite  "Asia Pacific satellite" is ordinary market prose.
    "PSK HOLDINGS INC.": ("PSK Holdings", True),
    "MIRAE CORPORATION": ("Mirae Corp", False),
    "PROTEC Co., Ltd.": ("PROTEC Co", True),
    "S&S TECH CORPORATION": ("S&S TECH", True),
    "DNF Co., Ltd.": ("DNF Co", True),
    "SPG CO., LTD": ("SPG Co", True),
    "CONTEC Co., Ltd.": ("CONTEC Co", True),
    "Solus Advanced Materials Co. Ltd.": ("Solus Advanced Materials", True),
    "SANIL ELECTRIC CO., LTD": ("SANIL ELECTRIC", True),
    "Asia Pacific Satellite Inc.": ("Asia Pacific Satellite Inc", True),
}

# An alias that names the company everywhere except before one known
# continuation that turns it into something else (Korea DART batch 2,
# 2026-12-16). Keyed by the alias itself; editorial_matching.py adds a
# negative lookahead, allowing whitespace before the continuation.
#   "피에스케이" (PSK Inc.) followed by "홀딩스" is PSK Holdings, written
#       with a space, which the word boundary alone would let through.
#   "Koh Young" followed by a hyphen is a person ("Koh Young-ho").
_ALIAS_NOT_FOLLOWED_BY: dict[str, tuple[str, ...]] = {
    "피에스케이": ("홀딩스",),
    "Koh Young": ("-",),
    # "Samsung" (Samsung Electronics' brand alias) followed by the name of
    # another Samsung group company, or by "Group" itself, is not Samsung
    # Electronics (2026-12-18). Samsung Display is a majority-owned, not
    # wholly owned, subsidiary, so it is excluded under the subsidiary-
    # alias rule too. Wholly owned units and divisions ("Samsung Austin
    # Semiconductor", "Samsung Foundry", "Samsung Semiconductor") still
    # match. The continuation is matched case-insensitively.
    "Samsung": (
        "Group", "SDI", "SDS", "C&T", "Biologics", "Bioepis", "Heavy Industries", "Life Insurance",
        "Life", "Fire", "Securities", "Card", "Asset Management", "E&A", "Engineering",
        "Electro-Mechanics", "Electro Mechanics", "Display", "Medical Center", "Welstory", "Lions",
        "Foundation", "Hospital",
    ),
    # Micron Solutions, Inc. (NYSE American: MICR) is an unrelated US
    # medical-device maker (2026-12-18).
    "Micron": ("Solutions",),
}

# An alias that names the company everywhere except after one known word
# that turns it into another company's name (2026-12-18). Keyed by the
# alias; editorial_matching.py adds a negative lookbehind for the word and
# one whitespace character, case-insensitively.
#   "Micron" after "Hana" is Hana Micron Inc., a separate tracked company.
_ALIAS_NOT_PRECEDED_BY: dict[str, tuple[str, ...]] = {
    "Micron": ("Hana",),
}


# Group names (2027-01-01). A bare group name in a headline or lede is
# the group, not one listed company: "Hanwha Wins First U.S. Navy
# Shipbuilding Contract" is Hanwha Ocean's and Hanwha Philly Shipyard's,
# "Hanwha unveils space-powered defense vision at K-DEX" is several
# affiliates'. So no company's alias — mechanical, brand or Korean — is
# ever exactly one of these words: Hanwha Aerospace, Hanwha Systems,
# Hanwha Ocean and Hanwha Solutions are tagged only on their full names
# ("Hanwha Aerospace", "HANWHA SYSTEMS", or a reviewed unambiguous
# alias). This is what would otherwise let a future registry entry such
# as "Hanwha Corporation" (000880) strip to a bare "Hanwha" and claim
# every group story. Compared case-insensitively. "Samsung" stays the
# one reviewed exception, a brand alias with its own group guard above
# (_ALIAS_NOT_FOLLOWED_BY).
GROUP_NAMES: frozenset[str] = frozenset({"hanwha", "한화"})


def is_group_name(alias: str) -> bool:
    """True when `alias` is only a group name (GROUP_NAMES)."""
    return " ".join((alias or "").split()).casefold() in GROUP_NAMES


def alias_not_preceded_by(alias: str) -> tuple[str, ...]:
    """The words after which `alias` does not name its company; () for
    every alias without one."""
    return _ALIAS_NOT_PRECEDED_BY.get(alias, ())


def alias_not_followed_by(alias: str) -> tuple[str, ...]:
    """The continuations after which `alias` does not name its company;
    () for every alias without one."""
    return _ALIAS_NOT_FOLLOWED_BY.get(alias, ())

# Ordered here for human readability only — _strip_legal_suffix() below
# always picks the LONGEST matching suffix (by trying every entry and
# keeping the longest match), so accidental short-before-long ordering
# in this tuple can never cause an incorrect, too-short strip.
_LEGAL_SUFFIXES: tuple[str, ...] = (
    " Co., Ltd.", " Co., Ltd", " Co Ltd.", " Co Ltd",
    ", Inc.", " Inc.", ", Inc", " Inc",
    ", Corp.", " Corp.", ", Corp", " Corp",
    " Corporation", " Incorporated",
    ", Ltd.", " Ltd.", ", Ltd", " Ltd",
    " Limited",
    " plc", " PLC",
    " N.V.", " NV",
    " Company",
    " Holdings",
    " Group",
    " PBC",
    " Co.", " Co",
)


@dataclass(frozen=True)
class CompanyAliasEntry:
    company_name: str  # the real company/issuer name — never invented, never re-derived
    aliases: tuple[str, ...]  # 1 or 2 mechanical entries: exact name, plus the suffix-stripped form if one exists
    # Curated brand-alias overlay (see _BRAND_ALIAS_OVERLAY) — empty for
    # every company not explicitly reviewed and added. Kept as its own
    # field, never merged into `aliases`, so the two sources stay
    # independently auditable and every existing `aliases`-only
    # assertion (1-2 entries, first is the exact name) stays true
    # unchanged for every company.
    brand_aliases: tuple[str, ...] = ()
    # The company's DART Korean name, for the short-alias-guarded
    # companies whose Korean name is safe to match (see
    # _FULLER_FORM_ONLY). Empty for every other company. Read from
    # TrackedCompany.native_name, never typed here.
    native_aliases: tuple[str, ...] = ()


def daily_news_company_names() -> tuple[str, ...]:
    """The full, data-driven Daily News company universe — see this
    module's own docstring for the exact rule. Sorted for a stable,
    deterministic iteration order; never a hand-maintained list."""
    tracked_names = {c.name for c in get_tracked_companies()}  # already active_only=True by default
    daily_news_stub_names = {
        issuer.legal_name for issuer in DISCOVERY_STUBS
        if issuer.discovered_via == _DAILY_NEWS_STUB_PROVENANCE and issuer.legal_name not in tracked_names
    }
    return tuple(sorted(tracked_names | daily_news_stub_names))


def _strip_legal_suffix(name: str) -> str | None:
    """Returns the name with its single longest matching legal suffix
    removed, or None if no suffix matches at all — never returns an
    empty or whitespace-only string, and never strips more than once."""
    lowered = name.lower()
    matches = [suffix for suffix in _LEGAL_SUFFIXES if lowered.endswith(suffix.lower())]
    if not matches:
        return None
    longest = max(matches, key=len)
    stripped = name[: len(name) - len(longest)].rstrip()
    return stripped if stripped else None


def _aliases_for(name: str) -> tuple[str, ...]:
    if name in _FULLER_FORM_ONLY:
        fuller = _FULLER_FORM_ONLY[name][0]
        # Matching is case-insensitive, so a fuller form that differs
        # from the name only in case ("SKC Ltd" / "SKC LTD") adds nothing.
        return (name,) if fuller.lower() == name.lower() else (name, fuller)
    stripped = _strip_legal_suffix(name)
    if stripped is None or stripped == name or is_group_name(stripped):
        return (name,)
    return (name, stripped)


def build_company_alias_entries() -> tuple[CompanyAliasEntry, ...]:
    """Built fresh from daily_news_company_names() every call — never a
    hand-maintained, separately-drifting copy of the company list.
    Deliberately no caching: this is cheap, pure, and called at most
    once per editorial-matching pass."""
    native_by_name = {c.name: c.native_name for c in get_tracked_companies()}
    return tuple(
        CompanyAliasEntry(
            company_name=name, aliases=_aliases_for(name),
            brand_aliases=tuple(a for a in _BRAND_ALIAS_OVERLAY.get(name, ()) if not is_group_name(a)),
            native_aliases=tuple(a for a in _native_aliases_for(name, native_by_name) if not is_group_name(a)),
        )
        for name in daily_news_company_names()
    )


def _native_aliases_for(name: str, native_by_name: dict[str, str]) -> tuple[str, ...]:
    guard = _FULLER_FORM_ONLY.get(name)
    if guard is None or not guard[1]:
        return ()
    native = native_by_name.get(name, "")
    return (native,) if native else ()

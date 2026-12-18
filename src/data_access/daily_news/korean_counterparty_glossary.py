"""Curated English for Korean counterparties that recur in DART field
tables (2026-12-18). Pure: no I/O.

WHY. A structured DART headline quotes its counterparty exactly as
filed, so a contract with the Public Procurement Service read
"₩129.2bn supply contract with 조달청(수요기관: 한국항공우주연구원)
(as filed)": Korean text in an English headline. Machine translation is
not allowed for a name (design/EVIDENCE_RULES.md R2: a headline is the
filing's words or a reviewed template), so the fix is a reviewed list.

WHAT. Two kinds of entry, each reviewed by hand:
  * NAME: a public body or company, with the English name its own
    official English website uses, and that site in `source`. Rendered
    "Public Procurement Service (as filed: 조달청)": the reader sees
    the official English and the filing's own words.
  * DESCRIPTION: a filing that names no counterparty and describes it
    instead ("국내 소재 반도체 기업", a semiconductor company located in
    Korea). Not a proper noun, so there is no official name: the
    English is a reviewed rendering of the description, written as a
    description ("a ..."), and the Korean follows it the same way.

A Korean name that is not here is shown as filed, marked "(as filed)",
exactly as before. Nothing is romanised or machine-translated, and a
name is added here only with its official source.

Keys are the filed text with Korean legal forms (주식회사, (주), ㈜) and
whitespace removed, the same key dart_structured_fields uses to look a
counterparty up in the registry. The procurement form
"조달청(수요기관: X)" (the PPS buying for agency X) is read as two
entries joined by "for"."""
from __future__ import annotations

import re
from dataclasses import dataclass

NAME = "name"
DESCRIPTION = "description"


@dataclass(frozen=True)
class GlossaryEntry:
    english: str
    kind: str
    #: NAME: the official English website the name was checked against.
    #: DESCRIPTION: None (a description has no official name).
    source: str | None = None


#: Every entry was seen as a counterparty in a stored DART filing
#: (candidates.excerpt_original, 2026-12-18). Each NAME was checked on
#: 2026-12-18 against the body's own English site, at `source`: KARI and
#: ETRI by reading the page; PPS, DAPA, ADD and KOSPO, whose sites refuse
#: connections from outside Korea, through the search index of the
#: body's own domain (the page title or heading at that URL).
GLOSSARY: dict[str, GlossaryEntry] = {
    # --- public bodies -------------------------------------------------
    "조달청": GlossaryEntry(
        "Public Procurement Service", NAME, "https://www.pps.go.kr/eng/content.do?key=00777"),
    "한국항공우주연구원": GlossaryEntry(
        "Korea Aerospace Research Institute", NAME, "https://www.kari.re.kr/eng/"),
    "국방과학연구소": GlossaryEntry("Agency for Defense Development", NAME, "https://www.add.re.kr/eps"),
    "방위사업청": GlossaryEntry(
        "Defense Acquisition Program Administration", NAME, "https://www.dapa.go.kr/dapa_en/main.do"),
    # "대한민국 방위사업청": the same body, with "Republic of Korea" before it.
    "대한민국방위사업청": GlossaryEntry(
        "Defense Acquisition Program Administration", NAME, "https://www.dapa.go.kr/dapa_en/main.do"),
    "한국전자통신연구원": GlossaryEntry(
        "Electronics and Telecommunications Research Institute", NAME,
        "https://www.etri.re.kr/eng/main/main.etri"),
    "한국남부발전": GlossaryEntry(
        "Korea Southern Power Co., Ltd.", NAME, "https://www.kospo.co.kr/kospoeng/575/subview.do"),
    # --- descriptions (the filing names no counterparty) ---------------
    "국내소재반도체기업": GlossaryEntry("a semiconductor company located in Korea", DESCRIPTION),
    "국내반도체제조사": GlossaryEntry("a Korean semiconductor manufacturer", DESCRIPTION),
    "해외반도체관련기업": GlossaryEntry("an overseas semiconductor company", DESCRIPTION),
    "해외NandFlashMemory제조사": GlossaryEntry("an overseas NAND flash memory maker", DESCRIPTION),
    "정부출연연구기관": GlossaryEntry("a government-funded research institute", DESCRIPTION),
}

_LEGAL_FORMS: tuple[str, ...] = ("주식회사", "(주)", "㈜")
#: 조달청(수요기관: 한국항공우주연구원): the PPS contracting for an agency.
_PROCUREMENT_RE = re.compile(r"^(?P<buyer>[^()]+?)\s*\(\s*수요기관\s*[:：]\s*(?P<agency>[^()]+?)\s*\)$")


def glossary_key(filed: str) -> str:
    key = filed
    for form in _LEGAL_FORMS:
        key = key.replace(form, "")
    return re.sub(r"\s+", "", key)


def lookup(filed: str | None) -> GlossaryEntry | None:
    return GLOSSARY.get(glossary_key(filed or "")) if filed else None


def _one(filed: str) -> str | None:
    entry = lookup(filed)
    return f"{entry.english} (as filed: {filed.strip()})" if entry else None


def english_rendering(filed: str | None) -> str | None:
    """"Public Procurement Service (as filed: 조달청)" for a filed name
    in the glossary, else None. The procurement form renders both
    parties: "Public Procurement Service (as filed: 조달청) for Korea
    Aerospace Research Institute (as filed: 한국항공우주연구원)"; when
    only the buyer is in the glossary the agency keeps its Korean,
    marked "(as filed)"."""
    raw = (filed or "").strip()
    if not raw:
        return None
    direct = _one(raw)
    if direct:
        return direct
    procurement = _PROCUREMENT_RE.match(raw)
    if procurement is None:
        return None
    buyer = _one(procurement.group("buyer"))
    if buyer is None:
        return None
    agency_raw = procurement.group("agency").strip()
    agency = _one(agency_raw) or f"{agency_raw} (as filed)"
    return f"{buyer} for {agency}"

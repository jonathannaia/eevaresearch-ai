"""design/EVIDENCE_RULES.md, G-C2: the research thesis's evidence is
the curator's reading of Japanese filings, never a quotation of them.

* No English rendering of a non-English filing sits in quotation marks.
* Every figure Eeva computed (a percentage, a ratio, a comparison) is
  marked "unverified" in the same sentence. Where the inputs are written
  in the same text, the arithmetic is checked here against them; the
  inputs themselves were read by hand from the filings, which this
  suite cannot fetch, so the mark stays.
* scripts/repair_theme_evidence_wording.py turns the published text
  into exactly what scripts/create_theme.py now authors.
"""
from __future__ import annotations

import re

import pytest

from scripts import create_theme
from scripts import repair_theme_evidence_wording as wording

_NON_ENGLISH_SOURCES = {"EDINET", "OpenDART / DART", "OpenDART"}
_QUOTE_MARKS = ('"', "“", "”", "「", "」")


def _evidence():
    return create_theme._build_evidence_specs()


def _company_notes():
    return create_theme._build_company_map_specs()


def _all_prose() -> list[tuple[str, str]]:
    """(where, text) for every authored sentence a reader sees."""
    texts = [
        (name, getattr(create_theme, name)) for name in dir(create_theme)
        if name.startswith("_THEME_") and isinstance(getattr(create_theme, name), str)
    ]
    for spec in _evidence():
        texts.append((f"fact {spec['source_url']}", spec["fact"]))
        texts.append((f"relevance {spec['source_url']}", spec["relevance"]))
    for spec in _company_notes():
        texts.append((f"note {spec['company_name']}", spec["note"]))
    return texts


def test_no_english_rendering_of_a_non_english_filing_is_in_quotation_marks():
    offenders = [
        spec["source_url"] for spec in _evidence()
        if spec["source_name"] in _NON_ENGLISH_SOURCES and any(mark in spec["fact"] for mark in _QUOTE_MARKS)
    ]
    assert offenders == []


def test_every_rendering_says_it_is_eevas_not_the_filings():
    renderings = [spec for spec in _evidence() if wording.RENDERING in spec["fact"]]
    assert len(renderings) == 6


_PERCENT = re.compile(r"[~+]?\d+(?:\.\d+)?%")
_COMPARISON = re.compile(r"\bratio\b|\brelative to\b")
_SENTENCE_END = re.compile(r"(?<=[.;])\s")


def _sentences(text: str) -> list[str]:
    return _SENTENCE_END.split(text)


def test_every_computed_figure_is_marked_unverified_in_its_sentence():
    unmarked = [
        (where, sentence) for where, text in _all_prose() for sentence in _sentences(text)
        if (_PERCENT.search(sentence) or _COMPARISON.search(sentence)) and "unverified" not in sentence
    ]
    assert unmarked == []


def _bn(text: str, label: str) -> float:
    match = re.search(rf"{label}\D*?¥([\d.,]+)bn", text)
    assert match, label
    return float(match.group(1).replace(",", ""))


def _fact(anchor: str) -> str:
    (fact,) = [spec["fact"] for spec in _evidence() if spec["source_url"].endswith(anchor)]
    return fact


def test_the_arithmetic_matches_the_figures_written_beside_it():
    """Checks the sums against the figures as written, not against the
    filing: these stay marked unverified."""
    tel_buyback = _fact("#S100Z1HI-p2")
    assert "~100% of yen cap" in tel_buyback
    assert 149_999_015_000 / 150_000_000_000 == pytest.approx(1.0, abs=0.005)

    tel_return = _fact("#S100YEOO-p25")
    assert round(_bn(tel_return, "shareholder return") / _bn(tel_return, "free cash flow") * 100) == 97

    kioxia_plan = _fact("#S100YJ18-p44")
    kioxia_actual = _fact("#S100YJ18-p43")
    assert "~59%" in kioxia_plan
    assert round((_bn(kioxia_plan, "capex plan ~") / _bn(kioxia_actual, "capex") - 1) * 100) == 59


def test_murata_has_the_smallest_buyback_to_capex_ratio_on_the_written_figures():
    caps = {"S100Z1HI": 150.0, "S100Z0ID": 250.0, "S100Z1UD": 800.0, "S100Z0S9": 150.0}
    capex = {
        "S100Z1HI": _bn(_fact("#S100YEOO-p27"), "capex"),
        "S100Z0ID": _bn(_fact("#S100YE9I-p25"), "capex"),
        "S100Z1UD": _bn(_fact("#S100YJ18-p43"), "capex"),
        "S100Z0S9": _bn(_fact("#S100YHPY-p56"), "capex"),
    }
    for doc, cap in caps.items():
        assert f"¥{cap:.1f}bn" in _fact(f"#{doc}-p2")
    ratios = {doc: caps[doc] / capex[doc] for doc in caps}
    assert min(ratios, key=ratios.get) == "S100Z0S9"


def test_the_shin_etsu_comparison_stays_marked_unverified():
    """Shin-Etsu's note says its buyback is the largest relative to its
    segment's forward capex plan (¥250bn / ¥176bn = 1.42). On the
    thesis's own figures Kioxia's single-business plan is higher
    (¥800bn / ¥450bn = 1.78), so the claim holds only if Kioxia's whole
    plan is not counted as a segment plan. It is not verified here, and
    must keep saying so until a curator resolves it."""
    (note,) = [spec["note"] for spec in _company_notes() if spec["company_name"] == "Shin-Etsu Chemical"]
    assert note.endswith(f"({wording.UNVERIFIED_COMPARISON}).")


# --- the repair turns the published text into the authored text ----------

def _authored_fields() -> dict[tuple[str, str], list[dict]]:
    return {
        ("research_themes", "what_to_watch_next"): [
            {"id": "theme", "what_to_watch_next": create_theme._THEME_WHAT_TO_WATCH_NEXT},
        ],
        ("theme_evidence_items", "fact"): [
            {"id": spec["source_url"], "fact": spec["fact"]} for spec in _evidence()
        ],
        ("theme_evidence_items", "relevance"): [
            {"id": spec["source_url"], "relevance": spec["relevance"]} for spec in _evidence()
        ],
        ("theme_company_map_entries", "note"): [
            {"id": spec["company_name"], "note": spec["note"]} for spec in _company_notes()
        ],
    }


def _published_fields() -> dict[tuple[str, str], list[dict]]:
    """The authored text with every rewrite undone: the text the
    published rows hold (checked against production, read-only, on
    2026-12-16)."""
    published = {}
    for (table, column), rows in _authored_fields().items():
        undone = []
        for row in rows:
            text = row[column]
            for rw_table, rw_column, old, new in wording.REWRITES:
                if (rw_table, rw_column) == (table, column):
                    text = text.replace(new, old)
            undone.append({**row, column: text})
        published[(table, column)] = undone
    return published


def test_every_rewrite_lands_once_in_the_authored_text():
    for table, column, old, new in wording.REWRITES:
        rows = _authored_fields()[(table, column)]
        assert sum(row[column].count(new) for row in rows) == 1, new
        assert not any(old in row[column] for row in rows), old


def test_the_repair_of_the_published_text_gives_the_authored_text():
    changes = wording.plan(_published_fields())
    assert wording.unmatched_rewrites(changes) == []
    authored = {
        (table, column, row["id"]): row[column]
        for (table, column), rows in _authored_fields().items() for row in rows
    }
    for change in changes:
        assert change.new_text == authored[(change.table, change.column, change.row_id)]
    assert len(changes) == 16  # 12 facts, 1 relevance, 2 notes, 1 watch list


def test_the_published_quotes_are_what_the_repair_removes():
    published_facts = [row["fact"] for row in _published_fields()[("theme_evidence_items", "fact")]]
    assert sum('"' in fact for fact in published_facts) == 6


def test_the_repair_is_idempotent():
    assert wording.plan(_authored_fields()) == []


def test_an_ambiguous_rewrite_is_refused():
    old = wording.REWRITES[6][2]
    with pytest.raises(ValueError):
        wording.rewrite("theme_evidence_items", "fact", f"{old} {old}")

"""design/EVIDENCE_RULES.md R2(b), G-M2: a structured-field headline
is fixed, reviewed English labels plus numbers copied from THIS filing's
field table. is_structured_headline_filed() checks the numbers, at the
point of return, the way is_grounded_in() checks rule (a), and the
bridge falls back to the document-type headline when it fails.
"""
from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

import pytest

import tests.dart_real_excerpts as real
import tests.test_dart_structured_fields as field_tests
from src.data_access.daily_news import dart_event_fields
from src.data_access.daily_news import dart_structured_fields as D
from src.data_access.daily_news import filing_signal_bridge as bridge
from src.data_access.daily_news.filing_event_headline import (
    PROVENANCE_STRUCTURED,
    filed_figure_renderings,
    is_structured_headline_filed,
)
from src.models.daily_news_models import NewsMaterialityTier

COMPANY = "Hanwha Aerospace Co., Ltd."

_REPORT_NAMES = (
    "",
    "단일판매ㆍ공급계약체결",
    "타법인주식및출자증권취득결정",
    "장래사업ㆍ경영계획(공정공시)",
    "연결재무제표기준영업실적등에대한전망(공정공시)",
    "[기재정정]단일판매ㆍ공급계약체결",
)


def _real_excerpts() -> list[tuple[str, str]]:
    found = []
    for module in (real, field_tests):
        for name in dir(module):
            value = getattr(module, name)
            if name.isupper() and isinstance(value, str) and len(value) > 120:
                found.append((f"{module.__name__}.{name}", value))
    return found


def _template_headline(facts) -> str | None:
    """What the template prints, before the check."""
    if facts.template in D.EVENT_FIELD_TEMPLATES:
        return dart_event_fields.event_headline(COMPANY, facts)
    return D.structured_headline(COMPANY, facts, None)


def _every_real_headline() -> list[tuple[str, str, object]]:
    headlines = []
    for name, excerpt in _real_excerpts():
        for report_nm in _REPORT_NAMES:
            facts = dart_event_fields.parse_event_fields(report_nm, excerpt) if report_nm else None
            if facts is None and not report_nm.startswith("[기재정정]"):
                facts = D.parse_structured_fields(excerpt)
            if facts is None:
                continue
            headline = _template_headline(facts)
            if headline is not None:
                headlines.append((f"{name} as {report_nm or 'field table'}", headline, facts))
    return headlines


def test_every_headline_the_templates_print_from_real_filings_passes():
    headlines = _every_real_headline()
    rejected = [(where, h) for where, h, facts in headlines if not is_structured_headline_filed(h, COMPANY, facts)]
    assert rejected == []
    templates = {facts.template for _, _, facts in headlines}
    assert len(headlines) >= 15 and len(templates) >= 6, (len(headlines), templates)


def _croatia():
    return D.parse_structured_fields(field_tests.CROATIA)


def test_a_real_contract_headline_passes():
    facts = _croatia()
    headline = D.structured_headline(COMPANY, facts)
    assert "₩641.1bn" in headline and "2.40%" in headline
    assert is_structured_headline_filed(headline, COMPANY, facts)


@pytest.mark.parametrize("forged", [
    "₩641.2bn",            # a rounding the filing does not support
    "₩642,000,000,000",     # an exact figure that is not the filed one
    "3.10%",                # a percentage the filing does not hold
    "+2.40%",               # a sign the template never puts on a share
])
def test_a_number_the_filing_does_not_hold_fails(forged):
    facts = _croatia()
    headline = D.structured_headline(COMPANY, facts)
    target = "₩641.1bn" if forged.startswith("₩") else "2.40%"
    assert not is_structured_headline_filed(headline.replace(target, forged), COMPANY, facts)


def test_a_number_added_anywhere_fails():
    facts = _croatia()
    headline = D.structured_headline(COMPANY, facts)
    assert not is_structured_headline_filed(f"{headline} over 3 years", COMPANY, facts)
    assert not is_structured_headline_filed(f"{headline}, 2026", COMPANY, facts)


def test_digits_inside_a_name_are_part_of_the_name():
    facts = replace(_croatia(), counterparty="3M Korea M17 Ltd.")
    headline = D.structured_headline("Company 2", facts)
    assert "3M Korea M17 Ltd." in headline
    assert is_structured_headline_filed(headline, "Company 2", facts)


def test_no_facts_means_no_structured_headline():
    assert not is_structured_headline_filed("Samsung — ₩1.0bn dividend", "Samsung", None)


def test_the_renderings_come_only_from_this_filing():
    facts = D.StructuredFilingFacts(
        template=D.CASH_DIVIDEND, amount_won=30_003_024_457_217, per_share_won=4601,
        ratio_percent=Decimal("1.7"),
    )
    allowed = filed_figure_renderings(facts)
    assert {"₩30.0tn", "₩30,003,024,457,217", "₩4,601", "1.7%"} <= allowed
    assert "₩374" not in allowed


# --- the dividend comparison: the previous filing's figure -----------------

def _samsung_dividend():
    facts = field_tests._dividend(4601, "2026-09-30", total=30_003_024_457_217, yield_="1.7")
    change = D.dividend_change(facts, D.prior_dividend(field_tests._history(), "00126380", "2026-09-30"))
    return facts, change


def test_up_from_a_previous_filing_is_not_this_filings_figure():
    facts, change = _samsung_dividend()
    with_change = D.structured_headline("Samsung Electronics", facts, change)
    assert "up from ₩374" in with_change
    assert not is_structured_headline_filed(with_change, "Samsung Electronics", facts)


def test_the_bridge_keeps_this_filings_figures_and_drops_the_comparison():
    facts, change = _samsung_dividend()
    result = bridge._structured_dart_headline("Samsung Electronics", facts, change)
    assert result.provenance == PROVENANCE_STRUCTURED
    assert result.headline == (
        "Samsung Electronics — ₩30.0tn dividend, ₩4,601 per common share (1.7% dividend yield)"
    )
    # The comparison still sets the tier; only the headline loses it.
    from src.data_access.daily_news.filing_signal_tiers import tier_for_structured_facts

    assert tier_for_structured_facts(facts, change) is NewsMaterialityTier.HIGH_SIGNAL


def test_a_forged_template_figure_falls_back_to_the_document_type(monkeypatch):
    facts = _croatia()
    monkeypatch.setattr(
        D, "structured_headline",
        lambda company, facts, change=None: f"{company} — ₩999.9bn supply contract",
    )
    assert bridge._structured_dart_headline(COMPANY, facts) is None

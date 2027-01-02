"""Taiwan T3: planned registry identities (design/research/taiwan-coverage.md,
sections 8 and 9; design/DECISIONS.md, 2027-01-02 "Taiwan on Coverage as
a planned market").

Every entry is checked against the exchanges' own company-basics rows,
saved during the research (tests/fixtures/taiwan/company_basics_20270102.json).
No test touches the network.
"""
from __future__ import annotations

import ast
import dataclasses
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from src.config import ontology
from src.config.issuer_registry import DISCOVERY_STUBS, SEED_ISSUERS, get_all_issuers
from src.config.taiwan_issuers import (
    PLANNED,
    PLANNED_TAIWAN_ISSUERS,
    TaiwanIssuer,
    TaiwanMarket,
    get_planned_taiwan_issuers,
)
from src.config.tracked_companies import get_tracked_companies
from src.data_access.state_db.coverage_status_repository import InstrumentLaneCoverage
from src.logic.customer_coverage import (
    BEING_ADDED,
    TAIWAN_MARKET,
    build_customer_coverage,
    customer_issuers,
    shows_last_scan_line,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((ROOT / "tests/fixtures/taiwan/company_basics_20270102.json").read_text(encoding="utf-8"))

TWSE_ROWS = {r["公司代號"]: r for r in FIXTURE["twse_company_basics"]}
TPEX_ROWS = {r["SecuritiesCompanyCode"]: r for r in FIXTURE["tpex_company_basics"]}
TWSE_CODES = set(FIXTURE["twse_codes_in_payload"])
TPEX_CODES = set(FIXTURE["tpex_codes_in_payload"])
BY_CODE = {t.stock_code: t for t in PLANNED_TAIWAN_ISSUERS}

_NO_REGISTERED_COUNTRY = "－"  # what the basics print for a Taiwan-incorporated company


def _basics(issuer: TaiwanIssuer) -> dict:
    """The company's row as filed, under one set of names for both markets."""
    if issuer.market is TaiwanMarket.TWSE:
        row = TWSE_ROWS[issuer.stock_code]
        return {"code": row["公司代號"], "name": row["公司名稱"], "english": row["英文簡稱"],
                "listed": row["上市日期"], "registered": row["外國企業註冊地國"]}
    row = TPEX_ROWS[issuer.stock_code]
    return {"code": row["SecuritiesCompanyCode"], "name": row["CompanyName"], "english": row["Symbol"],
            "listed": row["DateOfListing"], "registered": row["Registration"]}


# -- the list ----------------------------------------------------------------


def test_forty_companies_each_once():
    assert len(PLANNED_TAIWAN_ISSUERS) == 40
    assert len(BY_CODE) == 40
    assert len({t.issuer_id for t in PLANNED_TAIWAN_ISSUERS}) == 40
    assert len({t.display_name for t in PLANNED_TAIWAN_ISSUERS}) == 40
    assert get_planned_taiwan_issuers() is PLANNED_TAIWAN_ISSUERS
    markets = [t.market for t in PLANNED_TAIWAN_ISSUERS]
    assert markets.count(TaiwanMarket.TWSE) == 30 and markets.count(TaiwanMarket.TPEX) == 10


def test_every_company_is_planned_and_none_is_live():
    assert {t.coverage_state for t in PLANNED_TAIWAN_ISSUERS} == {PLANNED}


def test_the_key_is_the_code_not_the_market():
    for t in PLANNED_TAIWAN_ISSUERS:
        assert re.fullmatch(r"\d{4}", t.stock_code)
        assert t.issuer_id == f"tw:{t.stock_code}"
        assert t.market_history, t.stock_code
        assert t.market == t.market_history[-1].market


def test_layers_are_in_the_ontology():
    for t in PLANNED_TAIWAN_ISSUERS:
        assert t.supply_chain_layers
        assert set(t.supply_chain_layers) <= set(ontology.SUPPLY_CHAIN_LAYERS), t.stock_code


def test_no_rationale_field_exists_to_leak():
    # The "why" lines are our unverified opinion: reviewed in the PR, kept
    # out of code and out of anything a customer sees.
    names = {f.name for f in dataclasses.fields(TaiwanIssuer)}
    assert not names & {"why", "rationale", "reason", "notes", "note"}


def test_tsmc_is_one_company_with_a_second_identity():
    tsmc = BY_CODE["2330"]
    assert tsmc.same_company_as == "edgar:TSM"
    assert tsmc.same_company_as in {i.issuer_id for i in SEED_ISSUERS}
    assert [t.same_company_as for t in PLANNED_TAIWAN_ISSUERS if t.same_company_as] == ["edgar:TSM"]


# -- every identity against the exchanges' own rows ------------------------


def test_the_fixture_has_a_row_for_every_company():
    missing = [t.stock_code for t in PLANNED_TAIWAN_ISSUERS
               if t.stock_code not in (TWSE_ROWS if t.market is TaiwanMarket.TWSE else TPEX_ROWS)]
    assert missing == []
    assert set(TWSE_ROWS) | set(TPEX_ROWS) == set(BY_CODE)


@pytest.mark.parametrize("issuer", PLANNED_TAIWAN_ISSUERS, ids=lambda t: t.stock_code)
def test_code_market_and_names_match_the_exchange(issuer):
    # On the market we say, and not on the other one.
    own, other = (TWSE_CODES, TPEX_CODES) if issuer.market is TaiwanMarket.TWSE else (TPEX_CODES, TWSE_CODES)
    assert issuer.stock_code in own
    assert issuer.stock_code not in other

    row = _basics(issuer)
    assert row["code"] == issuer.stock_code
    assert row["name"] == issuer.official_chinese_name
    # The exchanges pad short names with full-width spaces ("WIN　　").
    assert row["english"].strip() == issuer.official_english_short_name
    assert datetime.strptime(row["listed"], "%Y%m%d").date() == issuer.market_history[-1].listed_on
    registered = row["registered"].strip()
    expected = None if registered == _NO_REGISTERED_COUNTRY else registered
    assert issuer.registered_country_as_filed == expected


def test_a_wrong_market_or_name_would_fail():
    """The check above really compares: a copy of WIN with the stub's old
    market, or with another short name, does not pass."""
    win = BY_CODE["3105"]
    assert win.market is TaiwanMarket.TPEX
    assert win.stock_code not in TWSE_CODES
    renamed = dataclasses.replace(win, official_english_short_name="WIN Semiconductors")
    assert _basics(renamed)["english"].strip() != renamed.official_english_short_name


def test_no_code_is_listed_on_both_markets():
    assert not TWSE_CODES & TPEX_CODES


# -- the discovery stubs -----------------------------------------------------


@pytest.mark.parametrize("code", ["3105", "3363"])
def test_win_and_foci_stubs_now_say_tpex(code):
    stub = next(s for s in DISCOVERY_STUBS if s.issuer_id == f"stub:{code}.TW")  # id unchanged
    assert stub.primary_ticker == f"{code}.TWO"
    assert stub.primary_exchange.startswith("Taipei Exchange (TPEx)")
    assert "Taiwan Stock Exchange" not in stub.primary_exchange
    assert "unverified" not in stub.country_or_jurisdiction
    assert BY_CODE[code].market is TaiwanMarket.TPEX


def test_every_taiwan_stub_agrees_with_the_planned_identity():
    stubs = [s for s in DISCOVERY_STUBS if s.country_or_jurisdiction.startswith("Taiwan")]
    assert sorted(s.issuer_id for s in stubs) == sorted(
        f"stub:{c}.TW" for c in ("3037", "3105", "3363", "6451", "6830")
    )
    for stub in stubs:
        code = stub.issuer_id.removeprefix("stub:").split(".")[0]
        planned = BY_CODE[code]
        expected = "Taipei Exchange (TPEx)" if planned.market is TaiwanMarket.TPEX else "Taiwan Stock Exchange (TWSE)"
        assert stub.primary_exchange.startswith(expected), code
        assert stub.primary_ticker == (f"{code}.TWO" if planned.market is TaiwanMarket.TPEX else f"{code}.TW")
        assert f"tw:{code}" in stub.normalization_status
        # Still a discovery stub: never scanned, never coverage.
        assert stub.coverage_state.value == "Discovered"


# -- Coverage: a planned market ---------------------------------------------

_NOW = datetime.now(timezone.utc)
_RECENT = (_NOW - timedelta(minutes=20)).isoformat()


def _rows():
    lanes = {"edgar": "edgar", "dart": "dart", "edinet": "edinet"}
    return tuple(
        InstrumentLaneCoverage(
            issuer_id=i.issuer_id, lane=lanes[i.issuer_id.split(":")[0]], expected=True, coverage_state="Covered",
            last_attempt_at=_RECENT, last_success_at=_RECENT, last_no_data_at=None, last_item_at=None,
            last_material_item_at=None, consecutive_empty_runs=0, consecutive_failures=0, failure_class=None,
            blocking_reason="", updated_at=_RECENT,
        )
        for i in SEED_ISSUERS
    )


def test_taiwan_is_a_market_with_every_company_being_added_and_no_scan_line():
    coverage = build_customer_coverage(SEED_ISSUERS, _rows(), taiwan=PLANNED_TAIWAN_ISSUERS)
    assert [m.market for m in coverage.markets] == ["US", "Korea", "Japan", TAIWAN_MARKET]
    taiwan = coverage.markets[-1]
    assert taiwan.available is True
    assert len(taiwan.companies) == 40
    assert {c.status for c in taiwan.companies} == {BEING_ADDED}
    assert taiwan.live_count == 0 and taiwan.being_added_count == 40
    assert {c.source for c in taiwan.companies} == {"TWSE", "TPEx"}
    assert {(c.ticker, c.name) for c in taiwan.companies} == {
        (t.stock_code, t.display_name) for t in PLANNED_TAIWAN_ISSUERS
    }
    # No Taiwan source line: nothing has been scanned.
    assert [s.source for s in coverage.sources] == ["SEC EDGAR", "OpenDART", "EDINET"]
    assert all(shows_last_scan_line(s) for s in coverage.sources)


def test_tsmc_stays_live_on_edgar_and_is_being_added_on_twse():
    coverage = build_customer_coverage(SEED_ISSUERS, _rows(), taiwan=PLANNED_TAIWAN_ISSUERS)
    us = next(m for m in coverage.markets if m.market == "US")
    taiwan = next(m for m in coverage.markets if m.market == TAIWAN_MARKET)
    assert next(c for c in us.companies if c.ticker == "TSM").status == "Live"
    assert next(c for c in taiwan.companies if c.ticker == "2330").status == BEING_ADDED


@pytest.mark.parametrize("rows", [None, ()])
def test_the_planned_market_never_rescues_a_failed_read(rows):
    assert build_customer_coverage(SEED_ISSUERS, rows, taiwan=PLANNED_TAIWAN_ISSUERS) is None


def test_an_entry_that_is_not_planned_is_left_out_never_live():
    odd = dataclasses.replace(PLANNED_TAIWAN_ISSUERS[0], coverage_state="Live")
    coverage = build_customer_coverage(SEED_ISSUERS, _rows(), taiwan=(odd,) + PLANNED_TAIWAN_ISSUERS[1:])
    taiwan = next(m for m in coverage.markets if m.market == TAIWAN_MARKET)
    assert odd.stock_code not in {c.ticker for c in taiwan.companies}
    assert len(taiwan.companies) == 39


def test_the_customer_sees_only_ticker_name_exchange_and_status():
    coverage = build_customer_coverage(SEED_ISSUERS, _rows(), taiwan=PLANNED_TAIWAN_ISSUERS)
    taiwan = next(m for m in coverage.markets if m.market == TAIWAN_MARKET)
    shown = " ".join(f"{c.ticker} {c.name} {c.source} {c.status}" for c in taiwan.companies)
    for t in PLANNED_TAIWAN_ISSUERS:
        assert t.official_chinese_name not in shown
    assert PLANNED not in shown
    # The customer record has these four fields and nothing else: no
    # sector, layer, official name, state or provenance can ride along.
    assert {f.name for f in dataclasses.fields(taiwan.companies[0])} == {"ticker", "name", "source", "status"}


# -- nothing else treats them as covered -------------------------------------

_ALLOWED_IMPORTERS = {"src/logic/customer_coverage.py", "src/ui/pages/coverage.py"}


def _imports(path: Path) -> set[str]:
    names = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def test_only_the_coverage_view_reads_the_planned_list():
    importers = {
        str(path.relative_to(ROOT))
        for path in [*(ROOT / "src").rglob("*.py"), *(ROOT / "scripts").rglob("*.py"), ROOT / "app.py"]
        if path.name != "taiwan_issuers.py"
        and any(name.startswith("src.config.taiwan_issuers") or name == "src.config.taiwan_issuers"
                for name in _imports(path))
    }
    assert importers == _ALLOWED_IMPORTERS


def test_no_taiwan_company_is_in_the_scanned_or_news_universe():
    planned_ids = {t.issuer_id for t in PLANNED_TAIWAN_ISSUERS}
    assert not planned_ids & {i.issuer_id for i in get_all_issuers()}
    # Only the Coverage view lists them; the customer issuer filter (Company
    # pages' source status, Companies list) does not know them.
    assert not planned_ids & {i.issuer_id for i in customer_issuers(get_all_issuers())}
    tracked = get_tracked_companies(active_only=False)
    assert not {c.exchange for c in tracked} & {"TWSE", "TPEx"}
    assert not {c.krx_code for c in tracked if c.exchange not in {"TSE", "KRX"}} & set(BY_CODE)


def test_no_taiwan_display_name_becomes_a_news_alias():
    from src.data_access.daily_news.company_aliases import daily_news_company_names

    names = set(daily_news_company_names())
    assert not names & {t.display_name for t in PLANNED_TAIWAN_ISSUERS}
    assert not names & {t.official_english_short_name for t in PLANNED_TAIWAN_ISSUERS}

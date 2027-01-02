"""scripts/backtest_dart_tiers.py — offline, against a fake DART client.

The fixtures are two of the 44 issuers (PSK, TES) with filings that
cover each path through the bridge: a supply contract with its figures,
one with both figures withheld, a periodic report, an amendment, two
dividends where the second is a material change, a routine insider
report and an excluded ownership report. The document texts are the
real field-table shapes from tests/test_dart_structured_fields.py."""
from __future__ import annotations

import builtins
import io
import pathlib
import zipfile

import pytest

from scripts import backtest_dart_tiers as bt
from src.config.tracked_companies import get_tracked_companies_for_source
from src.data_access.daily_news import filing_signal_bridge
from src.data_access.dart import document_extractor, document_service, scan_service
from src.data_access.dart.client import CorpCodeRecord, DisclosureRecord
from src.data_access.dart.errors import DartApiError, DartRateLimitError
from src.models.daily_news_models import NewsMaterialityTier
from tests.no_network import block_network

PSK, TES = "319660", "095610"
PSK_CORP, TES_CORP = "01377235", "00410082"

# Titles as list.json returns them (ㆍ, U+318D, as in dart_rules).
SUPPLY = "단일판매ㆍ공급계약체결"
AMENDED_SUPPLY = "[기재정정]단일판매ㆍ공급계약체결"
QUARTERLY = "분기보고서 (2026.09)"
DIVIDEND = "현금ㆍ현물배당결정"
INSIDER = "임원ㆍ주요주주특정증권등소유상황보고서"
OWNERSHIP = "최대주주등소유주식변동신고서"

SUPPLY_TEXT = (
    "피에스케이/단일판매·공급계약 체결/(2026.11.03)단일판매·공급계약 체결 "
    "1. 판매·공급계약 구분 상품공급 - 세부내용 반도체 제조장비 공급 "
    "2. 계약내역 계약금액(원) 48,213,000,000 최근매출액(원) 412,345,000,000 "
    "매출액대비(%) 11.69 대규모법인여부 미해당 "
    "3. 계약상대 SK하이닉스 - 회사와의 관계 - 4. 판매·공급지역 대한민국 "
    "5. 계약기간 시작일 2026-11-03 종료일 2027-03-31"
)
WITHHELD_TEXT = (
    "테스/단일판매·공급계약체결/(2026.10.15)단일판매·공급계약체결 "
    "1. 판매·공급계약 구분 상품공급 - 체결계약명 반도체 장비 공급계약 "
    "2. 계약내역 계약금액(원) - 최근매출액(원) 350,000,000,000 매출액대비(%) - 대규모법인여부 미해당 "
    "3. 계약상대 - - 회사와의 관계 -"
)
AMENDMENT_TEXT = (
    "피에스케이/단일판매·공급계약체결/(2026.11.20) 정정신고(보고) "
    "정정일자 2026-11-20 1. 정정관련 공시서류 단일판매·공급계약체결 "
    "2. 정정사항 정정항목 정정전 정정후 종료일 2027-03-31 2027-06-30"
)
QUARTERLY_TEXT = "분기보고서 (제29기 3분기) 사업연도 2026년 01월 01일 부터 2026년 09월 30일 까지"


def _dividend_text(per_share: str, record_date: str) -> str:
    return (
        f"테스/현금·현물배당 결정/현금·현물배당 결정 1. 배당구분 분기배당 "
        f"2. 배당종류 현금배당 - 현물자산의 상세내역 - "
        f"3. 1주당 배당금(원) 보통주식 {per_share} 종류주식 - - 차등배당 여부 미해당 "
        f"4. 시가배당률(%) 보통주식 0.5 종류주식 - 5. 배당금총액(원) 4,000,000,000 "
        f"6. 배당기준일 {record_date} 7. 배당금지급 예정일자 2026-11-28"
    )


def _zip(text: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("doc.xml", f"<html><body><p>{text}</p></body></html>")
    return buffer.getvalue()


def _row(corp_code: str, stock: str, name: str, rcept_no: str, report_nm: str, date: str) -> DisclosureRecord:
    return DisclosureRecord(
        corp_cls="K", corp_name=name, corp_code=corp_code, stock_code=stock,
        report_nm=report_nm, rcept_no=rcept_no, flr_nm=name, rcept_dt=date, rm="",
    )


FILINGS = {
    PSK_CORP: [
        _row(PSK_CORP, PSK, "피에스케이", "20261103000001", SUPPLY, "20261103"),
        _row(PSK_CORP, PSK, "피에스케이", "20261104000002", INSIDER, "20261104"),
        _row(PSK_CORP, PSK, "피에스케이", "20261114000003", QUARTERLY, "20261114"),
        _row(PSK_CORP, PSK, "피에스케이", "20261120000004", AMENDED_SUPPLY, "20261120"),
        _row(PSK_CORP, PSK, "피에스케이", "20261125000005", OWNERSHIP, "20261125"),
    ],
    TES_CORP: [
        _row(TES_CORP, TES, "테스", "20260801000006", DIVIDEND, "20260801"),
        _row(TES_CORP, TES, "테스", "20261015000007", SUPPLY, "20261015"),
        _row(TES_CORP, TES, "테스", "20261101000008", DIVIDEND, "20261101"),
    ],
}
DOCUMENTS = {
    "20261103000001": SUPPLY_TEXT,
    "20261114000003": QUARTERLY_TEXT,
    "20261120000004": AMENDMENT_TEXT,
    "20260801000006": _dividend_text("150", "2026-06-30"),
    "20261015000007": WITHHELD_TEXT,
    "20261101000008": _dividend_text("400", "2026-09-30"),
}


class FakeDart:
    """Stands in for DartClient: same three methods, canned answers,
    and a log of every call."""

    def __init__(self, *, page_size: int = 100, fail: dict | None = None) -> None:
        self.page_size = page_size
        self.calls: list[tuple] = []
        self.fail = dict(fail or {})

    def _maybe_fail(self, key):
        error = self.fail.pop(key, None)
        if error is not None:
            raise error

    def fetch_all_corp_codes(self):
        self.calls.append(("corpCode",))
        return [
            CorpCodeRecord(PSK_CORP, "피에스케이", "PSK INC.", PSK, "20260101"),
            CorpCodeRecord(TES_CORP, "테스", "TESCO.,LTD.", TES, "20260101"),
            CorpCodeRecord("09999999", "비상장", "UNLISTED", "", "20260101"),
        ]

    def search_disclosures(self, corp_code, bgn_de, end_de, page_no=1, page_count=100):
        self.calls.append(("list", corp_code, page_no))
        self._maybe_fail(("list", corp_code))
        rows = FILINGS.get(corp_code, [])
        start = (page_no - 1) * self.page_size
        return rows[start:start + self.page_size], len(rows)

    def fetch_document_zip(self, rcept_no):
        self.calls.append(("document", rcept_no))
        self._maybe_fail(("document", rcept_no))
        return _zip(DOCUMENTS[rcept_no])


def _companies(*codes):
    companies, unknown = bt.select_companies(list(codes))
    assert unknown == []
    return companies


def _run(fake=None, *, codes=(PSK, TES), max_documents=100, pause=0.0):
    client = bt.PacedClient(fake or FakeDart(), pause, sleep=lambda _s: None)
    outcomes, notes = bt.run_backtest(client, _companies(*codes), days=90, max_documents=max_documents)
    return client, outcomes, notes


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    block_network(monkeypatch)
    # The existing retry helpers back off with time.sleep; never wait.
    monkeypatch.setattr(scan_service.time, "sleep", lambda _s: None)
    monkeypatch.setattr(document_service.time, "sleep", lambda _s: None)


def _by_rcept(outcomes):
    return {o.filing.rcept_no: o for o in outcomes}


# --- the default issuer list ------------------------------------------

def test_default_tickers_are_exactly_the_44_added_in_156():
    batch = [
        c.krx_code for c in get_tracked_companies_for_source("OpenDART / DART", active_only=False)
        if "Korea DART expansion batch (2026-12-15)" in c.notes
    ]
    assert len(bt.KOREA_EXPANSION_TICKERS) == 44
    assert list(bt.KOREA_EXPANSION_TICKERS) == batch


def test_unknown_ticker_is_refused():
    companies, unknown = bt.select_companies([PSK, "999999", "NVDA"])
    assert [c.krx_code for c in companies] == [PSK]
    assert unknown == ["999999", "NVDA"]


# --- the same path the live bridge uses -------------------------------

def test_every_step_is_the_live_function_not_a_copy():
    assert bt.build_filing_signal_story is filing_signal_bridge.build_filing_signal_story
    assert bt._search_with_retry is scan_service._search_with_retry
    assert bt._filing_event_from_record is scan_service._filing_event_from_record
    assert bt._fetch_with_retry is document_service._fetch_with_retry
    assert bt.extract_excerpt is document_extractor.extract_excerpt
    assert bt.subsidiary_copy_decisions is filing_signal_bridge.subsidiary_copy_decisions
    source = pathlib.Path(bt.__file__).read_text(encoding="utf-8")
    for name in ("def tier_for", "FILING_CATEGORY_TIERS", "KOREAN_KEYWORD_LEXICON"):
        assert name not in source


def test_each_outcome_equals_what_the_bridge_projects_from_the_same_inputs():
    _client, outcomes, _notes = _run()
    from src.data_access.daily_news import dart_structured_fields as D

    excerpts = {r: document_extractor.extract_excerpt(_zip(t)).excerpt_original for r, t in DOCUMENTS.items()}
    history = D.build_dividend_history([
        (TES_CORP, "2026-06-30", 150), (TES_CORP, "2026-09-30", 400),
    ])
    for o in outcomes:
        story = filing_signal_bridge.build_filing_signal_story(
            o.filing, matched_rules=bt._matched_rules(o.filing.report_nm),
            retrieved_at="2026-12-15T00:00:00+00:00",
            excerpt=excerpts.get(o.filing.rcept_no), dividend_history=history,
        )
        assert (story.materiality_tier if story else None) == o.tier, o.filing.report_nm
        assert (story.headline if story else None) == o.headline


def test_tiers_per_filing():
    _client, outcomes, _notes = _run()
    got = {r: o.tier for r, o in _by_rcept(outcomes).items()}
    H, E = NewsMaterialityTier.HIGH_SIGNAL, NewsMaterialityTier.WATCHLIST
    B = NewsMaterialityTier.BACKGROUND
    # Both High filings carry a checked excerpt of their own field table,
    # so neither is capped although this run translates nothing
    # (2027-01-02).
    assert {r for r, o in _by_rcept(outcomes).items() if o.evidence_capped} == set()
    assert got == {
        "20261103000001": H,     # supply contract
        "20261104000002": None,  # routine insider report
        "20261114000003": E,     # quarterly report: Early since the 2026-12 DART tiering
        "20261120000004": B,     # amendment changing only a date: Background (2026-12-16)
        "20261125000005": None,  # ownership change: excluded category
        "20260801000006": E,     # first dividend: nothing to compare to
        "20261015000007": E,     # supply contract, figures withheld: no figure in the headline
        "20261101000008": H,     # 150 -> 400 won: at least double
    }


def test_unpublished_reasons():
    _client, outcomes, _notes = _run()
    by = _by_rcept(outcomes)
    assert by["20261104000002"].unpublished_reason == "no rule match or routine"
    assert by["20261125000005"].unpublished_reason == "excluded category: ownership_change"


# --- requests --------------------------------------------------------

def test_documents_only_for_filings_the_adapter_accepts():
    fake = FakeDart()
    _client, _outcomes, notes = _run(fake)
    fetched = {c[1] for c in fake.calls if c[0] == "document"}
    assert fetched == set(DOCUMENTS)
    assert notes["documents"]["not needed"] == 2


def test_document_cap_leaves_the_rest_tiered_without_a_document():
    fake = FakeDart()
    _client, outcomes, notes = _run(fake, max_documents=2)
    assert sum(1 for c in fake.calls if c[0] == "document") == 2
    assert notes["documents"]["over cap"] == len(DOCUMENTS) - 2
    by = _by_rcept(outcomes)
    # Without a document there is no field table and no figure, so no
    # card is High (the figures invariant, 2026-12-16): the material
    # 150 -> 400 dividend is Early until its document is read.
    assert by["20260801000006"].tier == NewsMaterialityTier.WATCHLIST
    assert by["20261101000008"].tier == NewsMaterialityTier.WATCHLIST
    assert by["20260801000006"].document == "over cap"


def test_report_warns_when_documents_are_missing():
    client, outcomes, notes = _run(max_documents=2)
    report = bt.format_report(outcomes, notes, _companies(PSK, TES), client.requests)
    assert "over cap 4" in report
    assert "never High, since no figure has been read" in report
    client, outcomes, notes = _run()
    assert "note:" not in bt.format_report(outcomes, notes, _companies(PSK, TES), client.requests)


def test_pagination_follows_the_live_scan():
    fake = FakeDart(page_size=2)
    import scripts.backtest_dart_tiers as module

    original = module.PAGE_SIZE
    module.PAGE_SIZE = 2
    try:
        _client, outcomes, _notes = _run(fake)
    finally:
        module.PAGE_SIZE = original
    assert [c[2] for c in fake.calls if c[0] == "list" and c[1] == PSK_CORP] == [1, 2, 3]
    assert len(outcomes) == 8


def test_every_request_is_paced_and_counted_retries_included():
    fake = FakeDart(fail={("list", PSK_CORP): DartRateLimitError("020", "limit")})
    sleeps: list[float] = []
    client = bt.PacedClient(fake, 1.5, sleep=sleeps.append)
    bt.run_backtest(client, _companies(PSK, TES), days=90, max_documents=100)
    # corpCode + PSK list twice (one retry) + TES list + 6 documents.
    assert client.requests == len(fake.calls) == 10
    assert sleeps == [1.5] * 9  # nothing before the first request


def test_a_failing_issuer_is_skipped_and_the_key_never_printed():
    secret = "crtfc_key=SHOULD-NOT-APPEAR"
    fake = FakeDart(fail={("list", TES_CORP): DartApiError("network", f"GET https://x/list.json?{secret}")})
    client, outcomes, notes = _run(fake)
    assert {o.company.krx_code for o in outcomes} == {PSK}
    report = bt.format_report(outcomes, notes, _companies(PSK, TES), client.requests)
    assert "SHOULD-NOT-APPEAR" not in report
    assert f"{TES} TES Co., Ltd.: DartApiError" in report


def test_error_lines_show_dart_status_but_no_exception_text():
    assert bt.safe_error(DartRateLimitError("020", "요청 제한을 초과하였습니다.")) == "DartRateLimitError (DART status 020)"
    assert bt.safe_error(DartApiError("network", "https://x?crtfc_key=k")) == "DartApiError"


def test_an_issuer_missing_from_the_corp_code_list_is_reported():
    fake = FakeDart()
    fake.fetch_all_corp_codes = lambda: []
    client = bt.PacedClient(fake, 0, sleep=lambda _s: None)
    outcomes, notes = bt.run_backtest(client, _companies(PSK), days=90, max_documents=10)
    assert outcomes == []
    assert notes["errors"] == [f"{PSK} PSK INC.: not in DART's corp code list"]


# --- the report ------------------------------------------------------

def test_report_sections():
    client, outcomes, notes = _run()
    report = bt.format_report(outcomes, notes, _companies(PSK, TES), client.requests)
    lines = report.splitlines()
    tiers = lines[lines.index("Per tier") + 1: lines.index("Per tier") + 5]
    assert [line.split() for line in tiers] == [
        ["High", "2"], ["Early", "3"], ["Background", "1"], ["not", "published", "2"],
    ]
    assert f"     1  {PSK}  PSK INC." in lines
    assert f"     1  {TES}  TES Co., Ltd." in lines
    assert "     2  supply_or_sales_contract" not in lines
    assert "     1  supply_or_sales_contract" in lines
    assert "     1  earnings" not in lines  # the quarterly report is Early now
    assert "     1  financing" in lines
    assert "High filings (2)" in lines
    assert (
        "Capped from High: no filing excerpt and no checked field-table excerpt on the card"
        " (this run translates nothing) (0)"
    ) in lines


def test_high_lines_carry_the_contract_amount_and_revenue_share():
    client, outcomes, notes = _run()
    report = bt.format_report(outcomes, notes, _companies(PSK, TES), client.requests)
    high = report.split("High filings (2)\n", 1)[1].split("\n\n", 1)[0].splitlines()
    assert len(high) == 2
    # Each line carries the receipt number, so a filing can be looked up.
    assert high[0].startswith("  2026-11-01  20261101000008  TES Co., Ltd.  [financing]")
    assert "|" not in high[0]
    assert high[1].startswith("  2026-11-03  20261103000001  PSK INC.  [supply_or_sales_contract]")
    assert high[1].endswith("| ₩48,213,000,000, 11.69% of revenue")
    # The withheld contract is listed with the Early cards it moved to.
    early = report.split("Early cards of High document types, and forecasts (", 1)[1]
    assert "20261015000007" in early and "| amount withheld, % of revenue withheld" in early


def test_excerpts_are_printed_only_when_asked():
    client, outcomes, notes = _run()
    plain = bt.format_report(outcomes, notes, _companies(PSK, TES), client.requests)
    shown = bt.format_report(outcomes, notes, _companies(PSK, TES), client.requests, show_excerpts=True)
    assert "excerpt:" not in plain
    high = shown.split("High filings (2)\n", 1)[1].split("\n\n", 1)[0].splitlines()
    # Every High line is followed by its excerpt: the filing's own text.
    assert [line.startswith("      excerpt: ") for line in high] == [False, True] * 2
    assert "48,213,000,000" in high[3]


def test_all_tracked_selects_every_active_dart_issuer():
    from src.config.tracked_companies import get_tracked_companies_for_source

    companies, unknown = bt.select_companies(None, all_tracked=True)
    assert unknown == []
    assert companies == list(get_tracked_companies_for_source("OpenDART / DART"))
    assert len(companies) == 86


# --- writes nothing ---------------------------------------------------

def test_main_writes_nothing(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EDGE_DART_API_KEY", "test-key")

    def refuse(*_a, **_k):
        raise AssertionError("the backtest must not write")

    real_open = builtins.open

    def guarded_open(file, mode="r", *args, **kwargs):
        if any(flag in mode for flag in "wax+"):
            raise AssertionError(f"the backtest must not write: {file}")
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", guarded_open)
    monkeypatch.setattr(pathlib.Path, "write_text", refuse)
    monkeypatch.setattr(pathlib.Path, "write_bytes", refuse)
    monkeypatch.setattr(pathlib.Path, "mkdir", refuse)
    monkeypatch.setattr(scan_service, "_save_cache", refuse)
    monkeypatch.setattr(document_service, "_save_cache", refuse)

    code = bt.main(
        ["--ticker", PSK, "--ticker", TES, "--pause-seconds", "0"],
        client_factory=lambda key: FakeDart(), sleep=lambda _s: None,
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "High filings (2)" in out
    assert "(this run translates nothing) (0)" in out
    assert list(tmp_path.iterdir()) == []


def test_the_script_imports_no_storage():
    source = pathlib.Path(bt.__file__).read_text(encoding="utf-8")
    imports = "\n".join(
        line for line in source.splitlines() if line.startswith(("import ", "from ")) or line.startswith("    _")
    )
    for name in ("backend_factory", "candidate_store", "postgres", "state_db", "get_or_fetch_excerpt",
                 "translation", "settings"):
        assert name not in imports, name


# --- arguments --------------------------------------------------------

@pytest.mark.parametrize("argv, message", [
    (["--days", "0"], "--days must be between 1 and 90"),
    (["--days", "91"], "--days must be between 1 and 90"),
    (["--ticker", "999999"], "not tracked DART issuers: 999999"),
    (["--max-documents", "-1"], "--max-documents cannot be negative"),
])
def test_bad_arguments_exit_2(argv, message, monkeypatch, capsys):
    monkeypatch.setenv("EDGE_DART_API_KEY", "test-key")
    assert bt.main(argv, client_factory=lambda key: FakeDart()) == 2
    assert message in capsys.readouterr().err


def test_missing_key_exits_2_and_names_only_the_variable(monkeypatch, capsys):
    monkeypatch.delenv("MY_DART_KEY", raising=False)
    assert bt.main(["--api-key-env", "MY_DART_KEY"], client_factory=lambda key: FakeDart()) == 2
    assert "MY_DART_KEY is not set" in capsys.readouterr().err


def test_corp_code_list_failure_exits_1_without_the_message(monkeypatch, capsys):
    monkeypatch.setenv("EDGE_DART_API_KEY", "test-key")
    fake = FakeDart()

    def boom():
        raise DartApiError("network", "https://opendart.fss.or.kr/api/corpCode.xml?crtfc_key=test-key")

    fake.fetch_all_corp_codes = boom
    assert bt.main(["--ticker", PSK], client_factory=lambda key: fake, sleep=lambda _s: None) == 1
    err = capsys.readouterr().err
    assert "test-key" not in err and "DartApiError" in err


# --- a parent's copy of a tracked subsidiary's filing ------------------

LS_CORP, LS_ELECTRIC = "006260", "010120"
LS_CORP_CORP, LS_ELECTRIC_CORP = "00105952", "00105873"
COPY_TEXT = (
    "단일판매ㆍ공급계약체결(자회사의 주요경영사항) 자회사인 엘에스일렉트릭 주식회사 의 주요경영사항신고 "
    "1. 판매ㆍ공급계약 구분 공사수주 2. 계약내역 계약금액(원) 181,229,274,677 최근매출액(원) "
    "4,520,000,000,000 매출액대비(%) 4.0"
)
OWN_TEXT = (
    "단일판매ㆍ공급계약체결 1. 판매ㆍ공급계약 구분 공사수주 2. 계약내역 계약금액(원) 181,229,274,677 "
    "최근매출액(원) 4,520,000,000,000 매출액대비(%) 4.0"
)


class LsFakeDart(FakeDart):
    def fetch_all_corp_codes(self):
        return [
            CorpCodeRecord(LS_CORP_CORP, "LS", "LS Corp.", LS_CORP, "20260101"),
            CorpCodeRecord(LS_ELECTRIC_CORP, "엘에스일렉트릭", "LS ELECTRIC", LS_ELECTRIC, "20260101"),
        ]

    def search_disclosures(self, corp_code, bgn_de, end_de, page_no=1, page_count=100):
        rows = {
            LS_CORP_CORP: [_row(LS_CORP_CORP, LS_CORP, "LS", "20261001000101",
                                "단일판매ㆍ공급계약체결(자회사의 주요경영사항)", "20261001")],
            LS_ELECTRIC_CORP: [_row(LS_ELECTRIC_CORP, LS_ELECTRIC, "엘에스일렉트릭", "20261001000102",
                                    SUPPLY, "20261001")],
        }[corp_code]
        return rows, len(rows)

    def fetch_document_zip(self, rcept_no):
        return _zip({"20261001000101": COPY_TEXT, "20261001000102": OWN_TEXT}[rcept_no])


def test_a_parents_copy_of_a_tracked_subsidiarys_contract_is_counted_once():
    from datetime import datetime, timezone

    client = bt.PacedClient(LsFakeDart(), 0, sleep=lambda _s: None)
    outcomes, notes = bt.run_backtest(
        client, _companies(LS_CORP, LS_ELECTRIC), days=90, max_documents=10,
        today=datetime(2026, 12, 15, tzinfo=timezone.utc),
    )
    by = _by_rcept(outcomes)
    assert by["20261001000101"].tier is None
    assert by["20261001000101"].unpublished_reason == filing_signal_bridge.SUBSIDIARY_COPY_DUPLICATE
    assert by["20261001000102"].tier is NewsMaterialityTier.HIGH_SIGNAL
    assert not by["20261001000102"].evidence_capped  # its field table is the evidence
    report = bt.format_report(outcomes, notes, _companies(LS_CORP, LS_ELECTRIC), client.requests)
    assert f"        1  {filing_signal_bridge.SUBSIDIARY_COPY_DUPLICATE}" in report.splitlines()

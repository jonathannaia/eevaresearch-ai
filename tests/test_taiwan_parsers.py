"""Taiwan T2 parsers (design/research/taiwan-coverage.md, section 9), on
the real TWSE/TPEx OpenAPI records saved during the research:
tests/fixtures/taiwan/openapi_samples_20270102.json. No test touches the
network."""

from __future__ import annotations

import ast
import json
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from src.data_access.taiwan.amendments import amendment_markers
from src.data_access.taiwan.amounts import (
    MONTHLY_REVENUE_UNIT,
    filed_amount,
    find_filed_amounts,
    in_unit,
    parse_filed_amount,
    unit_from_label,
)
from src.data_access.taiwan.codes import parse_stock_code
from src.data_access.taiwan.dates import (
    YearMonth,
    find_filed_dates,
    parse_filed_date,
    parse_filed_date_range,
    parse_filed_year_month,
    parse_gregorian_compact_date,
    parse_roc_compact_date,
    parse_roc_year_month,
)
from src.data_access.taiwan.description_template import parse_description
from src.data_access.taiwan.monthly_revenue import parse_monthly_revenue_row
from src.data_access.taiwan.text_matching import as_filed, find_filed_span, matches, matching_form
from src.data_access.taiwan.times import TAIPEI, parse_filed_at, parse_filing_time
from src.logic.evidence_labels import COMPUTED_FIGURE_LABEL

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "taiwan" / "openapi_samples_20270102.json"
PACKAGE = ROOT / "src" / "data_access" / "taiwan"
SAMPLES = json.loads(FIXTURE.read_text(encoding="utf-8"))


def _code(record: dict) -> str:
    return record.get("公司代號") or record["SecuritiesCompanyCode"]


def _subject(record: dict) -> str:
    # TWSE's key has a trailing space; TPEx's does not.
    return record["主旨 "] if "主旨 " in record else record["主旨"]


def item(code: str, subject_fragment: str = "") -> dict:
    hits = [
        r
        for r in SAMPLES["twse_material_information"] + SAMPLES["tpex_material_information"]
        if _code(r) == code and subject_fragment in as_filed(_subject(r))
    ]
    assert len(hits) == 1, (code, subject_fragment, len(hits))
    return hits[0]


def description(code: str, subject_fragment: str = "") -> str:
    return as_filed(item(code, subject_fragment)["說明"])


ALL_ITEMS = SAMPLES["twse_material_information"] + SAMPLES["tpex_material_information"]


# -- fixture -------------------------------------------------------------


def test_the_fixture_holds_the_records_the_tests_name():
    codes = sorted(_code(r) for r in ALL_ITEMS)
    assert codes == sorted(
        ["6933", "2540", "2402", "6584", "7856", "8059", "4972", "6147", "6264", "6264", "4804", "6870"]
    )
    assert [r["公司代號"] for r in SAMPLES["twse_monthly_revenue"]] == ["2330"]
    # Kept as served: TWSE's subject key with its trailing space, TPEx's
    # character references undecoded.
    assert all("主旨 " in r for r in SAMPLES["twse_material_information"])
    assert "&#12175;" in item("6264", "背書保證")["主旨"]


# -- 1. dates --------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [("1160101", "2027-01-01"), ("1151231", "2026-12-31"), ("1171231", "2028-12-31"), ("1160102", "2027-01-02")],
)
def test_seven_digit_roc_date_fields(text, expected):
    assert parse_roc_compact_date(text).isoformat() == expected


def test_every_sample_items_own_date_fields_read():
    for record in ALL_ITEMS:
        assert parse_roc_compact_date(record["發言日期"]) is not None
        assert parse_roc_compact_date(record["事實發生日"]) is not None


def test_roc_year_month_and_gregorian_fields():
    row = SAMPLES["twse_monthly_revenue"][0]
    assert parse_roc_year_month(row["資料年月"]) == YearMonth(2026, 11)
    assert parse_roc_compact_date(row["出表日期"]) == date(2026, 12, 17)
    basics = SAMPLES["twse_company_basics"][0]
    assert parse_gregorian_compact_date(basics["上市日期"]) == date(1994, 9, 5)
    assert parse_gregorian_compact_date(basics["成立日期"]) == date(1987, 2, 21)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("115/12/31", "2026-12-31"),
        ("115/6/2", "2026-06-02"),
        ("116/01/01", "2027-01-01"),
        ("114/09/22", "2025-09-22"),
        ("115年12月31日", "2026-12-31"),
        ("民國115年11月09日", "2026-11-09"),
        ("民國99年1月1日", "2010-01-01"),  # two-digit year, but 民國 says which calendar
        ("2026年6月5日", "2026-06-05"),
        ("2026.12.31", "2026-12-31"),
        ("１１５年１２月３１日", "2026-12-31"),  # full-width digits
    ],
)
def test_dates_written_in_text(text, expected):
    assert parse_filed_date(text).isoformat() == expected


@pytest.mark.parametrize(
    "text",
    [
        "99/12/31",  # two-digit year with no 民國: ROC 99 or 1999?
        "99年12月31日",
        "9/23",  # no year at all, as in the subject "(補充9/23)"
        "115/12.31",  # mixed separators
        "115/02/30",  # no such day
        "000/01/01",  # ROC year 0
        "民國2026年1月1日",  # 民國 with a Gregorian year
        "115/13/01",
        "",
        "115年12月",  # a month, not a date
        "about 115/12/31",
    ],
)
def test_ambiguous_or_malformed_text_dates_are_rejected(text):
    assert parse_filed_date(text) is None


@pytest.mark.parametrize(
    ("parser", "text"),
    [
        (parse_roc_compact_date, "20270101"),  # Gregorian in a ROC field: not re-read
        (parse_roc_compact_date, "116010"),  # six digits: ROC 11 or ROC 116 with a short day?
        (parse_roc_compact_date, "1160230"),
        (parse_roc_compact_date, "0000101"),
        (parse_roc_compact_date, "116-01-01"),
        (parse_roc_compact_date, None),
        (parse_gregorian_compact_date, "1160101"),
        (parse_gregorian_compact_date, "19940931"),
        (parse_roc_year_month, "11513"),
        (parse_roc_year_month, "1151"),
        (parse_roc_year_month, "115/11"),
    ],
)
def test_malformed_fixed_width_dates_are_rejected(parser, text):
    assert parser(text) is None


def test_date_ranges_as_filed():
    chipbond = parse_description(description("6147")).field(2)
    assert chipbond.value == "115/6/2~115/12/31"
    span = parse_filed_date_range(chipbond.value)
    assert (span.start, span.end, span.is_range) == (date(2026, 6, 2), date(2026, 12, 31), True)

    single = parse_filed_date_range("115/12/30~115/12/30")
    assert single.is_range is False
    assert parse_filed_date_range("115/12/31").start == date(2026, 12, 31)


@pytest.mark.parametrize("text", ["115/12/31~115/6/2", "115/6/2~", "115/6/2~9/23", "115/1/1~115/2/1~115/3/1"])
def test_bad_ranges_are_rejected(text):
    assert parse_filed_date_range(text) is None


def test_every_date_in_a_description_both_calendars():
    # AMAX-KY (6933) writes Gregorian dates inside a ROC-dated item.
    found = find_filed_dates(description("6933"))
    assert found == (
        date(2026, 12, 31),
        date(2026, 6, 5),
        date(2026, 8, 13),
        date(2026, 11, 11),
        date(2026, 12, 30),
        date(2027, 1, 5),
    )


def test_a_description_with_an_unreadable_date_gives_no_partial_list():
    assert find_filed_dates("1.事實發生日:115/12/31\n2.原公告申報日期:99/12/31") is None


def test_a_year_and_month_from_a_self_settled_revenue_subject():
    subject = as_filed(_subject(item("2402")))
    assert "115年12月" in subject
    assert parse_filed_year_month("115年12月") == YearMonth(2026, 12)
    assert parse_filed_year_month("12月") is None
    assert parse_filed_year_month("115年13月") is None


# -- 2. times --------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [("92125", time(9, 21, 25)), ("70003", time(7, 0, 3)), ("183904", time(18, 39, 4)), ("000000", time(0, 0, 0))],
)
def test_filing_times_with_the_leading_zero_dropped(text, expected):
    assert parse_filing_time(text) == expected


@pytest.mark.parametrize("text", ["1234", "5", "246000", "236000", "235960", "9212a", "1234567", "", None, "09:21:25"])
def test_malformed_filing_times_are_rejected(text):
    assert parse_filing_time(text) is None


def test_filed_at_is_an_aware_taipei_datetime():
    amax = item("6933")
    assert amax["發言時間"] == "92125"
    moment = parse_filed_at(amax["發言日期"], amax["發言時間"])
    assert moment == datetime(2027, 1, 1, 9, 21, 25, tzinfo=TAIPEI)
    assert moment.utcoffset() == timedelta(hours=8)
    assert moment.astimezone(timezone.utc) == datetime(2027, 1, 1, 1, 21, 25, tzinfo=timezone.utc)

    ichia = item("2402")
    assert parse_filed_at(ichia["發言日期"], ichia["發言時間"]).isoformat() == "2027-01-01T18:39:04+08:00"


def test_every_sample_item_has_a_readable_filing_moment():
    for record in ALL_ITEMS:
        assert parse_filed_at(record["發言日期"], record["發言時間"]) is not None, _code(record)


def test_filed_at_fails_closed_on_either_part():
    assert parse_filed_at("1160101", "1234") is None
    assert parse_filed_at("20270101", "92125") is None


# -- 3. units ----------------------------------------------------------------


def test_an_approximate_amount_in_a_subject_keeps_its_filed_form():
    subject = as_filed(_subject(item("2402")))
    (amount,) = find_filed_amounts(subject)
    assert (amount.number, amount.unit, amount.currency, amount.approximate) == ("11.53", "億元", "新台幣", True)
    assert subject[amount.span[0]:amount.span[1]] == "約新台幣11.53億元"
    assert amount.unit_source == "filed"

    computed = in_unit(amount, "元")
    assert computed.value == Decimal("1153000000")
    assert computed.currency_code == "TWD"
    assert computed.approximate is True
    assert computed.label == COMPUTED_FIGURE_LABEL == "Eeva's calculation"
    assert computed.filed is amount  # the filed figure travels with it, unchanged


def test_amounts_inside_descriptions():
    chipbond = parse_description(description("6147")).field(5)
    (amount,) = find_filed_amounts(chipbond.value)
    assert (amount.number, amount.unit, amount.currency, amount.approximate) == ("1,523,602", "仟元", "新台幣", False)
    assert amount.value == Decimal("1523602")
    assert in_unit(amount, "億元").value == Decimal("15.23602")

    # 約 after the currency word.
    (contract,) = find_filed_amounts(description("6584"))
    assert (contract.number, contract.unit, contract.currency, contract.approximate) == (
        "391,625", "仟元", "新台幣", True,
    )

    # A foreign currency is kept as filed and never becomes NT$.
    yen = [a for a in find_filed_amounts(description("7856")) if a.number == "7,073,585"]
    assert len(yen) == 1
    assert (yen[0].currency, yen[0].currency_code, yen[0].unit) == ("日幣", "JPY", "元")
    assert in_unit(yen[0], "千元").currency_code == "JPY"


def test_a_figure_with_no_currency_word_gets_none_filled_in():
    (amount,) = find_filed_amounts("交易總金額1,500元")
    assert amount.currency is None
    assert in_unit(amount, "元").currency_code is None


@pytest.mark.parametrize(
    "text",
    [
        "新台幣1,000兆元",  # unit outside the table
        "約11億美元",  # 億 + 美元 (from the 6446 sample): not a unit we read
        "新台幣1,00,0仟元",  # malformed grouping
        "新台幣一億元",  # Chinese numerals
        "1,523,602",  # no unit at all
        "",
    ],
)
def test_unknown_units_and_malformed_amounts_are_not_read(text):
    assert parse_filed_amount(text) is None


def test_no_amount_is_found_behind_an_unknown_unit():
    assert find_filed_amounts("市場規模約為11億美元，及1,000兆元") == ()


@pytest.mark.parametrize(
    ("number", "unit"), [("1,000", "萬美元"), ("1,000", "兆元"), ("abc", "仟元"), ("1,000", None)]
)
def test_separately_filed_number_and_unit_fail_closed(number, unit):
    assert filed_amount(number, unit) is None


def test_unit_in_a_field_label():
    assert unit_from_label("(3)背書保證之限額(仟元)") == "仟元"
    assert unit_from_label("營業收入（百萬元）") == "百萬元"
    assert unit_from_label("價值(兆元)") is None
    assert unit_from_label("(仟元)與(萬元)") is None
    assert unit_from_label("公司名稱") is None
    assert filed_amount("1,769,934", unit_from_label("(3)背書保證之限額(仟元)")).value == Decimal("1769934")


def test_in_unit_refuses_an_unknown_target():
    amount = parse_filed_amount("新台幣1,000仟元")
    assert in_unit(amount, "兆元") is None


# -- monthly revenue (TSMC) -------------------------------------------------


def test_tsmc_monthly_revenue_row_as_filed():
    row = parse_monthly_revenue_row(SAMPLES["twse_monthly_revenue"][0])
    assert (row.company_code, row.company_name, row.period, row.table_date) == (
        "2330", "台積電", YearMonth(2026, 11), date(2026, 12, 17),
    )
    current = row.current_month
    assert current.number == "561906541"
    assert current.unit == MONTHLY_REVENUE_UNIT == "仟元"
    assert current.unit_source == "dataset_convention"  # not a filed word
    assert current.currency is None  # no currency word was filed
    assert row.year_on_year_percent.as_filed == "63.52851303685409"
    assert row.month_on_month_percent.as_filed == "-4.256975654764549"
    assert row.note == "因先進製程產品需求增加所致。"

    # The conversion is ours and labelled so; the filed figure is untouched.
    billions = in_unit(current, "元").value / Decimal(1_000_000_000)
    assert billions == Decimal("561.906541")
    assert in_unit(current, "元").currency_code == "TWD"
    assert in_unit(current, "元").label == "Eeva's calculation"


def test_tsmc_row_matches_tsmcs_own_figures_which_pin_the_unit():
    # TSMC reported November 2025 revenue of NT$343.61 billion and
    # NT$3,474.05 billion year to date (https://pr.tsmc.com/english/news/3275).
    row = parse_monthly_revenue_row(SAMPLES["twse_monthly_revenue"][0])
    last_year = in_unit(row.same_month_last_year, "元").value / Decimal(1_000_000_000)
    ytd = in_unit(row.cumulative_last_year, "元").value / Decimal(1_000_000_000)
    assert round(last_year, 2) == Decimal("343.61")
    assert round(ytd, 2) == Decimal("3474.05")


def test_a_bad_revenue_cell_is_none_on_its_own():
    raw = dict(SAMPLES["twse_monthly_revenue"][0])
    raw["營業收入-去年同月增減(%)"] = ""
    raw["營業收入-上月營收"] = "n/a"
    raw["備註"] = "-"
    row = parse_monthly_revenue_row(raw)
    assert row.year_on_year_percent is None
    assert row.previous_month is None
    assert row.note is None
    assert row.current_month.number == "561906541"


@pytest.mark.parametrize(
    ("key", "value"), [("公司代號", ""), ("資料年月", "2026-11"), ("資料年月", "11513"), ("公司代號", None)]
)
def test_a_revenue_row_without_code_or_period_is_refused(key, value):
    raw = dict(SAMPLES["twse_monthly_revenue"][0])
    raw[key] = value
    assert parse_monthly_revenue_row(raw) is None


# -- 4. NFKC for matching only ----------------------------------------------


def test_kangxi_radicals_are_shown_as_filed_and_matched_folded():
    raw = item("6264", "背書保證")["主旨"]
    shown = as_filed(raw)
    assert "&#" not in shown
    assert "\u2f8f" in shown and "\u2fa6" in shown  # ⾏ and ⾦, as filed
    assert "公開發行公司資金貸與" not in shown
    assert "公開發行公司資金貸與" in matching_form(raw)

    start, end = find_filed_span("公開發行公司資金貸與及背書保證處理準則之規定", shown)
    passage = shown[start:end]
    assert passage == "公開發\u2f8f公司資\u2fa6貸與及背書保證處理準則\r\n之規定"  # the filed characters, wrap and all
    assert matches("資金貸與", raw)


def test_matching_drops_hard_wraps_but_never_rewrites_the_filed_text():
    subject = as_filed(_subject(item("2540")))
    assert "受託人及代理還本付息機構\r\n異動" in subject
    assert matches("受託人及代理還本付息機構異動", subject)
    start, end = find_filed_span("代理還本付息機構異動", subject)
    assert subject[start:end] == "代理還本付息機構\r\n異動"
    # An English line wrap still stands for a space.
    assert matches("Food and Drug Administration", "U.S. Food and Drug\n   Administration")
    assert not matches("DrugAdministration", "U.S. Food and Drug\n   Administration")


def test_nfkc_does_not_turn_a_different_character_into_a_match():
    shown = as_filed(item("7856")["主旨"])
    assert "株式会社" in shown  # 会 (U+4F1A), decoded from &#20250;
    assert matches("株式会社", shown)
    assert not matches("株式會社", shown)


def test_a_span_that_is_absent_or_repeated_is_refused():
    shown = description("6147")
    assert find_filed_span("不存在的文字", shown) is None
    assert find_filed_span("不適用", shown) is None  # printed in many fields


# -- 5. the 說明 template ---------------------------------------------------


def test_chipbond_asset_template_reads_all_31_fields():
    text = description("6147")
    template = parse_description(text)
    assert template.status == "ok" and template.complete
    assert [f.number for f in template.fields] == list(range(1, 32))
    assert template.field(1).value == "機器設備"
    assert template.field(6).value == "迪思科高科技股份有限公司 ；非關係人。"
    assert template.field(30).label == "前已就同一件事件發布重大訊息日期"
    assert template.field(30).is_not_applicable
    assert template.field_labelled("前已就同一件事件發布重大訊息日期").number == 30
    for f in template.fields:
        assert text[f.value_span[0]:f.value_span[1]] == f.value


def test_a_wrapped_label_is_joined_for_lookup_and_kept_as_filed():
    template = parse_description(description("7856"))
    six = template.field(6)
    assert "\n" in six.label_as_filed
    assert six.label == "交易相對人及其與公司之關係（交易相對人如屬自然人，且非公司之關係人者，得免揭露其姓名）"
    assert six.value == "Hermes-Epitek Japan株式会社（其他關係人）"


def test_a_numbered_list_inside_a_value_is_not_taken_for_fields():
    template = parse_description(description("4804"))
    assert template.complete
    assert [f.number for f in template.fields] == list(range(1, 11))
    ten = template.field(10)
    assert ten.value.startswith("1.董事長蔡輝明")
    assert "2.新任董事長待董事會選任後另行公告。" in ten.value


def test_full_width_colons_are_label_separators_too():
    template = parse_description(description("6870"))
    assert template.complete
    assert template.field(1).value == "民國115年11月04日"
    assert template.field(5).value.startswith("(1)公司面額變更核准日期/事實發生日：民國115年11月04日")


def test_an_unclosed_bracket_in_a_label_makes_that_field_unreadable():
    # 8059's field 3 label opens "(如合併另一方公司…" and never closes it,
    # so where the label ends cannot be read. Field 3 gets nothing.
    template = parse_description(description("8059"))
    assert template.status == "ok"
    assert template.unreadable == (3,)
    assert template.field(3) is None
    assert template.complete is False
    assert template.field(4).value == "(1)存續公司：HNI\r\n(2)消滅公司：SPI"
    # Footnotes after the last field belong to the form, not to field 31.
    assert template.field(31).value == "HNI與SPI之合併生效日為2026.12.31。"
    assert template.footnotes.startswith("註二、既存或新設公司")


def _swap_lines(text: str, first: str, second: str) -> str:
    lines = text.split("\n")
    i = next(n for n, line in enumerate(lines) if line.startswith(first))
    j = next(n for n, line in enumerate(lines) if line.startswith(second))
    lines[i], lines[j] = lines[j], lines[i]
    return "\n".join(lines)


@pytest.mark.parametrize(("first", "second"), [("2.", "3."), ("1.", "2."), ("5.", "6.")])
def test_fields_out_of_order_give_no_fields_at_all(first, second):
    text = _swap_lines(description("2402"), first, second)
    template = parse_description(text)
    assert template.status == "out_of_order"
    assert template.fields == ()
    assert template.field(1) is None
    assert template.complete is False


def test_a_missing_field_is_listed_and_the_rest_still_read():
    lines = description("2402").split("\n")
    text = "\n".join(line for line in lines if not line.startswith("4."))
    template = parse_description(text)
    assert template.status == "ok"
    assert template.missing == (4,)
    assert template.complete is False
    assert template.field(4) is None
    assert template.field(5).value.startswith("毅嘉科技自行結算115年12月合併營收約新台幣11.53億元")


def test_a_list_number_that_could_be_the_next_field_is_refused():
    text = "1.事實發生日:115/12/31\n2.發生緣由:\n1.甲\n2.乙\n3.因應措施:無"
    template = parse_description(text)
    assert template.status == "ambiguous_numbering"
    assert template.fields == ()


def test_a_label_with_no_colon_is_unreadable_not_guessed():
    text = "1.事實發生日:115/12/31\n2.公司名稱 艾瑪斯科技\n3.因應措施:無"
    template = parse_description(text)
    assert template.unreadable == (2,)
    assert template.field(2) is None
    assert template.field(3).value == "無"


def test_a_label_may_not_run_into_a_bracketed_sub_item():
    text = "1.事實發生日:115/12/31\n2.被背書保證之\n(1)公司名稱:富永營造\n3.因應措施:無"
    assert parse_description(text).unreadable == (2,)


@pytest.mark.parametrize("text", ["", "   ", None, "本公司無重大訊息"])
def test_text_with_no_numbered_fields(text):
    template = parse_description(text)
    assert template.status == "no_fields"
    assert template.complete is False


def test_every_sample_description_reads_except_the_real_unreadable_field():
    for record in ALL_ITEMS:
        template = parse_description(as_filed(record["說明"]))
        if _code(record) == "8059":
            assert template.unreadable == (3,)
        else:
            assert template.complete, _code(record)


# -- 6. amendment markers ---------------------------------------------------


def _markers(code: str, fragment: str = ""):
    record = item(code, fragment)
    return amendment_markers(as_filed(_subject(record)), parse_description(as_filed(record["說明"])))


def test_a_bracketed_supplement_with_its_earlier_filing_field_not_applicable():
    markers = _markers("6584")
    assert markers.is_supplement and markers.is_amendment
    assert markers.subject_markers == ("(補充)",)
    assert markers.earlier_filing_dates == ()
    assert markers.earlier_filing_unreadable is False
    # The contract template numbers this field 21, not 30: found by label.
    record = parse_description(description("6584"))
    assert record.field_labelled("前已就同一件事件發布重大訊息日期").number == 21


def test_a_supplement_reference_without_a_year_is_kept_as_filed_not_dated():
    markers = _markers("8059")
    assert markers.subject_markers == ("(補充9/23)",)
    assert markers.is_supplement
    assert markers.earlier_filing_dates == ()
    assert markers.earlier_filing_unreadable is True
    assert markers.is_amendment


def test_a_bare_supplement_word_in_the_subject():
    markers = _markers("4972")
    assert markers.subject_markers == ("補充",)
    assert markers.is_supplement and not markers.is_correction


def test_a_change_notice_names_the_filing_it_amends():
    markers = _markers("2540")
    assert markers.is_supplement is False and markers.is_correction is False
    assert markers.earlier_filing_field.label == "原公告申報日期"
    assert markers.earlier_filing_dates == (date(2025, 9, 22),)
    assert markers.earlier_filing_summary == "本公司董事會決議發行114年度第一次無擔保普通公司債"
    assert markers.is_amendment


def test_a_new_event_carries_no_amendment_marker():
    for code, fragment in (("6147", ""), ("2402", ""), ("4804", ""), ("6933", "")):
        markers = _markers(code, fragment)
        assert markers.is_amendment is False, code
        assert markers.subject_markers == ()


def test_a_correction_and_an_unreadable_earlier_filing_date():
    template = parse_description("1.事實發生日:115/12/31\n2.前已就同一件事件發布重大訊息日期:上月")
    markers = amendment_markers("更正本公司115年11月營收", template)
    assert markers.is_correction and markers.subject_markers == ("更正",)
    assert markers.earlier_filing_unreadable is True
    dated = amendment_markers(
        "公告本公司取得機器設備", parse_description("1.事實發生日:115/12/31\n2.前已就同一件事件發布重大訊息日期:115/09/23")
    )
    assert dated.earlier_filing_dates == (date(2026, 9, 23),)
    assert dated.is_amendment


# -- stock codes -------------------------------------------------------------


@pytest.mark.parametrize("text, expected", [
    ("2330", "2330"), (" 3105 ", "3105"), ("00878", "00878"), ("2881A", "2881A"),
    ("233", None), ("2330.TW", None), ("tsmc", None), ("", None), (None, None), (2330, None),
    ("２３３０", None),  # full-width digits are not folded: the code is kept exactly as filed
])
def test_a_stock_code_is_four_to_six_digits_or_capitals(text, expected):
    assert parse_stock_code(text) == expected


# -- no I/O and not wired --------------------------------------------------

_FORBIDDEN_MODULES = ("requests", "httpx", "aiohttp", "urllib", "http", "socket", "ssl", "sqlite3",
                      "psycopg", "psycopg2", "sqlalchemy", "streamlit", "os", "pathlib", "subprocess")


def test_the_taiwan_package_does_no_io():
    for path in sorted(PACKAGE.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                names = []
            for name in names:
                assert name.split(".")[0] not in _FORBIDDEN_MODULES, (path.name, name)
                if name.startswith("src."):
                    assert name.startswith(("src.data_access.taiwan", "src.logic.evidence_labels")), (path.name, name)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in ("open", "eval", "exec", "__import__"), path.name


def _taiwan_parser_imports(path):
    names = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return {n for n in names if n == "src.data_access.taiwan" or n.startswith("src.data_access.taiwan.")}


def test_only_the_t1_openapi_client_imports_it():
    """T1 (src/data_access/taiwan_openapi/, dormant) is the parsers' one
    user. No worker, page or script reads them directly."""
    client_package = ROOT / "src/data_access/taiwan_openapi"
    users = set()
    for folder in ("src", "scripts", "app.py"):
        base = ROOT / folder
        paths = [base] if base.is_file() else base.rglob("*.py")
        for path in paths:
            if PACKAGE in path.parents:
                continue
            if _taiwan_parser_imports(path):
                users.add(str(path.relative_to(ROOT)))
    assert users and all(client_package in (ROOT / u).parents for u in users), users

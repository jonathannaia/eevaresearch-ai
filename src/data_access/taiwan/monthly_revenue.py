"""One row of the monthly-revenue tables (TWSE t187ap05_L, TPEx
mopsfin_t187ap05_O), read field by field.

Both markets use the same Chinese field names. Every figure stays the
string the table gave; the amounts carry the dataset's unit (NT$
thousand, see `amounts.MONTHLY_REVENUE_UNIT_BASIS`) marked as a
convention, and the percentages are the exchange's own computed fields,
kept as filed (e.g. `63.52851303685409`), not recomputed by us.

A row without a readable company code or 資料年月 is refused whole. Any
other field that does not read comes back as None on its own, so one bad
cell never hides or alters the rest.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Mapping

from src.data_access.taiwan.amounts import FiledAmount, monthly_revenue_amount
from src.data_access.taiwan.codes import parse_stock_code
from src.data_access.taiwan.dates import YearMonth, parse_roc_compact_date, parse_roc_year_month

FIELD_TABLE_DATE = "出表日期"
FIELD_PERIOD = "資料年月"
FIELD_CODE = "公司代號"
FIELD_NAME = "公司名稱"
FIELD_INDUSTRY = "產業別"
FIELD_CURRENT_MONTH = "營業收入-當月營收"
FIELD_PREVIOUS_MONTH = "營業收入-上月營收"
FIELD_SAME_MONTH_LAST_YEAR = "營業收入-去年當月營收"
FIELD_MOM_PERCENT = "營業收入-上月比較增減(%)"
FIELD_YOY_PERCENT = "營業收入-去年同月增減(%)"
FIELD_CUMULATIVE = "累計營業收入-當月累計營收"
FIELD_CUMULATIVE_LAST_YEAR = "累計營業收入-去年累計營收"
FIELD_CUMULATIVE_PERCENT = "累計營業收入-前期比較增減(%)"
FIELD_NOTE = "備註"

_PERCENT = re.compile(r"-?\d+(?:\.\d+)?")


@dataclass(frozen=True)
class FiledPercent:
    """A percentage exactly as the exchange's table gives it."""

    as_filed: str

    @property
    def value(self) -> Decimal:
        return Decimal(self.as_filed)


@dataclass(frozen=True)
class MonthlyRevenueRow:
    company_code: str
    period: YearMonth
    company_name: str | None
    industry: str | None
    table_date: date | None
    current_month: FiledAmount | None
    previous_month: FiledAmount | None
    same_month_last_year: FiledAmount | None
    month_on_month_percent: FiledPercent | None
    year_on_year_percent: FiledPercent | None
    cumulative: FiledAmount | None
    cumulative_last_year: FiledAmount | None
    cumulative_percent: FiledPercent | None
    #: The company's own explanation, as filed; None where the table
    #: prints "-" (no note).
    note: str | None


def _text(row: Mapping[str, object], key: str) -> str | None:
    value = row.get(key)
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped or None


def _percent(row: Mapping[str, object], key: str) -> FiledPercent | None:
    value = _text(row, key)
    if value is None or _PERCENT.fullmatch(value) is None:
        return None
    return FiledPercent(value)


def _amount(row: Mapping[str, object], key: str) -> FiledAmount | None:
    return monthly_revenue_amount(_text(row, key))


def parse_monthly_revenue_row(row: Mapping[str, object]) -> MonthlyRevenueRow | None:
    code = parse_stock_code(_text(row, FIELD_CODE))
    period = parse_roc_year_month(_text(row, FIELD_PERIOD))
    if code is None or period is None:
        return None
    note = _text(row, FIELD_NOTE)
    return MonthlyRevenueRow(
        company_code=code,
        period=period,
        company_name=_text(row, FIELD_NAME),
        industry=_text(row, FIELD_INDUSTRY),
        table_date=parse_roc_compact_date(_text(row, FIELD_TABLE_DATE)),
        current_month=_amount(row, FIELD_CURRENT_MONTH),
        previous_month=_amount(row, FIELD_PREVIOUS_MONTH),
        same_month_last_year=_amount(row, FIELD_SAME_MONTH_LAST_YEAR),
        month_on_month_percent=_percent(row, FIELD_MOM_PERCENT),
        year_on_year_percent=_percent(row, FIELD_YOY_PERCENT),
        cumulative=_amount(row, FIELD_CUMULATIVE),
        cumulative_last_year=_amount(row, FIELD_CUMULATIVE_LAST_YEAR),
        cumulative_percent=_percent(row, FIELD_CUMULATIVE_PERCENT),
        note=None if note in (None, "-") else note,
    )

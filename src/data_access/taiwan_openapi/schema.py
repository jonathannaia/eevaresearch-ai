"""Schema check and mapping for one endpoint's payload. Pure: no I/O.

`check_payload(endpoint, payload)` takes the decoded JSON and returns
exactly one of:

- OK: every row passed, with one record per row, in the payload's order;
- EMPTY: the payload was an empty array. The read was fine and there are
  zero items (TWSE's material-information table on a day nobody filed).
  That is not the same as a failed read;
- UNAVAILABLE: with the reason, and no records at all.

It fails closed, for the whole endpoint, never row by row. One bad row
means the batch is not what we think it is, so none of it is returned:

- the payload is not an array, or a row is not an object;
- a required key is missing from any row. A rename counts as missing:
  TWSE's "主旨 " becoming "主旨" is a schema change we want to review,
  not one to paper over;
- a required value is not a string (the exchanges send every value,
  numbers included, as a string);
- a value we key or time on cannot be read by its T2 parser.

Values we key or time on, per kind. Everything else is kept as filed, or
None where T2 reads it as absent (an empty revenue percentage, printed
where last year's base was zero):

- material information: the code, the table date (出表日期 / Date), the
  filing date and time (發言日期 + 發言時間, Taipei), the fact date
  (事實發生日) and a non-empty subject;
- monthly revenue: the code, the period (資料年月), the table date and
  the current month's revenue (T2's `parse_monthly_revenue_row`, in
  thousand NT$);
- company basics: the code, the table date and the listing date.

Every date, time, code and amount goes through src/data_access/taiwan/:
nothing is parsed here.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum

from src.data_access.taiwan.codes import parse_stock_code
from src.data_access.taiwan.dates import parse_gregorian_compact_date, parse_roc_compact_date
from src.data_access.taiwan.monthly_revenue import MonthlyRevenueRow, parse_monthly_revenue_row
from src.data_access.taiwan.text_matching import as_filed
from src.data_access.taiwan.times import parse_filed_at
from src.data_access.taiwan_openapi.endpoints import (
    CompanyBasicsKeys,
    Endpoint,
    EndpointKind,
    MaterialInformationKeys,
)


class ReadStatus(str, Enum):
    OK = "ok"
    EMPTY = "empty"
    UNAVAILABLE = "unavailable"


class Reason(str, Enum):
    """Why an endpoint is unavailable. Codes only: never a response body."""

    DISABLED = "disabled"
    ALREADY_READ = "already_read_this_run"
    TIMEOUT = "timeout"
    NETWORK_ERROR = "network_error"
    REQUEST_ERROR = "request_error"
    HTTP_STATUS = "http_status"
    NOT_JSON = "not_json"
    NOT_AN_ARRAY = "not_an_array"
    SCHEMA_MISMATCH = "schema_mismatch"
    VALUE_UNREADABLE = "value_unreadable"


@dataclass(frozen=True)
class MaterialInformationItem:
    """One 重大訊息 item. Text fields are as filed (T2's `as_filed`: HTML
    character references decoded, nothing else)."""

    stock_code: str
    company_name: str
    table_date: date
    filed_at: datetime  # aware, Taipei time: when the company filed it
    fact_date: date
    subject: str
    clause: str
    description: str


@dataclass(frozen=True)
class CompanyBasics:
    """A company-basics row: identity and dates only. The payload's
    people and contact fields are never read."""

    stock_code: str
    company_name: str
    short_name: str
    #: As filed, padding included ("WIN　　"): trim only to compare.
    english_short_name: str
    registered_country_as_filed: str
    industry_as_filed: str
    table_date: date
    listed_on: date
    incorporated_on: date | None


Record = MaterialInformationItem | MonthlyRevenueRow | CompanyBasics


@dataclass(frozen=True)
class SchemaResult:
    status: ReadStatus
    records: tuple[Record, ...] = ()
    reason: Reason | None = None
    #: Safe, short, and about the schema only: key names and a row
    #: number, never a value or a body.
    detail: str = ""
    missing_keys: tuple[str, ...] = ()
    unexpected_keys: tuple[str, ...] = ()


class _Unreadable(Exception):
    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.key = key


def _unavailable(reason: Reason, detail: str, **keys: tuple[str, ...]) -> SchemaResult:
    return SchemaResult(status=ReadStatus.UNAVAILABLE, reason=reason, detail=detail, **keys)


def _need(value, key: str):
    if value is None:
        raise _Unreadable(key)
    return value


def _material(row: Mapping[str, str], keys: MaterialInformationKeys) -> MaterialInformationItem:
    subject = as_filed(row[keys.subject])
    if not subject or not subject.strip():
        raise _Unreadable(keys.subject)
    return MaterialInformationItem(
        stock_code=_need(parse_stock_code(row[keys.code]), keys.code),
        company_name=as_filed(row[keys.company_name]),
        table_date=_need(parse_roc_compact_date(row[keys.table_date]), keys.table_date),
        filed_at=_need(parse_filed_at(row[keys.filed_date], row[keys.filed_time]),
                       f"{keys.filed_date} + {keys.filed_time}"),
        fact_date=_need(parse_roc_compact_date(row[keys.fact_date]), keys.fact_date),
        subject=subject,
        clause=row[keys.clause],
        description=as_filed(row[keys.description]),
    )


def _revenue(row: Mapping[str, str], endpoint: Endpoint) -> MonthlyRevenueRow:
    keys = endpoint.keys
    parsed = parse_monthly_revenue_row(row)
    if parsed is None:
        # T2 returns None only when the code or the period does not read.
        raise _Unreadable(keys.code if parse_stock_code(row[keys.code]) is None else keys.period)
    _need(parsed.table_date, keys.table_date)
    _need(parsed.current_month, keys.current_month)
    return parsed


def _basics(row: Mapping[str, str], keys: CompanyBasicsKeys) -> CompanyBasics:
    return CompanyBasics(
        stock_code=_need(parse_stock_code(row[keys.code]), keys.code),
        company_name=as_filed(row[keys.company_name]),
        short_name=as_filed(row[keys.short_name]),
        english_short_name=row[keys.english_short_name],
        registered_country_as_filed=row[keys.registered_country],
        industry_as_filed=row[keys.industry],
        table_date=_need(parse_roc_compact_date(row[keys.table_date]), keys.table_date),
        listed_on=_need(parse_gregorian_compact_date(row[keys.listed]), keys.listed),
        incorporated_on=parse_gregorian_compact_date(row[keys.incorporated]),
    )


def _record(endpoint: Endpoint, row: Mapping[str, str]) -> Record:
    if endpoint.kind is EndpointKind.MATERIAL_INFORMATION:
        return _material(row, endpoint.keys)
    if endpoint.kind is EndpointKind.MONTHLY_REVENUE:
        return _revenue(row, endpoint)
    return _basics(row, endpoint.keys)


def check_payload(endpoint: Endpoint, payload: object) -> SchemaResult:
    """The decoded JSON of one response, checked and mapped."""
    if not isinstance(payload, list):
        return _unavailable(Reason.NOT_AN_ARRAY, "the response is JSON but not an array")
    if not payload:
        return SchemaResult(status=ReadStatus.EMPTY)

    required = endpoint.required
    records: list[Record] = []
    for index, row in enumerate(payload, start=1):
        if not isinstance(row, dict):
            return _unavailable(Reason.SCHEMA_MISMATCH, f"row {index} is not an object")
        missing = tuple(key for key in required if key not in row)
        if missing:
            unexpected = tuple(sorted(key for key in row if key not in endpoint.known))
            names = ", ".join(repr(k) for k in missing)
            detail = f"row {index} has no {names}"
            if unexpected:
                detail += "; keys not seen before: " + ", ".join(repr(k) for k in unexpected)
            return _unavailable(Reason.SCHEMA_MISMATCH, detail, missing_keys=missing, unexpected_keys=unexpected)
        not_text = next((key for key in required if not isinstance(row[key], str)), None)
        if not_text is not None:
            return _unavailable(Reason.SCHEMA_MISMATCH, f"row {index}: {not_text!r} is not a string")
        try:
            records.append(_record(endpoint, row))
        except _Unreadable as unreadable:
            return _unavailable(Reason.VALUE_UNREADABLE, f"row {index}: {unreadable.key!r} does not read")
    return SchemaResult(status=ReadStatus.OK, records=tuple(records))

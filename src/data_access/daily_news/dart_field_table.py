"""A DART card's excerpt from the filing's own field table (2027-01-02).

WHY. A DART card's quote is the machine translation cut to sentences,
and a field table seldom has a sentence end, so most DART cards showed
no excerpt at all. Since the evidence rule (2027-01-01) a High story
needs evidence on its card, and those filings have it: the table the
headline was built from. This module shows the rows behind the headline
exactly as filed:

    계약금액(원) · Contract amount (KRW): 233,916,415,040
    매출액대비(%) · Share of recent revenue (%): 6.3
    계약상대 · Counterparty: The Boeing Company
    계약기간 시작일 · Contract period, start: 2028-01-01
    계약기간 종료일 · Contract period, end: 2033-12-31

WHAT IS OURS AND WHAT IS THE FILING'S. The Korean label is printed as
the filing prints it (a results-table cell is labelled by its row and
its column headers, each as printed). The English after it is a
reviewed rendering of that fixed statutory label (FIELD_LABELS_EN
below), the same discipline as dart_structured_fields' AMOUNT_LABELS.
The value is the filing's own characters: digits, grouping, decimals
and dates as printed, a counterparty as filed (never translated). A
field the filer withheld is shown as its filed "-", marked withheld,
because a headline that says "contract value withheld" rests on it.
Where a figure was filed in a larger unit than won, the unit is shown
as filed and the won value behind the headline follows under "Eeva's
calculation" (R3, G-H2).

THE CHECK. field_table_excerpt() builds the rows from the parsed facts,
then re-reads each one in THAT filing's text: the label where the
filing prints it and the value as the very next cell after the label
(or, for the results table, the cell the column contract names). Every
figure the headline carries must have its row. If any row cannot be
found where it should be, there is no excerpt at all: fail closed,
never a partial table. Templates with no reviewed row spec here (the
buyback forms, the event-field templates) have no excerpt.

Pure: no I/O."""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from src.data_access.daily_news import dart_structured_fields as D
from src.logic.evidence_labels import COMPUTED_FIGURE_LABEL

#: The materiality reason a story carries when its field note is a
#: checked field-table excerpt: the evidence the High rule accepts.
FIELD_TABLE_EVIDENCE_REASON = "filing_evidence:field_table"


@dataclass(frozen=True)
class FieldRow:
    """One row of the excerpt. `label_ko` and `value` are the filing's;
    `label_en` is the reviewed rendering; `unit` is the filed unit's
    Korean as printed (None when the label carries it); `calculation`
    is ours, labelled as such."""

    label_ko: str
    label_en: str
    value: str
    unit: str | None = None
    calculation: str | None = None


#: Reviewed English for each statutory label this module shows, keyed
#: by the label with its spaces removed, so the KOSPI and KOSDAQ
#: spellings ("매출액대비(%)", "매출액 대비(%)") share one entry.
FIELD_LABELS_EN: dict[str, str] = {
    "계약금액(원)": "Contract amount (KRW)",
    "계약금액총액(원)": "Total contract amount (KRW)",
    "매출액대비(%)": "Share of recent revenue (%)",
    "계약상대": "Counterparty",
    "계약상대방": "Counterparty",
    "계약기간시작일": "Contract period, start",
    "계약기간종료일": "Contract period, end",
    "투자금액(원)": "Investment amount (KRW)",
    "자기자본대비(%)": "Share of equity (%)",
    "배당금총액(원)": "Total dividend (KRW)",
    "1주당배당금(원)보통주식": "Dividend per share, common (KRW)",
    "시가배당률(%)보통주식": "Market dividend yield, common (%)",
    "배당기준일": "Record date",
    "손실발생금액(원)": "Loss amount (KRW)",
    "손실누계잔액(원)": "Cumulative loss (KRW)",
    "매출액당해실적": "Revenue, this period",
    "영업이익당해실적": "Operating profit, this period",
    "매출액전년동기대비증감율(%)": "Revenue, change on the same period a year earlier (%)",
    "매출액전년동기대비증감률(%)": "Revenue, change on the same period a year earlier (%)",
    "영업이익전년동기대비증감율(%)": "Operating profit, change on the same period a year earlier (%)",
    "영업이익전년동기대비증감률(%)": "Operating profit, change on the same period a year earlier (%)",
}


def english_label(label_ko: str) -> str | None:
    return FIELD_LABELS_EN.get("".join(label_ko.split()))


@dataclass(frozen=True)
class _RowSpec:
    #: Which value: a key of _VALUE_GETTERS.
    field: str
    #: Spellings of the label, longest first; each a tuple of parts the
    #: filing prints in order, with the value straight after the last.
    labels: tuple[tuple[str, ...], ...]
    #: Whether the headline rests on this value: a required row that is
    #: missing or fails its check means no excerpt.
    required: bool = True
    #: Text the filing prints between the label and the value.
    skip: tuple[str, ...] = ()


#: The value a withheld field is compared to: the filed cell must be
#: one DART's withheld markers (dart_structured_fields decides which),
#: and is shown as filed — it is what "an undisclosed counterparty" or
#: "contract value withheld" in the headline rests on.
WITHHELD = object()


def _amount(facts):
    if facts.amount_filed is not None:
        return facts.amount_filed.number
    return WITHHELD if "amount" in facts.withheld else None


def _ratio(facts):
    if facts.ratio_percent is not None:
        return str(facts.ratio_percent)
    return WITHHELD if "ratio" in facts.withheld else None


def _counterparty(facts):
    if "counterparty" in facts.withheld:
        return WITHHELD
    return facts.counterparty or None


def _per_share(facts) -> str | None:
    return f"{facts.per_share_won:,}" if facts.per_share_won is not None else None


_VALUE_GETTERS = {
    "amount": _amount,
    "ratio": _ratio,
    "counterparty": _counterparty,
    "start_date": lambda facts: facts.start_date,
    "end_date": lambda facts: facts.end_date,
    "per_share": _per_share,
    "record_date": lambda facts: facts.record_date,
}

_SUPPLY_CONTRACT_ROWS: tuple[_RowSpec, ...] = (
    _RowSpec("amount", (("계약금액 총액(원)",), ("계약금액(원)",))),
    _RowSpec("ratio", (("매출액 대비(%)",), ("매출액대비(%)",))),
    _RowSpec("counterparty", (("계약상대방",), ("계약상대",))),
    _RowSpec("start_date", (("계약기간", "시작일"),), required=False),
    _RowSpec("end_date", (("계약기간", "종료일"),), required=False),
)
_ROW_SPECS: dict[str, tuple[_RowSpec, ...]] = {
    D.SUPPLY_CONTRACT: _SUPPLY_CONTRACT_ROWS,
    D.FACILITY_INVESTMENT: (
        _RowSpec("amount", (("투자금액(원)",),)),
        _RowSpec("ratio", (("자기자본대비(%)",),)),
    ),
    # In the order the form prints them (3. per share, 4. yield,
    # 5. total, 6. record date): each label is looked for after the last.
    D.CASH_DIVIDEND: (
        _RowSpec("per_share", (("1주당 배당금(원)", "보통주식"), ("1주당배당금(원)", "보통주식"))),
        _RowSpec("ratio", (("시가배당률(%)", "보통주식"),)),
        _RowSpec("amount", (("배당금총액(원)",),)),
        _RowSpec("record_date", (("배당기준일",),), required=False),
    ),
    D.DERIVATIVES_LOSS: (
        _RowSpec("amount", (("손실발생금액(원)",), ("손실누계잔액(원)",)), skip=("(기신고분 제외)",)),
        _RowSpec("ratio", (("자기자본대비(%)",),)),
    ),
}

#: How far apart the parts of one label may sit: "계약기간 시작일", or
#: "계약기간 시작일 2028-01-01 종료일" for the end date.
_MAX_PART_GAP = 32


def _normalise(text: str | None) -> str:
    return " ".join((text or "").split())


def _find_label(text: str, parts: tuple[str, ...], start: int = 0) -> tuple[int, int] | None:
    """(where the label starts, the offset just after it), or None. The
    first part is taken where the filing first prints it at or after
    `start`; each further part must follow within _MAX_PART_GAP
    characters."""
    begin = text.find(parts[0], start)
    if begin < 0:
        return None
    end = begin + len(parts[0])
    for part in parts[1:]:
        at = text.find(part, end)
        if at < 0 or at - end > _MAX_PART_GAP:
            return None
        end = at + len(part)
    return begin, end


def _first_label(text: str, spellings: tuple[tuple[str, ...], ...], start: int):
    """The spelling the filing prints first at or after `start` (the
    longer on a tie, so "계약상대방" is not read as "계약상대"), as
    (parts, begin, end); None when none is printed."""
    found = [
        (hit[0], -len(" ".join(parts)), parts, hit[1])
        for parts in spellings
        if (hit := _find_label(text, parts, start)) is not None
    ]
    if not found:
        return None
    begin, _, parts, end = min(found)
    return parts, begin, end


#: Fields whose value is a figure: the filed cell is compared to the
#: parsed value as a number, and shown as printed ("1,813.83").
_NUMERIC_FIELDS = frozenset({"amount", "ratio", "per_share"})
#: Where a counterparty cell ends: its own sub-fields (" - 회사와의
#: 관계", " - 최근 매출액(원)") or the next numbered section.
_CELL_END_RE = re.compile(r"\s-\s|\s\d{1,2}\.\s")


def _as_number(token: str):
    try:
        return Decimal(token.replace(",", ""))
    except InvalidOperation:
        return None


def _filed_cell(text: str, offset: int, field: str, parsed: str, skip: tuple[str, ...]) -> str | None:
    """The cell the filing prints straight after a label (only
    whitespace and the allowed `skip` text between), as printed, when
    it is the value the parser read; else None.

    A figure is the next token, equal to the parsed value as a number
    (the filing's "1,813.83" is the parser's 1813.83). A counterparty
    runs to its first sub-field or the next section and must equal the
    parsed name, or differ from it only by a Korean legal form ((주),
    주식회사, ㈜), which the parser drops. A date is the next token,
    character for character."""
    rest = text[offset:].lstrip()
    for token in skip:
        if rest.startswith(token):
            rest = rest[len(token):].lstrip()
    if not rest:
        return None
    if field == "counterparty":
        end = _CELL_END_RE.search(rest)
        cell = (rest[:end.start()] if end else rest).strip()
        if parsed is WITHHELD:
            withheld = cell in D._WITHHELD_VALUES or D.counterparty_is_withheld(cell)
            return cell if cell and withheld else None
        if cell == parsed or D._korean_legal_name_key(cell) == D._korean_legal_name_key(parsed):
            return cell
        return None
    cell = rest.split(" ", 1)[0]
    if parsed is WITHHELD:
        return cell if cell in D._WITHHELD_VALUES else None
    if field in _NUMERIC_FIELDS:
        filed, value = _as_number(cell), _as_number(parsed)
        return cell if filed is not None and filed == value else None
    return cell if cell == parsed else None


def _label_rows(facts, text: str) -> list[FieldRow] | None:
    """The rows in the order the form prints them. Each label is looked
    for from where the previous row's label began, so a label word in
    the notes below the table ("나. 계약상대방은 …") is never taken for
    the table's own cell."""
    rows: list[FieldRow] = []
    cursor = 0
    for spec in _ROW_SPECS[facts.template]:
        value = _VALUE_GETTERS[spec.field](facts)
        if value is None:
            if spec.required and spec.field in _headline_fields(facts):
                return None
            continue
        found = _first_label(text, spec.labels, cursor)
        if found is None:
            return None
        parts, begin, offset = found
        cell = _filed_cell(text, offset, spec.field, value, spec.skip)
        if cell is None:
            return None
        label_ko = " ".join(parts)
        label_en = english_label(label_ko)
        if label_en is None:
            return None
        rows.append(FieldRow(label_ko, label_en, cell))
        cursor = begin
    return rows


def _headline_fields(facts) -> set[str]:
    """The value fields a structured headline puts figures from, so a
    headline figure is never left without its row."""
    fields = set()
    if facts.amount_won is not None:
        fields.add("amount")
    if facts.ratio_percent is not None:
        fields.add("ratio")
    if facts.per_share_won is not None:
        fields.add("per_share")
    if _counterparty(facts) is not None:
        fields.add("counterparty")
    return fields


# --- the provisional-results table ----------------------------------------

_RESULTS_ROWS = (("매출액", "amount", "ratio"), ("영업이익", "operating", "operating_yoy"))
_YOY_HEADER = "전년동기대비"
_YOY_CHANGE_LABELS = ("증감율(%)", "증감률(%)")
_UNIT_RE = re.compile(r"단위\s*:\s*(조원|억원|백만원|천원|원)")
#: The column contract dart_structured_fields reads the table by:
#: this | prior | QoQ% | flag | year-ago | YoY% | flag.
_ROW_SHAPE = (True, True, True, False, True, True, False)
_YOY_COLUMN = 5
_NUMBER_RE = re.compile(r"^-?\d[\d,]*(?:\.\d+)?$")


def _results_rows(facts, text: str) -> list[FieldRow] | None:
    heading = text.find("실적내용")
    if heading < 0:
        return None
    unit = _UNIT_RE.search(text, heading)
    if unit is None or unit.group(1) != facts.amount_filed.unit:
        return None
    unit_label = unit.group(0)
    header_text = text[unit.end():]
    change_label = next((label for label in _YOY_CHANGE_LABELS if label in header_text), None)

    values = {
        "amount": facts.amount_filed.number,
        "ratio": str(facts.ratio_percent) if facts.ratio_percent is not None else None,
        "operating": facts.operating_profit_filed.number if facts.operating_profit_filed else None,
        "operating_yoy": str(facts.operating_profit_yoy) if facts.operating_profit_yoy is not None else None,
    }
    won = {"amount": facts.amount_won, "operating": facts.operating_profit_won}
    rows: list[FieldRow] = []
    search_from = unit.end()
    for row_label, cell_key, yoy_key in _RESULTS_ROWS:
        if values[cell_key] is None:
            continue
        row = text.find(row_label, search_from)
        marker = text.find(D._RESULTS_THIS_PERIOD, row) if row >= 0 else -1
        if row < 0 or marker < 0 or marker - (row + len(row_label)) > _MAX_PART_GAP:
            return None
        cells = text[marker + len(D._RESULTS_THIS_PERIOD):].split()[:len(_ROW_SHAPE)]
        if not cells or _as_number(cells[0]) is None or _as_number(cells[0]) != _as_number(values[cell_key]):
            return None
        label_ko = f"{row_label} {D._RESULTS_THIS_PERIOD}"
        calculation = None
        if facts.amount_filed.unit != D.WON_UNIT and won[cell_key] is not None:
            calculation = f"{COMPUTED_FIGURE_LABEL}: {D.exact_won(won[cell_key])}"
        rows.append(FieldRow(label_ko, english_label(label_ko), cells[0], unit=unit_label, calculation=calculation))
        if values[yoy_key] is not None:
            shape = tuple(bool(_NUMBER_RE.match(cell)) for cell in cells)
            if (
                shape != _ROW_SHAPE or change_label is None
                or _as_number(cells[_YOY_COLUMN]) != _as_number(values[yoy_key])
            ):
                return None
            yoy_label = f"{row_label} {_YOY_HEADER} {change_label}"
            if _YOY_HEADER not in header_text or english_label(yoy_label) is None:
                return None
            rows.append(FieldRow(yoy_label, english_label(yoy_label), cells[_YOY_COLUMN]))
        search_from = marker
    return rows


# --- the excerpt ---------------------------------------------------------

def field_table_rows(facts, original: str | None) -> tuple[FieldRow, ...] | None:
    """The checked rows behind `facts`' headline, read again in the
    filing's own text `original` (the Korean excerpt the facts were
    parsed from). None when the template has no reviewed row spec, when
    any row is not where the filing prints it, or when a headline figure
    would be left without its row."""
    if facts is None:
        return None
    text = _normalise(original)
    if not text or D.is_amendment_body(text):
        return None
    if facts.template == D.PROVISIONAL_RESULTS:
        if facts.amount_filed is None:
            return None
        rows = _results_rows(facts, text)
    elif facts.template in _ROW_SPECS:
        rows = _label_rows(facts, text)
    else:
        return None
    if not rows:
        return None
    # Belt and braces: every value shown is a run of the filing's own
    # characters, whatever the readers above decided.
    if any(row.value not in text for row in rows):
        return None
    return tuple(rows)


def render_rows(rows: tuple[FieldRow, ...]) -> str:
    """One line per row, as stored in EditorialStory.field_note and
    shown under "From the filing's field table"."""
    lines = []
    for row in rows:
        unit = ""
        if row.unit:
            unit_en = D.FILED_UNIT_LABELS.get(row.unit.split(":")[-1].strip())
            unit = f" ({row.unit}{', ' + unit_en if unit_en else ''})"
        withheld = " (withheld)" if row.value in D._WITHHELD_VALUES else ""
        lines.append(f"{row.label_ko} · {row.label_en}: {row.value}{unit}{withheld}")
        if row.calculation:
            lines.append(row.calculation)
    return "\n".join(lines)


def field_table_excerpt(facts, original: str | None) -> str | None:
    """The checked field-table excerpt for a card, or None."""
    rows = field_table_rows(facts, original)
    return render_rows(rows) if rows else None

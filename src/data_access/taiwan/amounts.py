"""Amounts in TWSE/TPEx items: the figure as filed, plus its unit.

A `FiledAmount` keeps the number's own characters (grouping, decimals,
sign), the unit and the currency word exactly as the filing wrote them,
and the filing's own 約 ("approximately"). Nothing in it is scaled or
rounded. Any conversion is a separate `ComputedAmount`, labelled with
`COMPUTED_FIGURE_LABEL` ("Eeva's calculation"), as DART's field note
does for 억원 figures.

Units read (the multiplier is to one 元 of the stated currency):

    元 1 · 千元 / 仟元 1,000 · 萬元 10,000 · 百萬元 1,000,000 · 億元 100,000,000

仟 is the formal form of 千; both appear in the 2027-01-02 samples, as
does 百萬元 in table labels such as `營業收入（百萬元）`. Any other unit
(兆元, 萬美元, a Chinese-numeral amount) is not read: it returns None
rather than a figure with a guessed scale.

Monthly revenue has no unit anywhere in the OpenAPI data. It is NT$
thousand: TSMC's row for November 2026 gives 去年當月營收 343613802 and
去年累計營收 3474050704, which match TSMC's own NT$343.61 billion and
NT$3,474.05 billion for November 2025 (design/research/taiwan-coverage.md,
section 5, and https://pr.tsmc.com/english/news/3275). That unit is a
convention of the dataset, not a filed word, so a revenue amount says
so (`unit_source="dataset_convention"`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Literal

from src.logic.evidence_labels import COMPUTED_FIGURE_LABEL

UNIT_MULTIPLIERS: dict[str, int] = {
    "元": 1,
    "千元": 1_000,
    "仟元": 1_000,
    "萬元": 10_000,
    "百萬元": 1_000_000,
    "億元": 100_000_000,
}

#: Currency words as filed, and which currency each names.
CURRENCY_WORDS: dict[str, str] = {
    "新台幣": "TWD",
    "新臺幣": "TWD",
    "台幣": "TWD",
    "臺幣": "TWD",
    "NT$": "TWD",
    "日幣": "JPY",
    "日圓": "JPY",
    "美金": "USD",
    "美元": "USD",
    "USD": "USD",
    "人民幣": "CNY",
}

#: The unit of every amount in the monthly-revenue tables (t187ap05_L,
#: mopsfin_t187ap05_O), which the data itself does not state. See the
#: module docstring for how it was established.
MONTHLY_REVENUE_UNIT = "仟元"
MONTHLY_REVENUE_CURRENCY = "TWD"
MONTHLY_REVENUE_UNIT_BASIS = (
    "Not stated in the data. NT$ thousand, established by matching TSMC's November 2025 "
    "figures in the table against TSMC's own report (design/research/taiwan-coverage.md, section 5)."
)

_NUMBER = r"-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_NUMBER_RE = re.compile(_NUMBER)
_UNITS_LONGEST_FIRST = sorted(UNIT_MULTIPLIERS, key=len, reverse=True)
_CURRENCIES_LONGEST_FIRST = sorted(CURRENCY_WORDS, key=len, reverse=True)
_UNIT_ALT = "|".join(re.escape(u) for u in _UNITS_LONGEST_FIRST)
_CURRENCY_ALT = "|".join(re.escape(c) for c in _CURRENCIES_LONGEST_FIRST)

# 約 may stand before or after the currency word: 約新台幣11.53億元,
# 新台幣約391,625仟元. The number must not continue a longer number, and
# the unit must follow the number directly, so 11億美元 (億 + 美元) and
# 1,000兆元 are not read.
_AMOUNT_IN_TEXT = re.compile(
    rf"(?P<approx1>約)?\s*(?P<currency>{_CURRENCY_ALT})?\s*(?P<approx2>約)?\s*"
    rf"(?<![\d,.])(?P<number>{_NUMBER})\s*(?P<unit>{_UNIT_ALT})"
)
_UNIT_IN_LABEL = re.compile(r"[（(]\s*([^（）()]*?元)\s*[）)]")


@dataclass(frozen=True)
class FiledAmount:
    """An amount exactly as filed. `currency` is the filed word (e.g.
    "新台幣"), or None where the filing states none; it is never filled
    in. `span` is where the amount stands in the text it was found in."""

    number: str
    unit: str
    approximate: bool = False
    currency: str | None = None
    unit_source: Literal["filed", "dataset_convention"] = "filed"
    span: tuple[int, int] | None = None

    @property
    def value(self) -> Decimal:
        """The filed number, in the filed unit."""
        return Decimal(self.number.replace(",", ""))

    @property
    def currency_code(self) -> str | None:
        """The currency the filed word names; None where none was filed."""
        return CURRENCY_WORDS.get(self.currency) if self.currency else None


@dataclass(frozen=True)
class ComputedAmount:
    """A figure Eeva derived from a filed amount. Never shown without
    its label and the filed amount beside it."""

    value: Decimal
    unit: str
    currency_code: str | None
    approximate: bool
    filed: FiledAmount
    label: str = COMPUTED_FIGURE_LABEL


def _valid_number(text: str) -> bool:
    if _NUMBER_RE.fullmatch(text) is None:
        return False
    try:
        Decimal(text.replace(",", ""))
    except InvalidOperation:
        return False
    return True


def filed_amount(number: str | None, unit: str | None, *, currency: str | None = None,
                 approximate: bool = False) -> FiledAmount | None:
    """An amount whose number and unit were filed in separate places
    (a value under a label such as `價值(仟元)`). None for a number that
    is not a plain figure or a unit not in `UNIT_MULTIPLIERS`."""
    if number is None or unit is None:
        return None
    number, unit = number.strip(), unit.strip()
    if unit not in UNIT_MULTIPLIERS or not _valid_number(number):
        return None
    if currency is not None and currency not in CURRENCY_WORDS:
        return None
    return FiledAmount(number=number, unit=unit, approximate=approximate, currency=currency)


def parse_filed_amount(text: str | None) -> FiledAmount | None:
    """One amount that is the whole of `text`, such as `約新台幣11.53億元`
    or `新台幣1,523,602仟元`. None otherwise."""
    if text is None:
        return None
    stripped = text.strip()
    match = _AMOUNT_IN_TEXT.fullmatch(stripped)
    if match is None:
        return None
    return _from_match(match, offset=text.find(stripped))


def find_filed_amounts(text: str | None) -> tuple[FiledAmount, ...]:
    """Every amount with a readable unit in `text`, in order, each with
    its span. A number with no unit, or with a unit outside the table,
    is not an amount here and is left out."""
    if not text:
        return ()
    return tuple(_from_match(m, offset=0) for m in _AMOUNT_IN_TEXT.finditer(text))


def _from_match(match: re.Match[str], *, offset: int) -> FiledAmount:
    start = min(i for i in (match.start("approx1"), match.start("currency"),
                            match.start("approx2"), match.start("number")) if i >= 0)
    return FiledAmount(
        number=match.group("number"),
        unit=match.group("unit"),
        approximate=bool(match.group("approx1") or match.group("approx2")),
        currency=match.group("currency"),
        span=(offset + start, offset + match.end()),
    )


def unit_from_label(label: str | None) -> str | None:
    """The unit a field label states in brackets, e.g. `價值(仟元)` ->
    `仟元`. None if the label states none, more than one, or one outside
    the table."""
    if not label:
        return None
    units = _UNIT_IN_LABEL.findall(label)
    if len(units) != 1 or units[0] not in UNIT_MULTIPLIERS:
        return None
    return units[0]


def monthly_revenue_amount(number: str | None) -> FiledAmount | None:
    """A monthly-revenue table value, with the dataset's unit (NT$
    thousand) marked as a convention rather than a filed word."""
    if number is None or not _valid_number(number.strip()):
        return None
    return FiledAmount(number=number.strip(), unit=MONTHLY_REVENUE_UNIT, currency=None,
                       unit_source="dataset_convention")


def in_unit(amount: FiledAmount | None, unit: str) -> ComputedAmount | None:
    """The filed amount restated in another unit of the same currency,
    exactly (no rounding), labelled as Eeva's calculation. None for an
    unknown target unit."""
    if amount is None or unit not in UNIT_MULTIPLIERS or amount.unit not in UNIT_MULTIPLIERS:
        return None
    value = amount.value * UNIT_MULTIPLIERS[amount.unit] / Decimal(UNIT_MULTIPLIERS[unit])
    if amount.unit_source == "dataset_convention":
        currency = MONTHLY_REVENUE_CURRENCY
    else:
        currency = amount.currency_code
    return ComputedAmount(value=value, unit=unit, currency_code=currency,
                          approximate=amount.approximate, filed=amount)

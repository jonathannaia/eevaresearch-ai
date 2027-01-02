"""Amendment markers on a material-information item.

TWSE's rule (Article 3) requires a later material change to be filed
"pursuant to the same provisions that governed reporting of the
original" (design/research/taiwan-coverage.md, section 2.6). The
2027-01-02 samples show three ways an item says it amends another:

- its subject (主旨) says 補充 (supplement) or 更正 (correction):
  `…公告簽訂建廠工程案(補充)`, `(補充9/23)代重要子公司…`,
  `公告補充本公司114年度股東會年報部分內容`;
- a template field names the earlier filing's date. The field's number
  differs by template (30 in the asset template, 21 in the contract
  template), so it is found by its label: 前已就同一件事件發布重大訊息日期;
- a change notice gives 原公告申報日期 and 簡述原公告申報內容 (2540's
  bond-trustee change).

Any 補充 or 更正 in the subject flags the item. That can flag an item
that is not an amendment (a word such as 補充保費); it never lets an
amendment pass as a new event, which is the direction that matters.
A reference the item states but we cannot read (the "9/23" in
"(補充9/23)" has no year) is kept as filed with no date, never dated by
guessing the year.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from src.data_access.taiwan.dates import find_filed_dates
from src.data_access.taiwan.description_template import DescriptionTemplate, TemplateField

SUPPLEMENT_WORD = "補充"
CORRECTION_WORD = "更正"

#: Labels of fields that name the earlier filing this one follows.
EARLIER_FILING_DATE_LABELS = ("前已就同一件事件發布重大訊息日期", "原公告申報日期")
EARLIER_FILING_SUMMARY_LABEL = "簡述原公告申報內容"

# A bracketed marker keeps its whole bracket, e.g. "(補充9/23)".
_BRACKETED_MARKER = re.compile(r"[(（][^()（）]*(?:補充|更正)[^()（）]*[)）]")
_BARE_MARKER = re.compile(r"補充|更正")


@dataclass(frozen=True)
class AmendmentMarkers:
    is_supplement: bool = False
    is_correction: bool = False
    #: The markers exactly as they stand in the subject.
    subject_markers: tuple[str, ...] = ()
    #: The field naming the earlier filing, as filed.
    earlier_filing_field: TemplateField | None = None
    earlier_filing_dates: tuple[date, ...] = ()
    #: The item names an earlier filing that we could not date.
    earlier_filing_unreadable: bool = False
    earlier_filing_summary: str | None = None

    @property
    def is_amendment(self) -> bool:
        return (
            self.is_supplement
            or self.is_correction
            or bool(self.earlier_filing_dates)
            or self.earlier_filing_unreadable
        )


def _subject_markers(subject: str) -> tuple[str, ...]:
    markers = [m.group() for m in _BRACKETED_MARKER.finditer(subject)]
    remainder = _BRACKETED_MARKER.sub("", subject)
    markers.extend(m.group() for m in _BARE_MARKER.finditer(remainder))
    return tuple(markers)


def _earlier_filing_field(template: DescriptionTemplate | None) -> TemplateField | None:
    if template is None:
        return None
    hits = [f for label in EARLIER_FILING_DATE_LABELS if (f := template.field_labelled(label))]
    return hits[0] if len(hits) == 1 else None


def amendment_markers(subject: str | None, template: DescriptionTemplate | None) -> AmendmentMarkers:
    """What an item says about amending an earlier one, from its subject
    (as filed) and its parsed 說明."""
    subject = subject or ""
    markers = _subject_markers(subject)
    is_supplement = any(SUPPLEMENT_WORD in m for m in markers)
    is_correction = any(CORRECTION_WORD in m for m in markers)

    dates: tuple[date, ...] = ()
    unreadable = False
    reference = _earlier_filing_field(template)
    if reference is not None and not reference.is_not_applicable:
        found = find_filed_dates(reference.value)
        if found:
            dates = found
        else:
            unreadable = True
    # A bracketed subject marker that carries more than the word itself
    # ("(補充9/23)") refers to something we cannot date on its own.
    bracketed_references = [
        m for m in markers
        if m[:1] in "(（" and m[1:-1] not in (SUPPLEMENT_WORD, CORRECTION_WORD)
    ]
    if bracketed_references and not dates:
        unreadable = True

    summary = template.field_labelled(EARLIER_FILING_SUMMARY_LABEL) if template else None
    return AmendmentMarkers(
        is_supplement=is_supplement,
        is_correction=is_correction,
        subject_markers=markers,
        earlier_filing_field=reference if reference is not None and not reference.is_not_applicable else None,
        earlier_filing_dates=dates,
        earlier_filing_unreadable=unreadable,
        earlier_filing_summary=summary.value if summary is not None else None,
    )

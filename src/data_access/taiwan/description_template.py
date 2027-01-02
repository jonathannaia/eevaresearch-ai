"""The numbered template of a material-information 說明 (description).

MOPS items are filled-in forms: each field is a line starting
`N.label:` followed by the value, for example (Chipbond, 6147)

    1.標的物之名稱及性質（如坐落台中市北區ＸＸ段ＸＸ小段土地）:機器設備
    2.事實發生日:115/6/2~115/12/31

Labels can wrap over several lines, and values can hold their own
numbered lists (4804's field 10 holds "1.董事長…" and "2.新任董事長…").
Some templates end with footnotes (註二、…) that belong to the form,
not to the last field.

How the parser decides, failing closed:

- A line starting `N.` (not `N.5`, a decimal) is a candidate. A
  candidate numbered higher than the last field starts a field; gaps
  are allowed and listed in `missing`.
- A candidate `1.` after field 1 has been read starts a list inside the
  current field's value; its `2.`, `3.`… continue that list.
- Anything else means the numbering cannot be read with certainty, and
  the whole template is refused with no fields at all:
  `out_of_order` for a number that goes backwards (fields 1, 3, 2; or a
  list `1.` before field 1 exists), `ambiguous_numbering` when a list
  item's number could equally be the next field's.
- The label ends at the first ASCII colon outside brackets. A field
  whose label has no such colon, or whose label would run into a
  bracketed sub-item such as `(1)`, is listed in `unreadable` and gets
  no value, rather than a split in the wrong place.

Values and labels are slices of the text passed in (pass `as_filed`
text); `value_span` says where the value stands, so a quote can be
checked against it. Nothing is rephrased or trimmed inside.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field as dataclass_field
from typing import Literal

from src.data_access.taiwan.text_matching import matching_form

_FIELD_CANDIDATE = re.compile(r"[ \t\u3000]*(\d{1,2})[.．](?!\d)")
_FOOTNOTE = re.compile(r"[ \t\u3000]*註[一二三四五六七八九十\d]+[、：:]")
_SUB_ITEM_LINE = re.compile(r"\n[ \t\u3000]*[（(]\s*\d{1,2}\s*[)）]")
_LABEL_LINE_BREAKS = re.compile(r"[ \t\u3000]*\r?\n[ \t\u3000]*")
_OPEN = "(（"
_CLOSE = ")）"

#: Values a form prints for "nothing to report", compared without a
#: trailing full stop.
NOT_APPLICABLE_VALUES = frozenset({"不適用", "無", "NA", "N/A", "-", "否或不適用"})

Status = Literal["ok", "no_fields", "out_of_order", "ambiguous_numbering"]


@dataclass(frozen=True)
class TemplateField:
    number: int
    label_as_filed: str
    value: str
    value_span: tuple[int, int]

    @property
    def label(self) -> str:
        """The label with the form's line wraps removed, for lookup."""
        return _LABEL_LINE_BREAKS.sub("", self.label_as_filed).strip()

    @property
    def is_not_applicable(self) -> bool:
        return is_not_applicable(self.value)


@dataclass(frozen=True)
class DescriptionTemplate:
    status: Status
    fields: tuple[TemplateField, ...] = ()
    missing: tuple[int, ...] = ()
    unreadable: tuple[int, ...] = ()
    preamble: str | None = None
    footnotes: str | None = None
    _by_number: dict[int, TemplateField] = dataclass_field(default_factory=dict, repr=False, compare=False)

    @property
    def complete(self) -> bool:
        """Every field from 1 to the last was read."""
        return self.status == "ok" and bool(self.fields) and not self.missing and not self.unreadable

    def field(self, number: int) -> TemplateField | None:
        return self._by_number.get(number)

    def field_labelled(self, fragment: str) -> TemplateField | None:
        """The one field whose label contains `fragment` (compared in
        matching form). None if no field or more than one matches."""
        wanted = matching_form(fragment)
        if not wanted:
            return None
        hits = [f for f in self.fields if wanted in (matching_form(f.label) or "")]
        return hits[0] if len(hits) == 1 else None


def is_not_applicable(value: str | None) -> bool:
    if value is None:
        return False
    return value.strip().rstrip("。.").strip() in NOT_APPLICABLE_VALUES


@dataclass(frozen=True)
class _Candidate:
    line_start: int
    number: int
    after_number: int


def _lines(text: str) -> list[int]:
    """Start offsets of every line."""
    starts = [0]
    for match in re.finditer(r"\n", text):
        if match.end() < len(text):
            starts.append(match.end())
    return starts


def _choose_field_starts(candidates: list[_Candidate]) -> tuple[Status, list[_Candidate]]:
    fields: list[_Candidate] = []
    last_field = 0
    seen_first = False
    list_last: int | None = None
    for cand in candidates:
        n = cand.number
        if list_last is not None and n == list_last + 1:
            if n > last_field:
                return "ambiguous_numbering", []
            list_last = n
            continue
        if n > last_field:
            fields.append(cand)
            last_field = n
            seen_first = seen_first or n == 1
            list_last = None
            continue
        if n == 1 and seen_first:
            list_last = 1
            continue
        return "out_of_order", []
    return ("ok" if fields else "no_fields"), fields


def _label_end(segment: str) -> int | None:
    """Index of the colon ending the label, or None if it cannot be read."""
    depth = 0
    for index, char in enumerate(segment):
        if char in _OPEN:
            depth += 1
        elif char in _CLOSE:
            depth -= 1
            if depth < 0:
                return None
        elif char in ":：" and depth == 0:
            if _SUB_ITEM_LINE.search(segment[:index]):
                return None
            return index
    return None


def parse_description(text: str | None) -> DescriptionTemplate:
    """The numbered fields of a 說明, or a refusal status with none."""
    if not text or not text.strip():
        return DescriptionTemplate(status="no_fields")
    line_starts = _lines(text)
    candidates = []
    for start in line_starts:
        match = _FIELD_CANDIDATE.match(text, start)
        if match is not None:
            candidates.append(_Candidate(start, int(match.group(1)), match.end()))
    status, starts = _choose_field_starts(candidates)
    if status != "ok":
        return DescriptionTemplate(status=status)

    last_candidate_line = candidates[-1].line_start
    footnote_at = next(
        (s for s in line_starts if s > last_candidate_line and _FOOTNOTE.match(text, s)),
        None,
    )
    body_end = footnote_at if footnote_at is not None else len(text)

    fields: list[TemplateField] = []
    unreadable: list[int] = []
    for position, cand in enumerate(starts):
        end = starts[position + 1].line_start if position + 1 < len(starts) else body_end
        segment = text[cand.after_number:end]
        colon = _label_end(segment)
        if colon is None:
            unreadable.append(cand.number)
            continue
        raw_value = segment[colon + 1:]
        lead = len(raw_value) - len(raw_value.lstrip())
        value = raw_value.strip()
        value_start = cand.after_number + colon + 1 + lead
        fields.append(TemplateField(
            number=cand.number,
            label_as_filed=segment[:colon],
            value=value,
            value_span=(value_start, value_start + len(value)),
        ))

    numbers = [c.number for c in starts]
    missing = tuple(n for n in range(1, numbers[-1] + 1) if n not in numbers)
    preamble = text[:starts[0].line_start].strip() or None
    footnotes = text[footnote_at:].strip() if footnote_at is not None else None
    return DescriptionTemplate(
        status="ok",
        fields=tuple(fields),
        missing=missing,
        unreadable=tuple(unreadable),
        preamble=preamble,
        footnotes=footnotes,
        _by_number={f.number: f for f in fields},
    )

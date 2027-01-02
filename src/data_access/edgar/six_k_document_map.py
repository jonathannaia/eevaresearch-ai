"""Form 6-K document map (design/research/fpi-coverage.md §1.3 and §8, PR F1).

A 6-K is a wrapper: it has no item numbers, and what the filer reports
sits either in exhibits (EX-99, EX-99.1 …) or in the body of the 6-K
document itself, between its cover page and its signature block. This
module finds that content and cuts it into announcements. It classifies
nothing, tiers nothing and writes no headline: that is F2–F4.

Pure functions only. No network, no storage, no clock. The fetch step
that feeds these functions lives in `six_k_document_map_step.py` and runs
only behind `EDGE_EDGAR_6K_DOCUMENT_MAP_ENABLED`.

The rules, in order:

1. Read the filing index page (`{accession}-index.htm`). It is the only
   EDGAR page that gives each document's type; `index.json` does not.
2. The content documents are every `EX-…` exhibit, in Seq order. The 6-K
   document's own body is content only when the filing has no `EX-99…`
   exhibit (TSMC, ASE, Sony, STMicro, Nokia and others put the release
   in the body). `GRAPHIC`, XML and the submission bundles are never
   content.
3. A document the index lists above `MAX_DOCUMENT_BYTES` is not read: it
   becomes an "oversized" block named by its index description. In the
   research sample these were all financial statements or full reports.
4. In the 6-K body, the cover page (everything up to the last
   "Indicate by check mark …" question and its answers) and the
   signature block are removed. What is left is the content.
5. A document that holds several announcements is split on a marker
   seen in real filings, and only when the marker appears at least twice
   (or once, under a list that names just that one) and agrees with the
   document's own list of contents:
   - "Exhibit 99.N" headings (UMC bundles several MOPS announcements in
     one EX-99 file, listed in a table at its top);
   - "Stock exchange release 1 (N)" page-one headers (Nokia encloses
     several releases in one 6-K, listed after "Enclosures:").
   If the count disagrees with the list, the document is not split and
   the map says so.
6. Fail closed. An index or a needed document that could not be read
   makes the whole map "read_failed", with no blocks: never a partial
   map that looks complete. A filing whose content documents were read
   and hold no text is "no_content", which is a finding, not a failure.

Statuses: "mapped" (at least one block), "no_content", "read_failed".
A `problem` code says why; it never holds exception text.
"""
from __future__ import annotations

import html as html_lib
import re
from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser
from typing import Mapping

MAX_DOCUMENT_BYTES = 1_000_000
MAX_CONTENT_DOCUMENTS = 10
# Fewer letters than this left after the cover and signature are removed
# means the document carries no content of its own.
MIN_CONTENT_LETTERS = 40

STATUS_MAPPED = "mapped"
STATUS_NO_CONTENT = "no_content"
STATUS_READ_FAILED = "read_failed"

KIND_TEXT = "text"
KIND_OVERSIZED = "oversized"

ROLE_EXHIBIT = "exhibit"
ROLE_BODY = "body"

SPLIT_EXHIBIT_HEADINGS = "exhibit_99_headings"
SPLIT_STOCK_EXCHANGE_RELEASES = "stock_exchange_release_headers"

SIX_K_FORMS = frozenset({"6-K", "6-K/A"})


# ---------------------------------------------------------------------------
# Filing index page


@dataclass(frozen=True)
class IndexDocument:
    seq: int | None
    description: str
    filename: str
    doc_type: str
    size: int | None


_TABLE_RE = re.compile(
    r'<table[^>]*class="tableFile"[^>]*summary="Document Format Files"[^>]*>(.*?)</table>',
    re.S | re.I,
)
_ROW_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_CELL_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.S | re.I)
_HREF_RE = re.compile(r'href="([^"]+)"', re.I)
_TAG_RE = re.compile(r"<[^>]+>")


def _cell_text(cell: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(_TAG_RE.sub("", cell))).strip()


def parse_filing_index(index_html: str, accession_no: str) -> tuple[IndexDocument, ...] | None:
    """The "Document Format Files" table of one filing index page, or
    None when the table is missing or a row does not belong to this
    accession's own folder. Rows without a document type (the complete
    submission text file and archive) are left out."""
    table = _TABLE_RE.search(index_html or "")
    if table is None:
        return None
    folder = "/" + accession_no.replace("-", "") + "/"
    documents: list[IndexDocument] = []
    for row in _ROW_RE.findall(table.group(1)):
        cells = _CELL_RE.findall(row)
        if len(cells) < 4:
            continue  # the header row uses <th>
        doc_type = _cell_text(cells[3])
        if not doc_type:
            continue
        href = _HREF_RE.search(cells[2])
        if href is None or folder not in href.group(1):
            return None
        filename = href.group(1).rsplit("/", 1)[-1]
        seq_text = _cell_text(cells[0])
        size_text = _cell_text(cells[4]) if len(cells) > 4 else ""
        documents.append(IndexDocument(
            seq=int(seq_text) if seq_text.isdigit() else None,
            description=_cell_text(cells[1]),
            filename=filename,
            doc_type=doc_type.upper(),
            size=int(size_text) if size_text.isdigit() else None,
        ))
    return tuple(documents) if documents else None


# ---------------------------------------------------------------------------
# Which documents hold the content


@dataclass(frozen=True)
class PlannedDocument:
    filename: str
    doc_type: str
    seq: int | None
    description: str
    size: int | None
    role: str
    oversized: bool


@dataclass(frozen=True)
class DocumentPlan:
    documents: tuple[PlannedDocument, ...] = ()
    problem: str | None = None

    @property
    def to_read(self) -> tuple[str, ...]:
        return tuple(d.filename for d in self.documents if not d.oversized)


def _is_exhibit(doc: IndexDocument) -> bool:
    return doc.doc_type.startswith("EX-")


def plan_documents(index: tuple[IndexDocument, ...] | None, primary_document: str) -> DocumentPlan:
    if not index:
        return DocumentPlan(problem="index_unparsed")
    primary = next((d for d in index if d.filename == primary_document), None)
    if primary is None or primary.doc_type not in SIX_K_FORMS:
        return DocumentPlan(problem="primary_not_in_index")
    exhibits = sorted((d for d in index if _is_exhibit(d)), key=lambda d: (d.seq is None, d.seq or 0))
    has_ex99 = any(d.doc_type.startswith("EX-99") for d in exhibits)
    chosen: list[tuple[IndexDocument, str]] = [] if has_ex99 else [(primary, ROLE_BODY)]
    chosen += [(d, ROLE_EXHIBIT) for d in exhibits]
    if len(chosen) > MAX_CONTENT_DOCUMENTS:
        return DocumentPlan(problem="too_many_documents")
    return DocumentPlan(documents=tuple(
        PlannedDocument(
            filename=d.filename, doc_type=d.doc_type, seq=d.seq, description=d.description,
            size=d.size, role=role, oversized=d.size is not None and d.size > MAX_DOCUMENT_BYTES,
        )
        for d, role in chosen
    ))


# ---------------------------------------------------------------------------
# Document text as lines


_BLOCK_TAGS = frozenset({
    "address", "blockquote", "br", "center", "dd", "div", "dl", "dt", "h1", "h2", "h3",
    "h4", "h5", "h6", "hr", "li", "ol", "p", "pre", "table", "tr", "ul",
})
_CELL_TAGS = frozenset({"td", "th"})
_SKIP_TAGS = frozenset({"script", "style", "title"})
_SGML_HEADER_RE = re.compile(r"\A\s*<DOCUMENT>.*?<TEXT>", re.S | re.I)
_SPACE_RE = re.compile(r"[\s\u00a0\u200b\u2002\u2003\u2009\ufeff]+")
_EMPTY_CELLS_RE = re.compile(r"(?:\s*\|\s*)+")


class _LineExtractor(HTMLParser):
    """Text with line breaks at block elements and " | " between table
    cells. The other HTML-to-text extractor here
    (dart.document_extractor._LenientHtmlTextExtractor) drops all
    structure, and finding a cover page, a signature block and an
    announcement heading needs lines."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            self._skip += 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")
        elif tag in _CELL_TAGS:
            self.parts.append(" | ")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def decode_document(raw: bytes) -> str:
    for encoding in ("utf-8", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def text_lines(raw: bytes) -> tuple[str, ...]:
    """The document's visible text, one line per block element, with
    EDGAR's SGML wrapper (<DOCUMENT><TYPE>…<TEXT>) removed first."""
    text = _SGML_HEADER_RE.sub("", decode_document(raw), count=1)
    parser = _LineExtractor()
    parser.feed(text)
    parser.close()
    lines: list[str] = []
    for line in "".join(parser.parts).split("\n"):
        line = _EMPTY_CELLS_RE.sub(" | ", _SPACE_RE.sub(" ", line)).strip(" |")
        if line:
            lines.append(line)
    return tuple(lines)


# ---------------------------------------------------------------------------
# Cover page and signature block of the 6-K body
#
# Filing agents break lines inside words and sentences ("Indicate" /
# "by check mark …", "Pursuant" / "to the requirements …", "Form" /
# "20-F ☒ Form 40-F ☐"), so the cover is found on the lines joined with
# "\n" and the signature block by walking its lines one by one.


_COVER_QUESTION_RE = re.compile(r"indicate\s+by\s+check\s+mark|if\s+\W?yes\W?\s+is\s+marked", re.I)
# Where a cover question ends: after "Form 40-F" (with its ".", ":" or
# ","), or at a ".", ":" or "?" followed by a space, a checkbox or the
# end ("… Rule 101(b)(1):o"), or at the ":" before "82-" (the
# Rule 12g3-2(b) file number).
_QUESTION_END_RE = re.compile(r"form\s+40-f\s*[.:,]?|[.:?](?=[\s☐☒☑xoq¨þý■□]|$)|:(?=\s*82\s*-)", re.I)
# The answers that follow: "Form 20-F x Form 40-F o", "Form 20-F: x",
# "Yes ☐ No ☒", "82- ____", "Not applicable", and lone checkboxes. A
# one-letter box (x, o, q) must stand alone, so "On December 1" is not
# an answer.
_COVER_ANSWERS_RE = re.compile(
    r"(?:[\s|]*(?:form\b|(?:20|40)-f\b|yes\b|no\b|n/a\b|not\s+applicable\b|82\s*-\s*[_\d\-]*"
    r"|[xoq](?![A-Za-z0-9])|[☒☐☑¨þý■□✔✓\[\]):_,.]))*",
    re.I,
)
_COVER_SEARCH_LINES = 150


def _offsets(lines: tuple[str, ...]) -> list[int]:
    offsets = [0]
    for line in lines[:-1]:
        offsets.append(offsets[-1] + len(line) + 1)
    return offsets


def cover_end(lines: tuple[str, ...]) -> tuple[int, int] | None:
    """(line, column) where the content after the cover page starts:
    just past the last "Indicate by check mark …" question within the
    first lines and its checkbox answers. None when there is no cover
    question."""
    head = "\n".join(lines[:_COVER_SEARCH_LINES])
    questions = list(_COVER_QUESTION_RE.finditer(head))
    if not questions:
        return None
    joined = "\n".join(lines)
    end = _QUESTION_END_RE.search(joined, questions[-1].end())
    if end is None:
        return None
    position = _COVER_ANSWERS_RE.match(joined, end.end()).end()
    while position < len(joined) and joined[position].isspace():
        position += 1
    offsets = _offsets(lines)
    line = max(k for k, offset in enumerate(offsets) if offset <= position) if position < len(joined) else len(lines)
    column = position - offsets[line] if line < len(lines) else 0
    return line, column


_SIGNATURE_HEADING_RE = re.compile(r"^signatures?\s*\.?$", re.I)
_PURSUANT_RE = re.compile(r"pursuant\s+to\s+the\s+requirements", re.I)
# A label stands alone ("Title:", "By") or ends in a colon ("Date:
# December 10, 2026"); "Date of announcement: …" is not a label.
_FIELD_RE = re.compile(r"^(date|dated|by|name|title)\s*(?::\s*(.*)|$)", re.I)
_SIGNER_RE = re.compile(r"/s/\s*(.*)$", re.I)
_SEPARATOR_RE = re.compile(r"^[_—–\-=]{3,}$")
_PAREN_LABEL_RE = re.compile(r"^\((?:registrant|signature|name|title)\)$", re.I)
_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
_DATE_TAIL_RE = re.compile(r"^(?:\d{1,2},?\s*)?(?:19|20)\d{2}\.?$")
# The first Date/By/Name/Title line must come this soon after the
# heading, and a line that is not part of the block is tolerated only
# when another field or "(Registrant)" follows within this many lines
# (Nokia and Nova put the company name between "Date:" and "By:").
_FIRST_FIELD_WITHIN = 12
_TOLERATE_GAP = 3
_SIGNATURE_WINDOW = 30


def _plain(line: str) -> str:
    return re.sub(r"\s*\|\s*", " ", line).strip()


def _is_field(line: str) -> bool:
    plain = _plain(line)
    return bool(_FIELD_RE.match(plain) or _SIGNER_RE.search(plain))


def signature_span(lines: tuple[str, ...], start_at: int = 0) -> tuple[int, int] | None:
    """(first, last) line of the signature block, or None. The block is
    a "SIGNATURE(S)" heading whose next lines say "Pursuant to the
    requirements …", everything up to its first Date/By/Name/Title or
    /s/ line, and then the run of signature lines: those fields, a value
    on the line after a label that stands alone, the signer's printed
    name (the /s/ name again) and the title line after it, a date's
    year on the next line, "(Registrant)" / "(Signature)" and rule
    lines."""
    for start in range(start_at, len(lines)):
        if not _SIGNATURE_HEADING_RE.match(lines[start]):
            continue
        if not _PURSUANT_RE.search(" ".join(lines[start + 1:start + 4])):
            continue
        window_end = min(len(lines), start + 1 + _SIGNATURE_WINDOW)
        first_field = next((j for j in range(start + 1, min(window_end, start + 1 + _FIRST_FIELD_WITHIN))
                            if _is_field(lines[j])), None)
        if first_field is None:
            return None
        end = first_field - 1
        signer = ""
        expect: str | None = None  # "value", "name", "title", "year"
        j = first_field
        while j < window_end:
            plain = _plain(lines[j])
            lowered = plain.lower().rstrip(",")
            part = False
            if expect == "value":
                part = True
                if _SIGNER_RE.match(plain):
                    signer = _SIGNER_RE.match(plain).group(1).strip()
                expect = "name" if plain.lower() == "/s/" else None
            elif expect == "name":
                part, signer, expect = True, plain.rstrip(","), "title"
            elif expect == "year" and _DATE_TAIL_RE.match(plain):
                part, expect = True, None
            elif _is_field(lines[j]):
                part = True
                field = _FIELD_RE.match(plain)
                value = (field.group(2) or "").strip() if field else ""
                signed = _SIGNER_RE.search(plain)
                if signed:
                    signer = signed.group(1).strip() or signer
                    expect = "name" if not signed.group(1).strip() else None
                elif field and not value:
                    expect = "value"
                elif field and field.group(1).lower() in ("date", "dated") and not _YEAR_RE.search(value):
                    expect = "year"
                else:
                    expect = None
            elif signer and lowered == signer.lower().rstrip(","):
                part, expect = True, "title"
            elif expect == "title" and len(plain) <= 100:
                part, expect = True, None
            elif _SEPARATOR_RE.match(plain) or _PAREN_LABEL_RE.match(plain):
                part = True
            if part:
                end = j
                j += 1
                continue
            following = range(j + 1, min(window_end, j + 1 + _TOLERATE_GAP))
            if any(_is_field(lines[k]) or _PAREN_LABEL_RE.match(_plain(lines[k])) for k in following):
                expect = None
                j += 1
                continue
            break
        return start, end
    return None


def body_content_lines(lines: tuple[str, ...]) -> tuple[tuple[str, ...], dict]:
    """The 6-K body without its cover page and signature block, plus
    where each was found (line indexes, or None)."""
    cover = cover_end(lines)
    if cover is None:
        body, first = lines, 0
    else:
        line, column = cover
        first = line
        body = ((lines[line][column:].strip(),) if line < len(lines) else ()) + lines[line + 1:]
        body = tuple(b for b in body if b)
    signature = signature_span(body)
    if signature is None:
        content = body
    else:
        content = body[:signature[0]] + body[signature[1] + 1:]
    found_signature = [signature[0] + first, signature[1] + first] if signature else None
    return content, {"cover_end": None if cover is None else first, "signature": found_signature}


# ---------------------------------------------------------------------------
# Several announcements in one document


_EXHIBIT_HEADING_RE = re.compile(r"^exhibit\s+99\.(\d+)$", re.I)
_EXHIBIT_TABLE_ROW_RE = re.compile(r"^(?:exhibit\s+)?99\.(\d+)\s*(?:\|\s*)?\S", re.I)
_RELEASE_HEADER_RE = re.compile(r"stock\s+exchange\s+release\s+1\s*\(\s*\d+\s*\)", re.I)
_ENCLOSURES_RE = re.compile(r"^enclosures?\s*:", re.I)
# An enclosure bullet, alone on its line or in a table cell before the
# item ("· | Nokia Corporation - Managers' transactions (Fisk)").
_BULLET_LINE_RE = re.compile(r"^[·•▪](?:\s|\||$)")


@dataclass(frozen=True)
class SplitResult:
    preamble: tuple[str, ...]
    segments: tuple[tuple[str, ...], ...]
    marker: str | None
    note: str | None = None


def _split_at(lines: tuple[str, ...], starts: list[int], marker: str) -> SplitResult:
    bounds = starts + [len(lines)]
    return SplitResult(
        preamble=lines[:starts[0]],
        segments=tuple(lines[bounds[k]:bounds[k + 1]] for k in range(len(starts))),
        marker=marker,
    )


def _split_exhibit_headings(lines: tuple[str, ...]) -> SplitResult | None:
    starts = [i for i, line in enumerate(lines) if _EXHIBIT_HEADING_RE.match(line)]
    if not starts:
        return None
    numbers = [int(_EXHIBIT_HEADING_RE.match(lines[i]).group(1)) for i in starts]
    listed = [int(m.group(1)) for line in lines[:starts[0]] if (m := _EXHIBIT_TABLE_ROW_RE.match(line))]
    # One heading is a split only when the document's own list of
    # exhibits, above it, names that one exhibit (UMC's table); then the
    # list becomes the preamble and the block starts at its heading.
    if len(starts) < 2 and listed != numbers:
        return None
    if numbers != sorted(set(numbers)) or (listed and listed != numbers):
        return SplitResult(preamble=(), segments=(lines,), marker=None, note="exhibit_headings_disagree_with_list")
    return _split_at(lines, starts, SPLIT_EXHIBIT_HEADINGS)


def _split_release_headers(lines: tuple[str, ...]) -> SplitResult | None:
    joined = "\n".join(lines)
    line_starts = [0]
    for line in lines[:-1]:
        line_starts.append(line_starts[-1] + len(line) + 1)
    starts: list[int] = []
    for match in _RELEASE_HEADER_RE.finditer(joined):
        index = max(k for k, offset in enumerate(line_starts) if offset <= match.start())
        if not starts or index != starts[-1]:
            starts.append(index)
    if len(starts) < 2:
        return None
    enclosures = next((i for i, line in enumerate(lines[:starts[0]]) if _ENCLOSURES_RE.match(line)), None)
    if enclosures is not None:
        listed = sum(1 for line in lines[enclosures:starts[0]] if _BULLET_LINE_RE.match(line))
        if listed and listed != len(starts):
            return SplitResult(preamble=(), segments=(lines,), marker=None, note="release_headers_disagree_with_enclosures")
    return _split_at(lines, starts, SPLIT_STOCK_EXCHANGE_RELEASES)


def split_announcements(lines: tuple[str, ...]) -> SplitResult:
    for splitter in (_split_exhibit_headings, _split_release_headers):
        result = splitter(lines)
        if result is not None:
            return result
    return SplitResult(preamble=(), segments=(lines,), marker=None)


# ---------------------------------------------------------------------------
# The map


@dataclass(frozen=True)
class ContentBlock:
    filename: str
    doc_type: str
    seq: int | None
    role: str
    kind: str
    ordinal: int  # 1-based position of this announcement within its document
    lines: tuple[str, ...] = ()
    description: str = ""
    split_marker: str | None = None

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def first_line(self) -> str:
        return self.lines[0] if self.lines else ""


@dataclass(frozen=True)
class DocumentNote:
    filename: str
    role: str
    letters: int
    announcements: int
    cover_end: int | None = None
    signature: tuple[int, int] | None = None
    preamble: tuple[str, ...] = ()
    split_note: str | None = None


@dataclass(frozen=True)
class SixKDocumentMap:
    status: str
    blocks: tuple[ContentBlock, ...] = ()
    documents: tuple[DocumentNote, ...] = ()
    problem: str | None = None
    planned: tuple[str, ...] = field(default=())

    def to_dict(self) -> dict:
        return asdict(self)


def map_from_dict(data: Mapping) -> SixKDocumentMap:
    """The inverse of SixKDocumentMap.to_dict(), for a map read back from
    the step's JSON store (F2's classifier reads the maps from there)."""
    blocks = tuple(
        ContentBlock(**{**block, "lines": tuple(block.get("lines") or ())})
        for block in data.get("blocks") or ()
    )
    documents = tuple(
        DocumentNote(**{
            **note,
            "preamble": tuple(note.get("preamble") or ()),
            "signature": tuple(note["signature"]) if note.get("signature") is not None else None,
        })
        for note in data.get("documents") or ()
    )
    return SixKDocumentMap(
        status=data["status"],
        blocks=blocks,
        documents=documents,
        problem=data.get("problem"),
        planned=tuple(data.get("planned") or ()),
    )


def read_failed(problem: str) -> SixKDocumentMap:
    return SixKDocumentMap(status=STATUS_READ_FAILED, problem=problem)


def _letters(lines: tuple[str, ...]) -> int:
    return sum(1 for line in lines for ch in line if ch.isalpha())


def map_filing(
    index_html: str | None,
    accession_no: str,
    primary_document: str,
    documents: Mapping[str, bytes | None],
) -> SixKDocumentMap:
    """The content of one 6-K from its index page and the raw bytes of
    the documents `plan_documents` asked for. A planned document that is
    missing from `documents`, or None there (its read failed), makes the
    whole map read_failed."""
    if index_html is None:
        return read_failed("index_unavailable")
    plan = plan_documents(parse_filing_index(index_html, accession_no), primary_document)
    if plan.problem:
        return read_failed(plan.problem)
    for filename in plan.to_read:
        if documents.get(filename) is None:
            return read_failed("document_unavailable")

    blocks: list[ContentBlock] = []
    notes: list[DocumentNote] = []
    for doc in plan.documents:
        if doc.oversized or len(documents[doc.filename]) > MAX_DOCUMENT_BYTES:
            blocks.append(ContentBlock(
                filename=doc.filename, doc_type=doc.doc_type, seq=doc.seq, role=doc.role,
                kind=KIND_OVERSIZED, ordinal=1, description=doc.description,
            ))
            notes.append(DocumentNote(filename=doc.filename, role=doc.role, letters=0, announcements=1))
            continue
        lines = text_lines(documents[doc.filename])
        cover = signature = None
        if doc.role == ROLE_BODY:
            lines, found = body_content_lines(lines)
            cover = found["cover_end"]
            signature = tuple(found["signature"]) if found["signature"] else None
        letters = _letters(lines)
        if letters < MIN_CONTENT_LETTERS:
            notes.append(DocumentNote(
                filename=doc.filename, role=doc.role, letters=letters, announcements=0,
                cover_end=cover, signature=signature,
            ))
            continue
        split = split_announcements(lines)
        segments = [s for s in split.segments if _letters(s) >= MIN_CONTENT_LETTERS]
        for ordinal, segment in enumerate(segments, start=1):
            blocks.append(ContentBlock(
                filename=doc.filename, doc_type=doc.doc_type, seq=doc.seq, role=doc.role,
                kind=KIND_TEXT, ordinal=ordinal, lines=segment, description=doc.description,
                split_marker=split.marker,
            ))
        notes.append(DocumentNote(
            filename=doc.filename, role=doc.role, letters=letters, announcements=len(segments),
            cover_end=cover, signature=signature, preamble=split.preamble, split_note=split.note,
        ))

    return SixKDocumentMap(
        status=STATUS_MAPPED if blocks else STATUS_NO_CONTENT,
        blocks=tuple(blocks),
        documents=tuple(notes),
        planned=tuple(d.filename for d in plan.documents),
    )


def documents_to_read(index_html: str, accession_no: str, primary_document: str) -> tuple[str, ...] | None:
    """The documents the fetch step must read for `map_filing`, or None
    when the index cannot be planned (the map is then read_failed
    without reading anything else)."""
    plan = plan_documents(parse_filing_index(index_html, accession_no), primary_document)
    return None if plan.problem else plan.to_read

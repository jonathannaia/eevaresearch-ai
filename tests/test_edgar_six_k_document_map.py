"""FPI F1 — the Form 6-K document map (src/data_access/edgar/
six_k_document_map.py), tested against the 133 real 6-Ks sampled for
design/research/fpi-coverage.md and stored in tests/fixtures/edgar_6k/
(see its README). No network: every index page and document is read
from a gzipped verbatim fixture."""
from __future__ import annotations

import gzip
import json
import re
from collections import Counter
from pathlib import Path

import pytest

from src.data_access.edgar import six_k_document_map as m

FIXTURES = Path(__file__).parent / "fixtures" / "edgar_6k"
MANIFEST = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
EXPECTED = json.loads((FIXTURES / "expected_maps.json").read_text(encoding="utf-8"))
BY_ACCESSION = {entry["accession"]: entry for entry in MANIFEST}


def _index_html(accession: str) -> str:
    return gzip.decompress((FIXTURES / accession / f"{accession}-index.htm.gz").read_bytes()).decode("utf-8")


def _documents(accession: str) -> dict[str, bytes]:
    entry = BY_ACCESSION[accession]
    return {
        filename: gzip.decompress((FIXTURES / accession / f"{filename}.gz").read_bytes())
        for filename in entry["documents"]
    }


def _map(accession: str) -> m.SixKDocumentMap:
    entry = BY_ACCESSION[accession]
    return m.map_filing(_index_html(accession), accession, entry["primary_document"], _documents(accession))


ALL_ACCESSIONS = [entry["accession"] for entry in MANIFEST]


# ---------------------------------------------------------------------------
# The sample itself


def test_the_fixtures_are_the_133_sampled_6ks_of_16_filers():
    assert len(MANIFEST) == 133
    assert len({e["ticker"] for e in MANIFEST}) == 16
    assert Counter(e["ticker"] for e in MANIFEST) == {
        "TSM": 14, "UMC": 14, "ASX": 12, "ASML": 10, "ARM": 10, "STM": 10, "SONY": 8, "TSEM": 8,
        "IMOS": 8, "NOK": 6, "ERIC": 6, "NVMI": 6, "CAMT": 6, "HIMX": 5, "SIMO": 5, "NBIS": 5,
    }
    assert {e["form"] for e in MANIFEST} <= m.SIX_K_FORMS


@pytest.mark.parametrize("accession", ALL_ACCESSIONS)
def test_the_stored_documents_are_exactly_what_the_map_asks_for(accession):
    entry = BY_ACCESSION[accession]
    wanted = m.documents_to_read(_index_html(accession), accession, entry["primary_document"])
    assert wanted is not None
    assert list(wanted) == entry["documents"]


@pytest.mark.parametrize("accession", ALL_ACCESSIONS)
def test_every_sampled_6k_maps_to_content_blocks_or_an_explicit_no_content(accession):
    result = _map(accession)
    assert result.status in (m.STATUS_MAPPED, m.STATUS_NO_CONTENT)
    if result.status == m.STATUS_MAPPED:
        assert result.blocks
        for block in result.blocks:
            assert (block.kind == m.KIND_TEXT and block.lines) or (block.kind == m.KIND_OVERSIZED and not block.lines)
    else:
        assert not result.blocks


@pytest.mark.parametrize("accession", ALL_ACCESSIONS)
def test_each_map_matches_its_reviewed_summary(accession):
    result = _map(accession)
    expected = EXPECTED[accession]
    assert result.status == expected["status"]
    assert result.problem == expected["problem"]
    assert [
        {"document": b.filename, "type": b.doc_type, "role": b.role, "kind": b.kind, "ordinal": b.ordinal,
         "split": b.split_marker, "lines": len(b.lines), "first_line": b.first_line[:160]}
        for b in result.blocks
    ] == expected["blocks"]


def test_sample_totals():
    maps = [_map(a) for a in ALL_ACCESSIONS]
    assert Counter(r.status for r in maps) == {m.STATUS_MAPPED: 133}
    kinds = Counter((b.role, b.kind) for r in maps for b in r.blocks)
    assert kinds == {
        (m.ROLE_EXHIBIT, m.KIND_TEXT): 113,
        (m.ROLE_BODY, m.KIND_TEXT): 78,
        (m.ROLE_EXHIBIT, m.KIND_OVERSIZED): 4,
        (m.ROLE_BODY, m.KIND_OVERSIZED): 3,
    }


# ---------------------------------------------------------------------------
# Body-only 6-Ks: cover page and signature block removed


_COVER_OR_SIGNATURE = re.compile(
    r"indicate\s+by\s+check\s+mark|pursuant\s+to\s+the\s+requirements\s+of\s+the\s+securities\s+exchange\s+act"
    r"|/s/|\(translation\s+of\s+registrant|commission\s+file\s+number",
    re.I,
)


@pytest.mark.parametrize("accession", ALL_ACCESSIONS)
def test_body_blocks_keep_no_cover_page_or_signature_text(accession):
    for block in _map(accession).blocks:
        if block.role == m.ROLE_BODY and block.kind == m.KIND_TEXT:
            assert not _COVER_OR_SIGNATURE.search(block.text), block.filename


def test_tsmc_revenue_6k_is_body_only_and_starts_at_the_release_title():
    result = _map("0001046179-26-000870")
    assert [(b.filename, b.role) for b in result.blocks] == [("tsm-revenue20261210.htm", m.ROLE_BODY)]
    block = result.blocks[0]
    assert block.first_line == "TSMC November 2026 Revenue Report"
    # The release's own figures are in the block, in both of its units.
    assert "NT$561.91 billion" in block.text
    assert "561,907" in block.text
    assert "561,906,541" in block.text
    note = result.documents[0]
    assert note.cover_end is not None and note.signature is not None


@pytest.mark.parametrize("accession, first_line", [
    ("0001046179-26-000878", "TSMC Announces Plan to Build and Operate an Advanced Semiconductor"),
    ("0001046179-26-000797", "TSMC Board of Directors Meeting Resolutions"),
    ("0001046179-26-000800", "Statement Regarding the Unauthorized Access of Employee Personal Data"),
    ("0001046179-26-000884", "Taiwan Semiconductor Manufacturing Company Limited"),
])
def test_tsmc_body_blocks_start_after_the_signature(accession, first_line):
    (block,) = _map(accession).blocks
    assert block.role == m.ROLE_BODY
    assert block.first_line == first_line


def test_tsmc_results_6k_reads_its_two_exhibits_and_not_the_wrapper():
    result = _map("0001046179-26-000726")
    assert [(b.filename, b.doc_type) for b in result.blocks] == [
        ("a3q26e_withguidancexfinal.htm", "EX-99.1"),
        ("a3q26presentatione.htm", "EX-99.2"),
    ]
    assert result.blocks[0].first_line == "TSMC Reports Third Quarter EPS of NT$29.43"
    assert "tsm-20261015x6k.htm" not in result.planned


def test_asml_exhibits_are_read_in_seq_order():
    result = _map("0001628280-26-065813")
    assert [b.doc_type for b in result.blocks] == ["EX-99.1", "EX-99.2", "EX-99.3"]
    assert result.blocks[0].lines[1] == (
        "ASML reports €11.7 billion total net sales and €5.0 billion net income in Q3 2026"
    )


def test_stmicro_body_keeps_its_enclosure_sentence_and_adds_the_warrant_exhibit():
    result = _map("0000947871-26-001106")
    assert [(b.doc_type, b.role) for b in result.blocks] == [("6-K", m.ROLE_BODY), ("EX-4.1", m.ROLE_EXHIBIT)]
    assert result.blocks[0].first_line.startswith("Enclosure: (i) A press release dated")


def test_every_sampled_stmicro_6k_is_one_announcement():
    # None of the 10 sampled STMicro 6-Ks encloses more than one release:
    # each is split into exactly one block of its body.
    for entry in MANIFEST:
        if entry["ticker"] == "STM":
            body = [b for b in _map(entry["accession"]).blocks if b.role == m.ROLE_BODY]
            assert len(body) == 1 and body[0].split_marker is None


# ---------------------------------------------------------------------------
# Several announcements in one document


def test_umc_bundle_splits_into_its_six_listed_announcements():
    result = _map("0001193125-26-487665")
    assert [(b.ordinal, b.lines[0], b.lines[1]) for b in result.blocks] == [
        (1, "Exhibit 99.1", "To announce the related construction of factory buildings on rented land"),
        (2, "Exhibit 99.2", "To announce related materials on acquisition of facilities"),
        (3, "Exhibit 99.3", "To announce related materials on acquisition of facilities"),
        (4, "Exhibit 99.4", "To announce the related construction of factory buildings on rented land"),
        (5, "Exhibit 99.5", "The Company announced the record date for capital increase of the issuance of "
                            "the 2026 restricted stock awards for Employee"),
        (6, "Exhibit 99.6", "United Microelectronics Corporation"),
    ]
    assert {b.split_marker for b in result.blocks} == {m.SPLIT_EXHIBIT_HEADINGS}
    # The exhibit table at the top is kept as the document's preamble,
    # not dropped and not made an announcement.
    (note,) = result.documents
    assert note.announcements == 6
    assert any(line.startswith("99.6 Announcement on 2026/12/04: November Revenue") for line in note.preamble)


def test_umc_announcements_total_35_across_its_14_6ks():
    umc = [_map(e["accession"]) for e in MANIFEST if e["ticker"] == "UMC"]
    text_blocks = [b for r in umc for b in r.blocks if b.kind == m.KIND_TEXT]
    assert len(text_blocks) == 35
    assert all(b.lines[0].startswith("Exhibit 99.") for b in text_blocks)
    # One more 6-K is its 6.9 MB quarterly report, not read.
    assert sum(1 for r in umc for b in r.blocks if b.kind == m.KIND_OVERSIZED) == 1


def test_nokia_managers_transactions_split_into_its_seven_enclosures():
    result = _map("0001104659-26-126794")
    assert len(result.blocks) == 7
    assert {b.split_marker for b in result.blocks} == {m.SPLIT_STOCK_EXCHANGE_RELEASES}
    names = ["Fisk", "Hanrahan", "Heard", "Mahajan", "Owczarek", "Prosi", "Sahgal"]
    for block, name in zip(result.blocks, names):
        assert f"Managers' transactions ({name})" in block.text
        others = [n for n in names if n != name]
        assert not any(f"transactions ({other})" in block.text for other in others)
    (note,) = result.documents
    assert note.preamble[0] == "Enclosures:"


def test_nokia_interim_report_with_its_attachment_stays_one_announcement():
    # Its repeated "STOCK EXCHANGE RELEASE" page headers are not
    # page-one release headers, so the 2,216-line report is one block.
    (block,) = _map("0001104659-26-117972").blocks
    assert block.split_marker is None
    assert len(block.lines) > 2000


def test_a_split_that_disagrees_with_the_documents_own_list_is_not_made():
    # Derived from the stored UMC bundle: one "Exhibit 99.N" heading line
    # is deleted, so five headings no longer match the six-row table.
    lines = m.text_lines(_documents("0001193125-26-487665")["umc-ex99.htm"])
    damaged = tuple(line for line in lines if line != "Exhibit 99.4")
    result = m.split_announcements(damaged)
    assert result.marker is None
    assert result.segments == (damaged,)
    assert result.note == "exhibit_headings_disagree_with_list"


# ---------------------------------------------------------------------------
# Oversized documents


def test_documents_over_the_size_cap_become_oversized_blocks_and_are_not_read():
    oversized = {
        (a, b.filename) for a in ALL_ACCESSIONS for b in _map(a).blocks if b.kind == m.KIND_OVERSIZED
    }
    assert oversized == {
        ("0001046179-26-000801", "a2026q3consolidatedreport-.htm"),
        ("0001193125-26-435003", "umc-ex99_1.htm"),
        ("0001628280-26-011377", "asml-2025xannualxreportx.htm"),
        ("0001193125-26-329634", "d174900d6k.htm"),
        ("0001973239-26-000142", "arm-20260930.htm"),
        ("0001973239-26-000114", "arm-20260630.htm"),
        ("0001104659-26-126238", "nbis-ex99d2.htm"),
    }
    for accession, filename in oversized:
        assert filename not in BY_ACCESSION[accession]["documents"]
        assert not (FIXTURES / accession / f"{filename}.gz").exists()


def test_a_read_document_over_the_cap_is_oversized_even_when_the_index_gave_no_size(monkeypatch):
    accession = "0001046179-26-000870"
    monkeypatch.setattr(m, "MAX_DOCUMENT_BYTES", 1000)
    index = _index_html(accession).replace(">29172<", "><")  # no size for the 6-K row
    documents = _documents(accession)
    result = m.map_filing(index, accession, BY_ACCESSION[accession]["primary_document"], documents)
    assert [b.kind for b in result.blocks] == [m.KIND_OVERSIZED]


# ---------------------------------------------------------------------------
# Fail closed


def test_no_index_page_is_read_failed():
    result = m.map_filing(None, "0001046179-26-000870", "tsm-revenue20261210.htm", {})
    assert (result.status, result.problem, result.blocks) == (m.STATUS_READ_FAILED, "index_unavailable", ())


def test_an_index_page_without_its_document_table_is_read_failed():
    result = m.map_filing("<html><body>Not found</body></html>", "0001046179-26-000870", "tsm-revenue20261210.htm", {})
    assert (result.status, result.problem) == (m.STATUS_READ_FAILED, "index_unparsed")


def test_an_index_page_of_another_accession_is_read_failed():
    # TSMC's real index page, offered as if it were a different filing:
    # its document links point into another accession's folder.
    index = _index_html("0001046179-26-000870")
    result = m.map_filing(index, "0001046179-26-000884", "tsm-revenue20261210.htm", _documents("0001046179-26-000870"))
    assert (result.status, result.problem) == (m.STATUS_READ_FAILED, "index_unparsed")


def test_a_primary_document_the_index_does_not_list_is_read_failed():
    accession = "0001046179-26-000870"
    result = m.map_filing(_index_html(accession), accession, "another-document.htm", _documents(accession))
    assert (result.status, result.problem) == (m.STATUS_READ_FAILED, "primary_not_in_index")


@pytest.mark.parametrize("accession", ["0001628280-26-065813", "0001193125-26-487665", "0001046179-26-000870"])
def test_any_planned_document_that_failed_to_read_makes_the_whole_map_read_failed(accession):
    documents = _documents(accession)
    first = next(iter(documents))
    documents[first] = None
    result = _map_with(accession, documents)
    assert (result.status, result.problem, result.blocks) == (m.STATUS_READ_FAILED, "document_unavailable", ())
    del documents[first]
    assert _map_with(accession, documents).status == m.STATUS_READ_FAILED


def _map_with(accession, documents):
    entry = BY_ACCESSION[accession]
    return m.map_filing(_index_html(accession), accession, entry["primary_document"], documents)


def test_too_many_content_documents_is_read_failed_not_a_partial_map(monkeypatch):
    monkeypatch.setattr(m, "MAX_CONTENT_DOCUMENTS", 2)
    result = _map("0001628280-26-065813")  # three exhibits
    assert (result.status, result.problem) == (m.STATUS_READ_FAILED, "too_many_documents")


def test_a_body_with_nothing_after_its_cover_and_signature_is_no_content():
    # Constructed: no sampled 6-K reaches this path (every wrapper page
    # lists its exhibits). The lines are the cover and signature lines
    # of TSMC's stored November 2026 revenue 6-K, with its release cut
    # off, in an HTML page of our own.
    lines = m.text_lines(_documents("0001046179-26-000870")["tsm-revenue20261210.htm"])
    cut = lines.index("TSMC November 2026 Revenue Report")
    page = "<html><body>" + "".join(f"<p>{line}</p>" for line in lines[:cut]) + "</body></html>"
    accession = "0001046179-26-000870"
    result = m.map_filing(_index_html(accession), accession, "tsm-revenue20261210.htm",
                          {"tsm-revenue20261210.htm": page.encode("utf-8")})
    assert (result.status, result.blocks, result.problem) == (m.STATUS_NO_CONTENT, (), None)
    (note,) = result.documents
    assert note.announcements == 0 and note.letters < m.MIN_CONTENT_LETTERS


# ---------------------------------------------------------------------------
# Pieces


def test_index_rows_come_with_types_sizes_and_viewer_links_resolved():
    index = m.parse_filing_index(_index_html("0000947871-26-001106"), "0000947871-26-001106")
    assert [(d.seq, d.filename, d.doc_type, d.size) for d in index] == [
        (1, "ss7174419_6k-2.htm", "6-K", 29572),
        (2, "ss7174419_ex0401.htm", "EX-4.1", 134491),
        (6, "image_001.jpg", "GRAPHIC", 19776),
        (7, "image_002.jpg", "GRAPHIC", 3850),
        (8, "image_003.jpg", "GRAPHIC", 4515),
    ]


def test_text_lines_drops_the_sgml_wrapper():
    raw = _documents("0001171843-26-007146")["exh_991.htm"]
    assert raw.startswith(b"<DOCUMENT>")
    lines = m.text_lines(raw)
    assert lines[0] == "EXHIBIT 99.1"
    assert "EdgarFiling" not in lines  # the page <title>

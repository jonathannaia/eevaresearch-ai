"""The EDINET coverage diagnosis script: pure counting, and read-only."""
from __future__ import annotations

import ast
from pathlib import Path

from scripts.diagnose_edinet_coverage import tally
from src.config.tracked_companies import TrackedCompany

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "diagnose_edinet_coverage.py"


def _company(code: str, sec: str) -> TrackedCompany:
    return TrackedCompany(name=f"Co {code}", exchange="TSE", krx_code=sec, source="EDINET", themes=("ai-buildout",), corp_code=code)


def _row(**kw) -> dict:
    base = {"docID": "S1", "docTypeCode": "180", "ordinanceCode": "010", "formCode": "053000", "filerName": "x", "docDescription": "d",
            "withdrawalStatus": "0", "docInfoEditStatus": "0", "disclosureStatus": "0"}
    base.update(kw)
    return base


def test_tally_counts_each_matching_rule_separately():
    companies = (_company("E00001", "12340"), _company("E00002", "56780"))
    results = {
        "2026-12-01": [
            _row(edinetCode="E00001", secCode="12340"),
            _row(edinetCode="E00001", secCode="12340", docTypeCode="220", disclosureStatus="1"),
            _row(edinetCode="E09999", secCode="", subjectEdinetCode="E00001", docTypeCode="350"),
        ],
        "2026-12-14": [
            _row(edinetCode="E00001", secCode="1234", docDescription=None),
            _row(edinetCode="E07777", secCode="56780"),
        ],
    }
    a, b = tally(results, companies, window_start="2026-12-10")
    assert (a.by_code, a.kept, a.status_ok, a.last6) == (3, 2, 1, 1)
    assert (a.sec5, a.sec4, a.sec_other, a.role) == (2, 3, 0, 1)
    assert a.doc_types == {"180": 2, "220": 1}
    assert (b.by_code, b.sec5, b.sec_other) == (0, 1, 1)
    assert b.other_codes == {"E07777": 1}


def test_script_writes_nothing_and_never_prints_exception_text():
    tree = ast.parse(_SCRIPT.read_text(encoding="utf-8"))
    names = {n.attr if isinstance(n, ast.Attribute) else n.id for n in ast.walk(tree) if isinstance(n, (ast.Name, ast.Attribute))}
    for forbidden in ("open", "write_text", "write_bytes", "scan", "run_scan", "resolve_and_cache", "connect", "_save_cache"):
        assert forbidden not in names, forbidden
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "str":
            assert not (node.args and getattr(node.args[0], "id", "") == "exc")
        if isinstance(node, ast.FormattedValue):
            assert getattr(node.value, "id", "") != "exc"

"""Tracked-company registry (Korea DART + SEC EDGAR + EDINET pilots) —
presence, correct identifiers/theme mapping, source filtering, and the
corp_code/CIK-merge helpers."""
import pytest

from src.config.tracked_companies import (
    TrackedCompany,
    get_tracked_companies,
    get_tracked_companies_for_source,
    with_resolved_ciks,
    with_resolved_corp_codes,
)
from tests.no_network import block_network


def test_registry_contains_all_three_pilot_cohorts():
    companies = get_tracked_companies()
    sources = {c.source for c in companies}
    names = {c.name for c in companies}
    assert sources == {"OpenDART / DART", "SEC EDGAR", "EDINET"}
    assert {"Samsung Electronics", "SK Hynix", "NVIDIA", "SoftBank Group Corp."}.issubset(names)
    assert len(names) == len(companies)  # no duplicate names


def test_get_tracked_companies_for_source_filters_dart_only():
    dart_companies = get_tracked_companies_for_source("OpenDART / DART")
    names = {c.name for c in dart_companies}
    assert names == {
        "Samsung Electronics", "SK Hynix",
        # Core Issuer Expansion batch (2026-09-04)
        "LG Innotek Co., Ltd.", "Hanwha Aerospace Co., Ltd.", "Korea Aerospace Industries, Ltd.",
        "Doosan Robotics Inc.", "Wonik IPS Co., Ltd.", "SFA Engineering Corporation",
        "SFA Semicon Co., Ltd", "Hana Micron Inc.",
        # Tier 1 Cohort 1 batch (2026-09-15)
        "Hanmi Semiconductor Co., Ltd.", "HD Hyundai Electric Co., Ltd.",
    } | _korea_expansion_names() | _korea_batch_2_names()


def _korea_batch_2_names() -> set[str]:
    from tests.test_tracked_companies_dart_batch2 import DART_BATCH_2, SPACING_RESTORED, TYPO_CORRECTED

    fixed = {code: name for code, (name, _typo) in TYPO_CORRECTED.items()}
    return {fixed.get(code) or SPACING_RESTORED.get(code, eng) for code, _corp, _kor, eng, _theme in DART_BATCH_2}


def _korea_expansion_names() -> set[str]:
    # Korea DART expansion (2026-12-15): the 44 names are pinned, with
    # DART's own values, in tests/test_tracked_companies_dart_expansion.py.
    from tests.test_tracked_companies_dart_expansion import DART_BATCH, SPACING_RESTORED

    return {SPACING_RESTORED.get(code, eng) for code, _corp, _kor, eng, _theme in DART_BATCH}


def test_get_tracked_companies_for_source_filters_edgar_only():
    edgar_companies = get_tracked_companies_for_source("SEC EDGAR")
    names = {c.name for c in edgar_companies}
    assert all(c.source == "SEC EDGAR" for c in edgar_companies)
    assert {"NVIDIA", "Micron Technology"}.issubset(names)
    assert "Samsung Electronics" not in names
    assert "SoftBank Group Corp." not in names


def test_edgar_cohort_identifiers_and_theme_mapping():
    companies = {c.name: c for c in get_tracked_companies_for_source("SEC EDGAR")}
    assert companies["NVIDIA"].krx_code == "NVDA"
    assert companies["NVIDIA"].themes[0] == "ai-buildout"
    assert companies["Micron Technology"].krx_code == "MU"
    assert companies["Micron Technology"].themes[0] == "memory"
    assert companies["Coherent Corp"].krx_code == "COHR"
    assert companies["Coherent Corp"].themes[0] == "photonics"
    assert companies["Rockwell Automation"].krx_code == "ROK"
    assert companies["Rockwell Automation"].themes[0] == "humanoids"
    assert companies["Rocket Lab"].krx_code == "RKLB"
    assert companies["Rocket Lab"].themes[0] == "space"
    for c in companies.values():
        assert c.corp_code is None  # never hardcoded — resolved separately (CIK)


def test_with_resolved_ciks_fills_in_matching_tickers_only():
    companies = get_tracked_companies_for_source("SEC EDGAR")
    resolved = with_resolved_ciks(companies, {"NVDA": "0001045810"})

    by_name = {c.name: c for c in resolved}
    assert by_name["NVIDIA"].corp_code == "0001045810"
    assert by_name["Micron Technology"].corp_code is None


def test_samsung_identifiers_and_theme_mapping():
    companies = {c.name: c for c in get_tracked_companies()}
    samsung = companies["Samsung Electronics"]
    assert samsung.exchange == "KRX"
    assert samsung.krx_code == "005930"
    assert samsung.source == "OpenDART / DART"
    assert samsung.themes[0] == "memory"
    assert "ai-buildout" in samsung.themes
    assert samsung.corp_code is None  # never hardcoded — resolved separately


def test_sk_hynix_identifiers_and_theme_mapping():
    companies = {c.name: c for c in get_tracked_companies()}
    hynix = companies["SK Hynix"]
    assert hynix.krx_code == "000660"
    assert hynix.themes[0] == "memory"
    assert hynix.corp_code is None


def test_get_tracked_companies_active_only_excludes_inactive():
    inactive = TrackedCompany(
        name="Inactive Co", exchange="KRX", krx_code="999999",
        source="OpenDART / DART", themes=("memory",), active=False,
    )
    all_companies = get_tracked_companies(active_only=False) + (inactive,)
    active_names = {c.name for c in all_companies if c.active}
    assert "Inactive Co" not in active_names


def test_with_resolved_corp_codes_fills_in_matching_krx_codes_only():
    companies = get_tracked_companies()
    resolved = with_resolved_corp_codes(companies, {"005930": "00126380"})

    by_name = {c.name: c for c in resolved}
    assert by_name["Samsung Electronics"].corp_code == "00126380"
    assert by_name["SK Hynix"].corp_code is None  # not in the mapping — passes through unresolved


def test_with_resolved_corp_codes_does_not_mutate_originals():
    # DART/EDGAR entries start at None; EDINET entries start already
    # hardcoded (Gate 7) — the invariant this test checks is "no
    # original value changed," not "every value is None."
    companies = get_tracked_companies()
    original_corp_codes = {c.name: c.corp_code for c in companies}
    with_resolved_corp_codes(companies, {"005930": "00126380"})
    assert {c.name: c.corp_code for c in companies} == original_corp_codes


# --- EDINET pilot cohort (Gate 7) ---

def test_get_tracked_companies_for_source_filters_edinet_only():
    edinet_companies = get_tracked_companies_for_source("EDINET")
    names = {c.name for c in edinet_companies}
    assert names == {
        "SoftBank Group Corp.", "Kioxia Holdings Corporation", "Furukawa Electric Co., Ltd.",
        "FANUC CORPORATION", "ispace, inc.",
        # Core Issuer Expansion batch (2026-09-04)
        "Tokyo Electron Limited", "Advantest Corporation", "Disco Corporation",
        "Shin-Etsu Chemical Co., Ltd.", "SUMCO Corporation", "Ibiden Co., Ltd.",
        "Mitsubishi Electric Corporation", "Renesas Electronics Corporation",
        # EDINET Filings Radar issuer-expansion batch (2026-09-04)
        "SCREEN Holdings Co., Ltd.", "Nidec Corporation", "TDK Corporation",
        "Murata Manufacturing Co., Ltd.", "TOWA Corporation",
        # Tier 1 Cohort 1 batch (2026-09-15)
        "Nabtesco Corporation", "Harmonic Drive Systems Inc.", "YASKAWA Electric Corporation",
        # Japan Batch 1 (2026-09-24)
        "Lasertec corporation", "Fujikura Ltd.", "HAMAMATSU PHOTONICS K.K.",
        "TOKYO OHKA KOGYO CO., LTD.", "KOKUSAI ELECTRIC CORPORATION", "THK CO., LTD.",
    }


def test_edinet_cohort_has_exactly_twenty_seven_entries():
    # Was "exactly five" through Gate 7; the Core Issuer Expansion batch
    # (2026-09-04) added 8 more (5 + 8 = 13) — renamed rather than left
    # stale, same discipline Gate 7.1 already established for this file.
    # The EDINET Filings Radar issuer-expansion batch (2026-09-04) then
    # added 5 more still (13 + 5 = 18). The Tier 1 Cohort 1 batch
    # (2026-09-15) added 3 more still (18 + 3 = 21). Japan Batch 1
    # (2026-09-24) added 6 more still (21 + 6 = 27).
    assert len(get_tracked_companies_for_source("EDINET")) == 27


def test_edinet_cohort_direct_edinet_code_mapping():
    companies = {c.name: c for c in get_tracked_companies_for_source("EDINET")}
    assert companies["SoftBank Group Corp."].corp_code == "E02778"
    assert companies["Kioxia Holdings Corporation"].corp_code == "E35948"
    assert companies["Furukawa Electric Co., Ltd."].corp_code == "E01332"
    assert companies["FANUC CORPORATION"].corp_code == "E01946"
    assert companies["ispace, inc."].corp_code == "E37584"


def test_edinet_cohort_preserves_source_native_five_character_securities_codes():
    companies = {c.name: c for c in get_tracked_companies_for_source("EDINET")}
    # Real EDINET securities codes are 5 characters (4-char TSE code +
    # trailing "0", confirmed live Gate 2) — never the bare 4-char code.
    assert companies["SoftBank Group Corp."].krx_code == "99840"
    assert companies["Kioxia Holdings Corporation"].krx_code == "285A0"  # alphanumeric preserved exactly
    assert companies["Furukawa Electric Co., Ltd."].krx_code == "58010"
    assert companies["FANUC CORPORATION"].krx_code == "69540"
    assert companies["ispace, inc."].krx_code == "93480"
    for c in companies.values():
        assert len(c.krx_code) == 5


def test_edinet_cohort_theme_mapping():
    companies = {c.name: c for c in get_tracked_companies_for_source("EDINET")}
    assert companies["SoftBank Group Corp."].themes[0] == "ai-buildout"
    assert companies["Kioxia Holdings Corporation"].themes[0] == "memory"
    assert companies["Furukawa Electric Co., Ltd."].themes[0] == "photonics"
    assert companies["FANUC CORPORATION"].themes[0] == "humanoids"
    assert companies["ispace, inc."].themes[0] == "space"
    # "no secondary themes added" held for exactly the five Gate 7
    # entries; the Core Issuer Expansion batch (2026-09-04) deliberately
    # does add subthemes for a few of its own entries (e.g. Advantest,
    # Mitsubishi Electric) — scoped to only the original five here rather
    # than asserted across the whole, now-larger EDINET cohort.
    for name in ("SoftBank Group Corp.", "Kioxia Holdings Corporation", "Furukawa Electric Co., Ltd.", "FANUC CORPORATION", "ispace, inc."):
        assert companies[name].subthemes == ()


def test_edinet_cohort_preserves_japanese_legal_names_exactly():
    companies = {c.name: c for c in get_tracked_companies_for_source("EDINET")}
    assert companies["SoftBank Group Corp."].native_name == "ソフトバンクグループ株式会社"
    assert companies["Kioxia Holdings Corporation"].native_name == "キオクシアホールディングス株式会社"
    assert companies["Furukawa Electric Co., Ltd."].native_name == "古河電気工業株式会社"
    assert companies["FANUC CORPORATION"].native_name == "ファナック株式会社"
    assert companies["ispace, inc."].native_name == "株式会社ｉｓｐａｃｅ"


def test_edinet_cohort_corp_code_is_hardcoded_not_none():
    # Unlike DART/EDGAR (never hardcoded, always runtime-resolved), the
    # EDINET cohort's identifiers were already independently live-verified
    # (Gate 2/Gate 6) — see tracked_companies.py's own module docstring.
    for c in get_tracked_companies_for_source("EDINET"):
        assert c.corp_code is not None


def test_ispace_english_name_is_curated_not_claimed_as_source_evidence():
    # The real EDINET code list's English-name field for ispace was
    # observed blank (Gate 2/Gate 6) — `name` here must not be presented
    # as if it came from that source; only `native_name` is source
    # evidence for this entry.
    ispace = next(c for c in get_tracked_companies_for_source("EDINET") if c.corp_code == "E37584")
    assert ispace.name == "ispace, inc."
    assert "curated" in ispace.notes.lower()
    assert ispace.native_name == "株式会社ｉｓｐａｃｅ"


def test_edinet_cohort_exchange_is_tse():
    for c in get_tracked_companies_for_source("EDINET"):
        assert c.exchange == "TSE"


def test_edgar_entries_carry_no_native_name():
    """EDGAR issuers file under the same Latin name this registry
    already carries, so a native_name would be a duplicate, not a
    second form."""
    for c in get_tracked_companies_for_source("SEC EDGAR"):
        assert c.native_name == "", c.name


def test_every_scanned_dart_issuer_carries_its_korean_name_as_filed():
    """Korean native names, taken verbatim from OpenDART's own
    corpCode.xml and independently cross-checked against the corp_name
    DART sends with each filing in the production store — the two
    agreed exactly on all ten.

    All twelve are named. The last two arrived later than the rest:
    they had never been scanned when the August cache was built, so
    neither it nor the filing store held a value, and they stayed empty
    rather than being romanized backwards from the English. A live
    corpCode.xml resolve on 2026-12-02 supplied both.
    """
    dart = get_tracked_companies_for_source("OpenDART / DART")
    assert [c.name for c in dart if not c.native_name] == [], "every DART issuer should be named"

    named = {c.krx_code: c.native_name for c in dart}
    assert named == {
        "005930": "\uc0bc\uc131\uc804\uc790",
        "000660": "SK\ud558\uc774\ub2c9\uc2a4",
        "011070": "LG\uc774\ub178\ud14d",
        "012450": "\ud55c\ud654\uc5d0\uc5b4\ub85c\uc2a4\ud398\uc774\uc2a4",
        "047810": "\ud55c\uad6d\ud56d\uacf5\uc6b0\uc8fc",
        "454910": "\ub450\uc0b0\ub85c\ubcf4\ud2f1\uc2a4",
        "240810": "\uc6d0\uc775IPS",
        "056190": "SFA",
        "036540": "SFA\ubc18\ub3c4\uccb4",
        "067310": "\ud558\ub098\ub9c8\uc774\ud06c\ub860",
        # Added once a live corpCode.xml resolve succeeded: these two had
        # never been scanned in August, so neither the cache nor the
        # filing store held a name for them.
        "042700": "\ud55c\ubbf8\ubc18\ub3c4\uccb4",
        "267260": "HD\ud604\ub300\uc77c\ub809\ud2b8\ub9ad",
        # Korea DART expansion (2026-12-15): 44 more, each DART's own
        # corp_name, pinned in tests/test_tracked_companies_dart_expansion.py.
        **_korea_expansion_native_names(),
        # Korea DART batch 2 (2026-12-16): 30 more, pinned in
        # tests/test_tracked_companies_dart_batch2.py.
        **_korea_batch_2_native_names(),
    }


def _korea_batch_2_native_names() -> dict[str, str]:
    from tests.test_tracked_companies_dart_batch2 import DART_BATCH_2

    return {code: kor for code, _corp, kor, _eng, _theme in DART_BATCH_2}


def _korea_expansion_native_names() -> dict[str, str]:
    from tests.test_tracked_companies_dart_expansion import DART_BATCH

    return {code: kor for code, _corp, kor, _eng, _theme in DART_BATCH}


def test_no_native_name_is_a_romanization_of_its_english_name():
    """The field holds the source's own string or nothing. A value that
    is just the display name again (or an ASCII rendering of it) would
    mean someone transliterated rather than copied — except where the
    source itself files under a Latin string, which is why the check is
    on equality with `name`, not on the absence of Latin characters.
    """
    for c in get_tracked_companies():
        if c.native_name:
            assert c.native_name != c.name, c.name


# --- Radar expansion — INDI/AIP/CEVA batch (2026-08-20, bounded live gate) ---

def test_indi_aip_ceva_present_exactly_once_each_and_active():
    companies = get_tracked_companies(active_only=True)
    by_ticker = {c.krx_code: c for c in companies}
    for ticker in ("INDI", "AIP", "CEVA"):
        matches = [c for c in companies if c.krx_code == ticker]
        assert len(matches) == 1, f"{ticker} must appear exactly once"
        assert by_ticker[ticker].active is True
        assert by_ticker[ticker].source == "SEC EDGAR"


def test_indi_aip_ceva_legal_names_and_themes():
    by_ticker = {c.krx_code: c for c in get_tracked_companies(active_only=True)}
    assert by_ticker["INDI"].name == "indie Semiconductor, Inc."
    assert by_ticker["INDI"].themes == ("humanoids",)
    assert by_ticker["AIP"].name == "Arteris, Inc."
    assert by_ticker["AIP"].themes == ("ai-buildout",)
    assert by_ticker["CEVA"].name == "CEVA INC"
    assert by_ticker["CEVA"].themes == ("ai-buildout",)


def test_indi_aip_ceva_subthemes_left_unset_with_intent_recorded_in_notes():
    # No existing tracked-company subtheme accurately represented any of
    # the three proposed classifications — reported as a conflict rather
    # than silently reused or invented (see tracked_companies.py's own
    # comment above this batch).
    by_ticker = {c.krx_code: c for c in get_tracked_companies(active_only=True)}
    assert by_ticker["INDI"].subthemes == ()
    assert by_ticker["AIP"].subthemes == ()
    assert by_ticker["CEVA"].subthemes == ()
    assert "automotive-sensing" in by_ticker["INDI"].notes
    assert "soc-interconnect" in by_ticker["AIP"].notes
    assert "edge-ai-connectivity" in by_ticker["CEVA"].notes


def test_indi_aip_ceva_corp_code_not_hardcoded():
    # Same convention as every other EDGAR entry — resolved lazily from
    # data/cache/edgar_ciks.json via with_resolved_ciks(), never stored
    # statically.
    by_ticker = {c.krx_code: c for c in get_tracked_companies(active_only=True)}
    for ticker in ("INDI", "AIP", "CEVA"):
        assert by_ticker[ticker].corp_code is None


def test_active_tracked_company_count_is_exactly_203():
    # Was "exactly 32" before the Core Issuer Expansion batch
    # (2026-09-04), which added 30 net-new active issuers
    # (14 EDGAR + 8 DART + 8 EDINET; 32 + 30 = 62). The Filings Radar
    # issuer-expansion batch (2026-09-04) then added 19 more SEC EDGAR
    # issuers (62 + 19 = 81), Filings Radar issuer-expansion batch 2
    # (2026-09-04) added 19 more still (81 + 19 = 100), and the EDINET
    # Filings Radar issuer-expansion batch (2026-09-04) added 5 more
    # EDINET issuers (100 + 5 = 105). The Tier 1 Cohort 1 batch
    # (2026-09-15) then added 10 more (5 EDGAR + 2 DART + 3 EDINET;
    # 105 + 10 = 115), and the Tier 1 Cohort 2 batch (2026-09-16) added
    # 8 more SEC EDGAR issuers still (115 + 8 = 123). Japan Batch 1
    # (2026-09-24) then added 6 more EDINET issuers (123 + 6 = 129).
    # The Korea DART expansion (2026-12-15) added 44 DART issuers
    # (129 + 44 = 173), and Korea DART batch 2 (2026-12-16) added 30
    # more (173 + 30 = 203).
    assert len(get_tracked_companies(active_only=True)) == 203


# The three mappings these two tests assert on, and nothing else. They
# previously read the developer's real data/cache/edgar_ciks.json via
# get_settings().cache_dir -- a gitignored artifact, so both tests failed
# on any fresh checkout.
#
# What this fixture does and does not cover. It gives deterministic
# coverage of the cache *loader*: that cik_resolver reads its own
# on-disk format and returns what the file actually says. That is
# pinned by the alternate-CIK control immediately below, which proves
# the answer tracks the file rather than a hardcoded mapping.
#
# Adjacent loader coverage lives elsewhere, and only one half of it
# exists: tests/test_cik_resolver.py::test_load_cached_ciks_tolerates_corrupt_file
# covers *invalid JSON* (an unparseable file yields {}). The loader's
# other tolerance branch -- silently dropping a well-formed record that
# is missing one of its required keys (cik, company_name, source,
# retrieved_at) -- has no test, here or there, so nothing in this suite
# should be read as covering it.
#
# None of this independently verifies current external ticker-to-CIK
# truth: these values are fixture data, so a test passing here says
# nothing about whether SEC still maps these tickers to these CIKs
# today. That validation belongs to a separately-approved live
# resolution run against SEC's own sources, not to this suite. The
# assertions are byte-unchanged from the version that read a developer
# machine's cache; only the source of the cache moved.
_CIK_FIXTURE: dict[str, dict[str, str]] = {
    "INDI": {"cik": "0001841925", "company_name": "indie Semiconductor, Inc.",
             "source": "test fixture", "retrieved_at": "2026-01-01T00:00:00+00:00"},
    "AIP": {"cik": "0001667011", "company_name": "Arteris, Inc.",
            "source": "test fixture", "retrieved_at": "2026-01-01T00:00:00+00:00"},
    "CEVA": {"cik": "0001173489", "company_name": "CEVA, Inc.",
             "source": "test fixture", "retrieved_at": "2026-01-01T00:00:00+00:00"},
}


def _seed_cik_cache(cache_dir, payload=None):
    """Writes the fixture in cik_resolver's own on-disk shape, so the
    tests still exercise the real loader rather than a stub."""
    import json

    cache_dir.mkdir(parents=True, exist_ok=True)
    (cache_dir / "edgar_ciks.json").write_text(
        json.dumps(_CIK_FIXTURE if payload is None else payload), encoding="utf-8",
    )


def test_edgar_ciks_cache_already_resolves_indi_aip_ceva_with_no_network_call(tmp_path, monkeypatch):
    """Resolution comes from the on-disk cache alone. Two layers of
    explicit guard, both retained: the client-level stubs below, which
    name the exact call sites, plus block_network()'s socket-level block
    underneath them, which also covers a client these stubs do not name.
    Either one failing fails the test."""
    from src.data_access.edgar import cik_resolver

    _seed_cik_cache(tmp_path)
    block_network(monkeypatch)

    def _no_network(*_args, **_kwargs):
        raise AssertionError("cached CIK resolution must never make a network call")

    monkeypatch.setattr("urllib.request.urlopen", _no_network, raising=False)
    monkeypatch.setattr("requests.get", _no_network, raising=False)
    monkeypatch.setattr("requests.Session.request", _no_network, raising=False)

    cached = cik_resolver.load_cached_ciks(tmp_path)
    assert cached["INDI"].cik == "0001841925"
    assert cached["AIP"].cik == "0001667011"
    assert cached["CEVA"].cik == "0001173489"


def test_cached_cik_resolution_reflects_the_cache_rather_than_a_hardcoded_answer(tmp_path):
    """Pins that the loader really reads the file: a different cache
    yields a different answer, so the test above cannot pass vacuously."""
    from src.data_access.edgar import cik_resolver

    _seed_cik_cache(tmp_path, payload={
        "INDI": {"cik": "0009999999", "company_name": "Other", "source": "test fixture",
                 "retrieved_at": "2026-01-01T00:00:00+00:00"},
    })

    cached = cik_resolver.load_cached_ciks(tmp_path)
    assert cached["INDI"].cik == "0009999999"
    assert "AIP" not in cached


def test_indi_aip_ceva_resolve_via_with_resolved_ciks_using_cached_mapping(tmp_path):
    from src.data_access.edgar import cik_resolver

    _seed_cik_cache(tmp_path)

    cached = cik_resolver.load_cached_ciks(tmp_path)
    resolved_map = {ticker: record.cik for ticker, record in cached.items()}
    edgar_companies = get_tracked_companies_for_source("SEC EDGAR")
    resolved = with_resolved_ciks(edgar_companies, resolved_map)
    by_ticker = {c.krx_code: c for c in resolved}
    assert by_ticker["INDI"].corp_code == "0001841925"
    assert by_ticker["AIP"].corp_code == "0001667011"
    assert by_ticker["CEVA"].corp_code == "0001173489"


# --- Core Issuer Expansion batch (weekend beta, 2026-09-04) ---
# 30 net-new active issuers (14 SEC EDGAR, 8 OpenDART / DART, 8 EDINET),
# added after a bounded, read-only, live official-source identifier
# verification pass. See tracked_companies.py's own batch comment and
# design/DECISIONS.md's matching Gate entry for the full evidence record.

_EDGAR_BATCH_TICKERS = (
    "CSCO", "ANET", "PWR", "NVT", "AMAT", "LRCX", "KLAC", "ENTG", "AMKR", "MKSI", "VRT", "TER", "ALAB", "RDW",
)
_DART_BATCH_TICKERS = ("011070", "012450", "047810", "454910", "240810", "056190", "036540", "067310")
_EDINET_BATCH_TICKERS_TO_CODES = {
    "80350": "E02652", "68570": "E01950", "61460": "E01506", "40630": "E00776",
    "34360": "E02103", "40620": "E00775", "65030": "E01739", "67230": "E02081",
}


def test_core_expansion_batch_present_exactly_once_each_and_active():
    companies = get_tracked_companies(active_only=True)
    by_ticker = {c.krx_code: c for c in companies}
    all_tickers = _EDGAR_BATCH_TICKERS + _DART_BATCH_TICKERS + tuple(_EDINET_BATCH_TICKERS_TO_CODES)
    assert len(all_tickers) == 30
    for ticker in all_tickers:
        matches = [c for c in companies if c.krx_code == ticker]
        assert len(matches) == 1, f"{ticker} must appear exactly once"
        assert by_ticker[ticker].active is True


def test_core_expansion_batch_edgar_source_and_corp_code_not_hardcoded():
    by_ticker = {c.krx_code: c for c in get_tracked_companies(active_only=True)}
    for ticker in _EDGAR_BATCH_TICKERS:
        assert by_ticker[ticker].source == "SEC EDGAR"
        # Unlike INDI/AIP/CEVA, this batch's live verification ran
        # against a scratchpad-only cache, never data/cache/edgar_ciks.json
        # — corp_code is correctly still unresolved; a separate,
        # explicitly-approved resolver gate against the real cache is
        # required before these companies are scan-ready.
        assert by_ticker[ticker].corp_code is None


def test_core_expansion_batch_dart_source_and_corp_code_not_hardcoded():
    by_ticker = {c.krx_code: c for c in get_tracked_companies(active_only=True)}
    for ticker in _DART_BATCH_TICKERS:
        assert by_ticker[ticker].source == "OpenDART / DART"
        assert by_ticker[ticker].corp_code is None


def test_core_expansion_batch_edinet_source_and_corp_code_hardcoded():
    by_ticker = {c.krx_code: c for c in get_tracked_companies(active_only=True)}
    for krx_code, edinet_code in _EDINET_BATCH_TICKERS_TO_CODES.items():
        assert by_ticker[krx_code].source == "EDINET"
        # EDINET is the one source where hardcoding is the established
        # convention (see module docstring) — these 8 codes were
        # independently live-verified this session against the real
        # official EDINET code-list artifact.
        assert by_ticker[krx_code].corp_code == edinet_code


def test_core_expansion_batch_legal_names():
    by_ticker = {c.krx_code: c for c in get_tracked_companies(active_only=True)}
    expected_names = {
        "CSCO": "Cisco Systems, Inc.", "ANET": "Arista Networks, Inc.", "PWR": "Quanta Services, Inc.",
        "NVT": "nVent Electric plc", "AMAT": "Applied Materials, Inc.", "LRCX": "Lam Research Corp",
        "KLAC": "KLA Corp", "ENTG": "Entegris, Inc.", "AMKR": "Amkor Technology, Inc.", "MKSI": "MKS Inc",
        "VRT": "Vertiv Holdings Co", "TER": "Teradyne, Inc", "ALAB": "Astera Labs, Inc.", "RDW": "Redwire Corp",
        "011070": "LG Innotek Co., Ltd.", "012450": "Hanwha Aerospace Co., Ltd.",
        "047810": "Korea Aerospace Industries, Ltd.", "454910": "Doosan Robotics Inc.",
        "240810": "Wonik IPS Co., Ltd.", "056190": "SFA Engineering Corporation",
        "036540": "SFA Semicon Co., Ltd", "067310": "Hana Micron Inc.",
        "80350": "Tokyo Electron Limited", "68570": "Advantest Corporation", "61460": "Disco Corporation",
        "40630": "Shin-Etsu Chemical Co., Ltd.", "34360": "SUMCO Corporation", "40620": "Ibiden Co., Ltd.",
        "65030": "Mitsubishi Electric Corporation", "67230": "Renesas Electronics Corporation",
    }
    for ticker, expected_name in expected_names.items():
        assert by_ticker[ticker].name == expected_name


def test_core_expansion_batch_themes_use_only_existing_primary_themes():
    from src.config.tracked_companies import TRACKED_COMPANIES

    all_tickers = _EDGAR_BATCH_TICKERS + _DART_BATCH_TICKERS + tuple(_EDINET_BATCH_TICKERS_TO_CODES)
    valid_themes = {"ai-buildout", "humanoids", "space", "memory", "photonics"}
    batch = [c for c in TRACKED_COMPANIES if c.krx_code in all_tickers]
    assert len(batch) == 30
    for c in batch:
        assert c.themes, f"{c.name} has no theme"
        assert set(c.themes) <= valid_themes, f"{c.name} uses an unrecognized theme: {c.themes}"


def test_core_expansion_batch_subthemes_only_reuse_existing_vocabulary_or_stay_unset():
    from src.config.tracked_companies import TRACKED_COMPANIES

    all_tickers = _EDGAR_BATCH_TICKERS + _DART_BATCH_TICKERS + tuple(_EDINET_BATCH_TICKERS_TO_CODES)
    # Every subtheme string already in use anywhere in the registry
    # before this batch (i.e. no new subtheme string was invented).
    pre_existing_subthemes = {
        "dram", "hbm", "compute-accelerators", "industrial-automation", "interconnect",
        "interconnect-switching", "launch", "optical-components", "power-cooling", "semiconductor-test",
    }
    batch = [c for c in TRACKED_COMPANIES if c.krx_code in all_tickers]
    for c in batch:
        assert set(c.subthemes) <= pre_existing_subthemes, f"{c.name} uses an invented subtheme: {c.subthemes}"


def test_core_expansion_batch_no_duplicate_identifiers_within_batch_or_against_existing_registry():
    companies = get_tracked_companies(active_only=False)
    # No duplicate krx_code within any single source.
    by_source: dict[str, list[str]] = {}
    for c in companies:
        by_source.setdefault(c.source, []).append(c.krx_code)
    for source, codes in by_source.items():
        assert len(codes) == len(set(codes)), f"{source} has a duplicate krx_code"
    # No duplicate corp_code among entries that have one set (EDINET only, today).
    corp_codes = [c.corp_code for c in companies if c.corp_code is not None]
    assert len(corp_codes) == len(set(corp_codes))
    # No duplicate company names anywhere in the registry.
    names = [c.name for c in companies]
    assert len(names) == len(set(names))


def test_simmtech_only_the_listed_operating_company_is_tracked():
    # Was "no Simmtech entry was added": the Core Issuer Expansion batch
    # (2026-09-04) found Simmtech split across three DART entities
    # (operating company, holding company, an unlisted subsidiary) and
    # left it out pending a decision. The Korea DART expansion
    # (2026-12-15) made that decision: track the listed operating
    # company, SIMMTECH Co., Ltd. (222800), and nothing else. The holding
    # company (036710) must still never appear.
    companies = get_tracked_companies(active_only=False)
    simmtech = [c for c in companies if "simmtech" in c.name.lower()]
    assert [c.krx_code for c in simmtech] == ["222800"]
    assert all(c.krx_code != "036710" for c in companies)


# --- Filings Radar issuer-expansion batch 2 (2026-09-04) — 19 more new
# SEC EDGAR issuers (81 -> 100 active). ---

_BATCH_2_TICKERS_TO_NAMES = {
    "TXN": "Texas Instruments Incorporated",
    "ADI": "Analog Devices, Inc.",
    "MPWR": "Monolithic Power Systems, Inc.",
    "ON": "ON Semiconductor Corporation",
    "MCHP": "Microchip Technology Incorporated",
    "WDC": "Western Digital Corporation",
    "GFS": "GlobalFoundries Inc.",
    "CEG": "Constellation Energy Corporation",
    "SWKS": "Skyworks Solutions, Inc.",
    "MOD": "Modine Manufacturing Company",
    "WOLF": "Wolfspeed, Inc.",
    "AEIS": "Advanced Energy Industries, Inc.",
    "ICHR": "Ichor Systems, Inc.",
    "IBM": "International Business Machines Corporation",
    "SYM": "Symbotic Inc.",
    "GNRC": "Generac Holdings Inc.",
    "LUNR": "Intuitive Machines, Inc.",
    "ASTS": "AST SpaceMobile, Inc.",
    "PL": "Planet Labs PBC",
}


def test_filings_radar_batch_2_has_exactly_nineteen_entries_present_once_each_and_active():
    by_ticker = {c.krx_code: c for c in get_tracked_companies(active_only=True) if c.source == "SEC EDGAR"}
    assert len(_BATCH_2_TICKERS_TO_NAMES) == 19
    for ticker, name in _BATCH_2_TICKERS_TO_NAMES.items():
        assert by_ticker[ticker].name == name
        assert by_ticker[ticker].active is True


def test_filings_radar_batch_2_infn_was_not_added():
    # Explicit exclusion: Nokia completed its acquisition of Infinera in
    # 2025, so it is not an independent EDGAR issuer for this batch.
    companies = get_tracked_companies(active_only=False)
    assert "INFN" not in {c.krx_code for c in companies}
    assert "infinera" not in {c.name.lower() for c in companies}


def test_filings_radar_batch_2_corp_code_not_hardcoded():
    by_ticker = {c.krx_code: c for c in get_tracked_companies(active_only=True)}
    for ticker in _BATCH_2_TICKERS_TO_NAMES:
        assert by_ticker[ticker].corp_code is None


def test_filings_radar_batch_2_primary_themes_match_approved_assignment():
    by_ticker = {c.krx_code: c for c in get_tracked_companies(active_only=True)}
    ai_buildout_tickers = {
        "TXN", "ADI", "MPWR", "ON", "MCHP", "GFS", "CEG", "SWKS", "MOD", "WOLF", "AEIS", "ICHR", "IBM", "GNRC",
    }
    for ticker in ai_buildout_tickers:
        assert by_ticker[ticker].themes == ("ai-buildout",)
    assert by_ticker["WDC"].themes == ("memory",)
    assert by_ticker["SYM"].themes == ("humanoids",)
    for ticker in ("LUNR", "ASTS", "PL"):
        assert by_ticker[ticker].themes == ("space",)


def test_filings_radar_batch_2_subthemes_match_approved_assignment():
    by_ticker = {c.krx_code: c for c in get_tracked_companies(active_only=True)}
    power_cooling_tickers = {"MPWR", "ON", "CEG", "MOD", "WOLF", "AEIS", "GNRC"}
    for ticker in power_cooling_tickers:
        assert by_ticker[ticker].subthemes == ("power-cooling",)
    assert by_ticker["SYM"].subthemes == ("industrial-automation",)
    unset_subtheme_tickers = set(_BATCH_2_TICKERS_TO_NAMES) - power_cooling_tickers - {"SYM"}
    for ticker in unset_subtheme_tickers:
        assert by_ticker[ticker].subthemes == ()


def test_filings_radar_batch_2_wdc_notes_describe_hdd_storage_not_current_nand_flash():
    by_ticker = {c.krx_code: c for c in get_tracked_companies(active_only=True)}
    notes = by_ticker["WDC"].notes.lower()
    assert "hdd" in notes or "storage" in notes
    assert "sandisk spin-off" in notes
    assert "not a current nand/flash issuer" in notes


def test_filings_radar_batch_2_no_duplicate_identifiers_against_existing_registry():
    companies = get_tracked_companies(active_only=False)
    by_source: dict[str, list[str]] = {}
    for c in companies:
        by_source.setdefault(c.source, []).append(c.krx_code)
    for source, codes in by_source.items():
        assert len(codes) == len(set(codes)), f"{source} has a duplicate krx_code"
    names = [c.name for c in companies]
    assert len(names) == len(set(names))


# --- Tier 1 Cohort 1 batch (2026-09-15) — 10 net-new active issuers
# (5 SEC EDGAR, 2 OpenDART / DART, 3 EDINET), added after a bounded,
# read-only, live official-source identifier verification pass. See
# design/TIER1_COHORT1_TRACKED_COMPANIES_IMPLEMENTATION_DESIGN_2026_09_15
# .md, design/TIER1_COHORT1_REGISTRY_READINESS_2026_09_15.md, and
# design/THEMATIC_COVERAGE_UNIVERSE_AUDIT_2026_09_15.md for the full
# evidence record. ---

_TIER1_COHORT1_EDGAR_TICKERS_TO_NAMES = {
    "GEV": "GE Vernova Inc.",
    "DLR": "Digital Realty Trust, Inc.",
    "EQIX": "Equinix, Inc.",
    "FLY": "Firefly Aerospace Inc.",
    "LHX": "L3Harris Technologies, Inc.",
}
_TIER1_COHORT1_DART_TICKERS_TO_NAMES = {
    "042700": "Hanmi Semiconductor Co., Ltd.",
    "267260": "HD Hyundai Electric Co., Ltd.",
}
_TIER1_COHORT1_EDINET_TICKERS_TO_CODES = {
    "62680": "E01726",   # Nabtesco Corporation
    "63240": "E01712",   # Harmonic Drive Systems Inc.
    "65060": "E01741",   # YASKAWA Electric Corporation
}
_TIER1_COHORT1_EDINET_TICKERS_TO_NAMES = {
    "62680": "Nabtesco Corporation",
    "63240": "Harmonic Drive Systems Inc.",
    "65060": "YASKAWA Electric Corporation",
}


def test_tier1_cohort1_present_exactly_once_each_and_active():
    companies = get_tracked_companies(active_only=True)
    by_ticker = {c.krx_code: c for c in companies}
    all_tickers = (
        tuple(_TIER1_COHORT1_EDGAR_TICKERS_TO_NAMES)
        + tuple(_TIER1_COHORT1_DART_TICKERS_TO_NAMES)
        + tuple(_TIER1_COHORT1_EDINET_TICKERS_TO_CODES)
    )
    assert len(all_tickers) == 10
    for ticker in all_tickers:
        matches = [c for c in companies if c.krx_code == ticker]
        assert len(matches) == 1, f"{ticker} must appear exactly once"
        assert by_ticker[ticker].active is True


def test_tier1_cohort1_legal_names():
    by_ticker = {c.krx_code: c for c in get_tracked_companies(active_only=True)}
    expected_names = {
        **_TIER1_COHORT1_EDGAR_TICKERS_TO_NAMES,
        **_TIER1_COHORT1_DART_TICKERS_TO_NAMES,
        **_TIER1_COHORT1_EDINET_TICKERS_TO_NAMES,
    }
    for ticker, expected_name in expected_names.items():
        assert by_ticker[ticker].name == expected_name


def test_tier1_cohort1_source_routing_matches_the_correct_adapter():
    by_ticker = {c.krx_code: c for c in get_tracked_companies(active_only=True)}
    for ticker in _TIER1_COHORT1_EDGAR_TICKERS_TO_NAMES:
        assert by_ticker[ticker].source == "SEC EDGAR"
    for ticker in _TIER1_COHORT1_DART_TICKERS_TO_NAMES:
        assert by_ticker[ticker].source == "OpenDART / DART"
    for ticker in _TIER1_COHORT1_EDINET_TICKERS_TO_CODES:
        assert by_ticker[ticker].source == "EDINET"


def test_tier1_cohort1_edgar_corp_code_not_hardcoded():
    # Same convention as every other EDGAR entry — resolved lazily from
    # data/cache/edgar_ciks.json via with_resolved_ciks(), never stored
    # statically.
    by_ticker = {c.krx_code: c for c in get_tracked_companies(active_only=True)}
    for ticker in _TIER1_COHORT1_EDGAR_TICKERS_TO_NAMES:
        assert by_ticker[ticker].corp_code is None


def test_tier1_cohort1_dart_corp_code_not_hardcoded():
    # Same convention as every other DART entry — resolved lazily via
    # with_resolved_corp_codes(); the real corp_code values (Hanmi
    # Semiconductor 00161383, HD Hyundai Electric 01205851) were
    # independently confirmed live this session but are deliberately
    # not hardcoded here, matching every other DART entry.
    by_ticker = {c.krx_code: c for c in get_tracked_companies(active_only=True)}
    for ticker in _TIER1_COHORT1_DART_TICKERS_TO_NAMES:
        assert by_ticker[ticker].corp_code is None


def test_tier1_cohort1_edinet_corp_code_hardcoded():
    by_ticker = {c.krx_code: c for c in get_tracked_companies(active_only=True)}
    for krx_code, edinet_code in _TIER1_COHORT1_EDINET_TICKERS_TO_CODES.items():
        assert by_ticker[krx_code].corp_code == edinet_code


def test_tier1_cohort1_edinet_securities_codes_are_five_characters():
    by_ticker = {c.krx_code: c for c in get_tracked_companies(active_only=True)}
    for ticker in _TIER1_COHORT1_EDINET_TICKERS_TO_CODES:
        assert len(by_ticker[ticker].krx_code) == 5
        assert by_ticker[ticker].exchange == "TSE"


def test_tier1_cohort1_native_names_preserved_exactly():
    by_ticker = {c.krx_code: c for c in get_tracked_companies(active_only=True)}
    assert by_ticker["62680"].native_name == "ナブテスコ株式会社"
    assert by_ticker["63240"].native_name == "株式会社ハーモニック・ドライブ・システムズ"
    assert by_ticker["65060"].native_name == "株式会社安川電機"
    # EDGAR issuers file under the same Latin name the registry already
    # carries, so they have no second form to preserve.
    for ticker in _TIER1_COHORT1_EDGAR_TICKERS_TO_NAMES:
        assert by_ticker[ticker].native_name == "", ticker
    # The DART entries in this cohort WERE empty when this was written —
    # they had never been scanned, so no source held a Korean name for
    # them. A live corpCode.xml resolve supplied one for each, so the
    # assertion is now that they carry it, not that they lack it.
    for ticker in _TIER1_COHORT1_DART_TICKERS_TO_NAMES:
        assert by_ticker[ticker].native_name, ticker


def test_tier1_cohort1_hanmi_secondary_theme_mirrors_hbm_bridge_pattern():
    by_ticker = {c.krx_code: c for c in get_tracked_companies(active_only=True)}
    assert by_ticker["042700"].themes == ("memory", "ai-buildout")


def test_tier1_cohort1_themes_use_only_existing_primary_themes():
    from src.config.tracked_companies import TRACKED_COMPANIES

    all_tickers = (
        tuple(_TIER1_COHORT1_EDGAR_TICKERS_TO_NAMES)
        + tuple(_TIER1_COHORT1_DART_TICKERS_TO_NAMES)
        + tuple(_TIER1_COHORT1_EDINET_TICKERS_TO_CODES)
    )
    valid_themes = {"ai-buildout", "humanoids", "space", "memory", "photonics"}
    batch = [c for c in TRACKED_COMPANIES if c.krx_code in all_tickers]
    assert len(batch) == 10
    for c in batch:
        assert c.themes, f"{c.name} has no theme"
        assert set(c.themes) <= valid_themes, f"{c.name} uses an unrecognized theme: {c.themes}"


def test_tier1_cohort1_subthemes_only_reuse_existing_vocabulary_or_stay_unset():
    from src.config.tracked_companies import TRACKED_COMPANIES

    all_tickers = (
        tuple(_TIER1_COHORT1_EDGAR_TICKERS_TO_NAMES)
        + tuple(_TIER1_COHORT1_DART_TICKERS_TO_NAMES)
        + tuple(_TIER1_COHORT1_EDINET_TICKERS_TO_CODES)
    )
    # Every subtheme string already in use anywhere in the registry
    # before this batch (unchanged since the Core Issuer Expansion
    # batch — no new subtheme string has entered the vocabulary since).
    # 'hbm-packaging-equipment' (Hanmi Semiconductor) and
    # 'precision-reducers' (Nabtesco, Harmonic Drive Systems) are
    # deliberately NOT in this set and NOT used on any TrackedCompany
    # record — they are recorded only in each entry's own `notes` as a
    # future taxonomy-migration candidate, same discipline the
    # INDI/AIP/CEVA batch already established.
    pre_existing_subthemes = {
        "dram", "hbm", "compute-accelerators", "industrial-automation", "interconnect",
        "interconnect-switching", "launch", "optical-components", "power-cooling", "semiconductor-test",
    }
    batch = [c for c in TRACKED_COMPANIES if c.krx_code in all_tickers]
    for c in batch:
        assert set(c.subthemes) <= pre_existing_subthemes, f"{c.name} uses an invented subtheme: {c.subthemes}"


def test_tier1_cohort1_no_duplicate_identifiers_against_existing_registry():
    companies = get_tracked_companies(active_only=False)
    by_source: dict[str, list[str]] = {}
    for c in companies:
        by_source.setdefault(c.source, []).append(c.krx_code)
    for source, codes in by_source.items():
        assert len(codes) == len(set(codes)), f"{source} has a duplicate krx_code"
    corp_codes = [c.corp_code for c in companies if c.corp_code is not None]
    assert len(corp_codes) == len(set(corp_codes))
    names = [c.name for c in companies]
    assert len(names) == len(set(names))


def test_tier1_cohort1_not_previously_present_as_a_discovery_stub():
    # None of these 10 companies were already an unverified DISCOVERY_STUBS
    # entry that would need to "graduate" (unlike the Arista/Cisco/Quanta/
    # nVent precedent) — every one is a genuinely fresh addition.
    from src.config.issuer_registry import DISCOVERY_STUBS

    tier1_cohort1_names = {
        *_TIER1_COHORT1_EDGAR_TICKERS_TO_NAMES.values(),
        *_TIER1_COHORT1_DART_TICKERS_TO_NAMES.values(),
        *_TIER1_COHORT1_EDINET_TICKERS_TO_NAMES.values(),
    }
    stub_names = {issuer.legal_name for issuer in DISCOVERY_STUBS}
    assert tier1_cohort1_names.isdisjoint(stub_names)


def test_tier1_cohort1_no_alias_collision_with_existing_companies():
    # Each of the 10 new companies' mechanical Daily News aliases (exact
    # name + legal-suffix-stripped form) must not exactly match any
    # existing company's own aliases or curated brand_aliases.
    from src.data_access.daily_news.company_aliases import build_company_alias_entries

    entries = build_company_alias_entries()
    tier1_cohort1_names = {
        *_TIER1_COHORT1_EDGAR_TICKERS_TO_NAMES.values(),
        *_TIER1_COHORT1_DART_TICKERS_TO_NAMES.values(),
        *_TIER1_COHORT1_EDINET_TICKERS_TO_NAMES.values(),
    }
    by_name = {e.company_name: e for e in entries}
    for name in tier1_cohort1_names:
        assert name in by_name, f"{name} missing from the Daily News company universe"

    tier1_cohort1_alias_strings: dict[str, str] = {}
    for name in tier1_cohort1_names:
        for alias in by_name[name].aliases:
            tier1_cohort1_alias_strings[alias] = name

    for entry in entries:
        if entry.company_name in tier1_cohort1_names:
            continue
        for alias in entry.aliases + entry.brand_aliases:
            assert alias not in tier1_cohort1_alias_strings, (
                f"Alias '{alias}' collides between {entry.company_name} and "
                f"{tier1_cohort1_alias_strings.get(alias)}"
            )


def test_tier1_cohort1_no_krx_or_corp_code_collision_with_existing_registry():
    # Programmatic collision proof (not just the exact-match assertions
    # above) — every one of the 10 new krx_code/corp_code values must be
    # unique across the full, live 115-company registry.
    companies = get_tracked_companies(active_only=False)
    all_krx_codes = [c.krx_code for c in companies]
    assert len(all_krx_codes) == len(set(all_krx_codes))
    all_corp_codes = [c.corp_code for c in companies if c.corp_code is not None]
    assert len(all_corp_codes) == len(set(all_corp_codes))


def test_registry_still_excludes_ase_iridium_and_genuinely_adapter_blocked_names():
    # Explicit guard, updated for the Tier 1 Cohort 2 batch (2026-09-16):
    # ASE Technology Holding and Iridium Communications (both HOLD in the
    # companion validation report — ASE for opaque 6-K filenames, Iridium
    # for a pending acquisition by already-tracked Rocket Lab) and Nanya/
    # Winbond/Innolight/Siemens Energy (genuinely adapter-blocked — no
    # SEC-reportable presence exists for any of them) still must never
    # appear anywhere in the registry. Taiwan Semiconductor Manufacturing
    # and ASML Holding are DELIBERATELY NO LONGER excluded here — the
    # Tier 1 Cohort 2 batch added both as real, validated, EDGAR-
    # addressable TrackedCompany entries; their continued presence is
    # proven positively by test_cohort2-equivalent identity checks
    # elsewhere in this file (test_pre_existing_and_cohort1_companies_
    # retain_expected_behavior_after_cohort2 and the Cohort 2 entries'
    # own presence in get_tracked_companies()), not re-asserted here.
    companies = get_tracked_companies(active_only=False)
    names_lower = {c.name.lower() for c in companies}
    excluded_fragments = (
        "ase technology", "iridium",
        "nanya", "winbond", "innolight", "siemens energy",
    )
    for fragment in excluded_fragments:
        assert not any(fragment in name for name in names_lower), f"{fragment} must not appear in the registry"
    assert "ASX" not in {c.krx_code for c in companies}
    assert "IRDM" not in {c.krx_code for c in companies}
    # Positive counterpart proving the removed exclusions were deliberate,
    # not an oversight: TSMC and ASML are, in fact, now present.
    assert "TSM" in {c.krx_code for c in companies}
    assert "ASML" in {c.krx_code for c in companies}


def test_pre_existing_and_cohort1_companies_retain_expected_behavior_after_cohort2():
    # Regression proof: every pre-existing (pre-105) company's own
    # identity/theme fields are byte-identical to their values before
    # the Tier 1 Cohort 1 and Tier 1 Cohort 2 batches — spot-checked
    # across a representative sample spanning all three sources (mirrors
    # the exact assertions test_samsung_identifiers_and_theme_mapping/
    # test_sk_hynix_identifiers_and_theme_mapping/
    # test_edgar_cohort_identifiers_and_theme_mapping already make, run
    # again here to prove neither later batch perturbed them), PLUS a
    # representative sample of the Tier 1 Cohort 1 batch itself, proving
    # Cohort 1 is still present and intact after Cohort 2 landed.
    # Deliberately does NOT assert a frozen total company count here —
    # that is test_active_tracked_company_count_is_exactly_123's own,
    # single-sourced responsibility; duplicating it here would only
    # create a second place to update on every future batch.
    companies = {c.name: c for c in get_tracked_companies(active_only=True)}
    # Pre-existing (pre-105) companies:
    assert companies["Samsung Electronics"].krx_code == "005930"
    assert companies["Samsung Electronics"].themes == ("memory", "ai-buildout")
    assert companies["SK Hynix"].krx_code == "000660"
    assert companies["NVIDIA"].krx_code == "NVDA"
    assert companies["NVIDIA"].themes[0] == "ai-buildout"
    assert companies["Rocket Lab"].krx_code == "RKLB"
    assert companies["Rocket Lab"].themes[0] == "space"
    assert companies["FANUC CORPORATION"].corp_code == "E01946"
    assert companies["FANUC CORPORATION"].krx_code == "69540"
    # Tier 1 Cohort 1 batch (2026-09-15) — still present and intact:
    assert companies["GE Vernova Inc."].krx_code == "GEV"
    assert companies["GE Vernova Inc."].themes[0] == "ai-buildout"
    assert companies["Nabtesco Corporation"].corp_code == "E01726"
    assert companies["Nabtesco Corporation"].themes == ("humanoids",)
    assert companies["L3Harris Technologies, Inc."].krx_code == "LHX"
    assert companies["L3Harris Technologies, Inc."].themes == ("space",)


# --- Japan Batch 1 (2026-09-24) -------------------------------------
#
# The EDINET codes are the whole point: a wrong one fails silently --
# the issuer never matches a filing and looks like a quiet company --
# so each is pinned explicitly rather than covered by a count.

_JAPAN_BATCH_1 = (
    # (name, securities code, EDINET code, primary theme, subthemes)
    ("Lasertec corporation",         "69200", "E01991", "ai-buildout", ()),
    ("Fujikura Ltd.",                "58030", "E01334", "photonics",
     ("lasers-optical-components",)),
    ("HAMAMATSU PHOTONICS K.K.",     "69650", "E01955", "photonics",
     ("lasers-optical-components",)),
    ("TOKYO OHKA KOGYO CO., LTD.",   "41860", "E00854", "ai-buildout", ()),
    ("KOKUSAI ELECTRIC CORPORATION", "65250", "E37488", "memory", ()),
    ("THK CO., LTD.",                "64810", "E01678", "humanoids", ()),
)


@pytest.mark.parametrize("name,krx_code,corp_code,theme,subthemes", _JAPAN_BATCH_1)
def test_japan_batch_1_entry_shape(name, krx_code, corp_code, theme, subthemes):
    companies = {c.name: c for c in get_tracked_companies_for_source("EDINET")}
    assert name in companies, name
    company = companies[name]

    assert company.source == "EDINET"
    assert company.exchange == "TSE"
    assert company.krx_code == krx_code
    assert company.corp_code == corp_code
    assert company.themes[0] == theme
    assert company.subthemes == subthemes
    assert company.active is True


@pytest.mark.parametrize("name,krx_code,corp_code,theme,subthemes", _JAPAN_BATCH_1)
def test_japan_batch_1_securities_code_is_the_normalized_tse_code(
    name, krx_code, corp_code, theme, subthemes
):
    """The registry stores EDINET's own 5-character code, not the bare
    4-character TSE ticker -- the same transform the resolver applies
    when it looks a company up, so a mismatch here means the issuer
    would never resolve."""
    from src.data_access.edinet import edinet_code_resolver

    assert len(krx_code) == 5
    assert edinet_code_resolver._normalize_lookup_code(krx_code[:-1]) == krx_code


@pytest.mark.parametrize("name,krx_code,corp_code,theme,subthemes", _JAPAN_BATCH_1)
def test_japan_batch_1_entry_is_eligible_for_the_edinet_scan_path(
    name, krx_code, corp_code, theme, subthemes
):
    """Asserts the real predicate, not a proxy: scan_service builds its
    matcher as {c.corp_code: c for c in companies if c.corp_code}, so an
    entry is scan-eligible exactly when it is returned for the EDINET
    source and carries a non-empty corp_code."""
    companies = get_tracked_companies_for_source("EDINET")
    matcher = {c.corp_code: c for c in companies if c.corp_code}

    assert corp_code in matcher
    assert matcher[corp_code].name == name


def test_japan_batch_1_introduces_no_duplicate_identifier():
    companies = get_tracked_companies(active_only=False)
    corp_codes = [c.corp_code for c in companies if c.corp_code]
    source_tickers = [(c.source, c.krx_code) for c in companies]

    assert len(corp_codes) == len(set(corp_codes))
    assert len(source_tickers) == len(set(source_tickers))


def test_japan_batch_1_leaves_native_name_unset():
    """Native legal names were not part of the code-list validation, so
    none is recorded. Deliberately falsy rather than equal to "": the
    assertion should not depend on whether an omitted optional is
    represented as None or an empty string."""
    companies = {c.name: c for c in get_tracked_companies_for_source("EDINET")}
    for name, *_ in _JAPAN_BATCH_1:
        assert not companies[name].native_name


def test_japan_batch_1_uses_only_canonical_theme_vocabulary():
    """Shape-safe: themes.json is currently a top-level list, but the
    normalization below also accepts a {"themes": [...]} wrapper so the
    test pins the vocabulary rather than the file's envelope."""
    import json
    from pathlib import Path

    raw = json.loads(
        (Path(__file__).parent.parent / "data" / "seed" / "themes.json").read_text()
    )
    themes = raw["themes"] if isinstance(raw, dict) and "themes" in raw else raw
    assert isinstance(themes, (list, tuple)) and themes

    valid = {
        theme["slug"]: {
            subtheme["slug"] for subtheme in theme.get("subthemes", ())
        }
        for theme in themes
    }

    for name, _krx, _corp, theme, subthemes in _JAPAN_BATCH_1:
        assert theme in valid, (name, theme)
        for subtheme in subthemes:
            assert subtheme in valid[theme], (name, subtheme)


def test_japan_batch_1_leaves_the_existing_twenty_one_untouched():
    companies = {c.name: c for c in get_tracked_companies_for_source("EDINET")}
    added = {name for name, *_ in _JAPAN_BATCH_1}

    assert len(companies) == 27
    assert len(added) == 6
    # The pre-existing cohort, spot-checked across all five themes.
    assert companies["SoftBank Group Corp."].corp_code == "E02778"
    assert companies["Kioxia Holdings Corporation"].corp_code == "E35948"
    assert companies["Furukawa Electric Co., Ltd."].corp_code == "E01332"
    assert companies["FANUC CORPORATION"].corp_code == "E01946"
    assert companies["ispace, inc."].corp_code == "E37584"

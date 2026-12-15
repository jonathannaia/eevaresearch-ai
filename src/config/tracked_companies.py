"""Tracked-company registry for live radar sourcing (Korea DART + SEC
EDGAR pilots).

Deliberately separate from src/models/models.py's Ticker — a
TrackedCompany is a source-configuration record ("which real company do
we scan, from which source, resolved how"), not a research/thesis
record. Shared across both pilots via the same `krx_code`/`corp_code`
field slots (reused, not renamed, per the milestone-8 decision to keep
DART's field names completely unchanged — see design/DECISIONS.md):

    source == "OpenDART / DART": krx_code = 6-digit KRX stock code,
        corp_code = DART's internal 8-digit issuer code
    source == "SEC EDGAR": krx_code = ticker, corp_code = normalized
        10-digit SEC CIK

corp_code/cik are intentionally NOT hardcoded here for DART or EDGAR —
DART's internal corp_code and SEC's CIK both need resolving against each
source's own official bulk lookup, and guessing either from memory would
break the same verify-against-real-data discipline the rest of this app
follows. DART's corp_code is resolved via
src/data_access/dart/corp_code_resolver.py; SEC's CIK is resolved via
src/data_access/edgar/cik_resolver.py (which additionally cross-checks
the resolved CIK against real submissions metadata before accepting it —
see that module's own docstring). Both cache to data/cache/ (gitignored,
never committed) — this module only defines what's known without a live
call.

EDINET pilot (Gate 7) deliberately breaks that "never hardcode" pattern
for its five entries below, and only because each value was already
independently live-verified across two separate prior gates before this
one — not guessed, not carried forward from a single source:
`corp_code` (EDINET code) and `krx_code` (here holding EDINET's own
5-character source-native securities code, e.g. "99840" — NOT the bare
4-character TSE code, and NOT the same meaning `krx_code` carries for
DART/EDGAR) both came from the real EDINET code-list artifact (Gate 2,
2026-08-17); the SoftBank Group entry's exact identifiers were further
independently confirmed against a live EDINET document-list record
(Gate 6, docID S100YGH5). No EDINET resolver cache is consulted at
runtime for these five entries — they need none.
"""
from __future__ import annotations

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class TrackedCompany:
    name: str
    exchange: str  # e.g. "KRX", "NASDAQ", "NYSE", "TSE"
    krx_code: str  # KRX stock code (DART), ticker (EDGAR), or 5-char EDINET securities code (EDINET) — see module docstring
    source: str  # "OpenDART / DART", "SEC EDGAR", or "EDINET"
    themes: tuple[str, ...]  # theme slugs (src/data_access side), primary first
    subthemes: tuple[str, ...] = ()
    active: bool = True
    notes: str = ""
    # Populated separately at runtime from each source's own resolver
    # cache — see module docstring — EXCEPT the five EDINET entries
    # below, which are hardcoded because they were already live-verified
    # (see module docstring). None means "not yet resolved."
    corp_code: str | None = None  # DART corp_code, SEC CIK (EDGAR), or EDINET code (EDINET)
    # Source-native legal name, preserved verbatim — distinct from `name`
    # (a curated display label, which may or may not itself be sourced
    # from the same place; see each EDINET entry's own `notes` for which
    # is which). Additive, default-preserving field (Gate 7).
    #
    # Populated for the EDINET cohort (Japanese, from EDINET's own code
    # list) and for every DART entry (Korean, from OpenDART's
    # own corpCode.xml). Empty for EDGAR, whose issuers file
    # under the same Latin name this registry already carries. NOTHING
    # HERE IS ROMANIZED, TRANSLITERATED OR TRANSLATED: a value is either
    # the source's own string or absent.
    native_name: str = ""


TRACKED_COMPANIES: tuple[TrackedCompany, ...] = (
    TrackedCompany(
        name="Samsung Electronics",
        exchange="KRX",
        krx_code="005930",
        source="OpenDART / DART",
        native_name="삼성전자",
        themes=("memory", "ai-buildout"),
        subthemes=("dram", "hbm", "compute-accelerators"),
        notes="Korea Memory / AI Buildout radar pilot cohort.",
    ),
    TrackedCompany(
        name="SK Hynix",
        exchange="KRX",
        krx_code="000660",
        source="OpenDART / DART",
        native_name="SK하이닉스",
        themes=("memory", "ai-buildout"),
        subthemes=("dram", "hbm"),
        notes="Korea Memory / AI Buildout radar pilot cohort.",
    ),
    # SEC EDGAR pilot cohort (milestone 8) — one company per theme,
    # approved by the user, bounded to exactly these five. `exchange`
    # here is a display label only (never used for any API call — CIK
    # resolution goes by ticker against SEC's own official mapping file),
    # based on current public listing knowledge, not independently
    # verified against a live source the way corp_code/CIK resolution is.
    TrackedCompany(
        name="NVIDIA",
        exchange="NASDAQ",
        krx_code="NVDA",
        source="SEC EDGAR",
        themes=("ai-buildout",),
        subthemes=("compute-accelerators",),
        notes="SEC EDGAR pilot cohort — AI Buildout.",
    ),
    TrackedCompany(
        name="Micron Technology",
        exchange="NASDAQ",
        krx_code="MU",
        source="SEC EDGAR",
        themes=("memory",),
        subthemes=("dram", "hbm"),
        notes="SEC EDGAR pilot cohort — Memory.",
    ),
    TrackedCompany(
        name="Coherent Corp",
        exchange="NYSE",
        krx_code="COHR",
        source="SEC EDGAR",
        themes=("photonics",),
        subthemes=("optical-components", "interconnect"),
        notes="SEC EDGAR pilot cohort — Photonics.",
    ),
    TrackedCompany(
        name="Rockwell Automation",
        exchange="NYSE",
        krx_code="ROK",
        source="SEC EDGAR",
        themes=("humanoids",),
        subthemes=("industrial-automation",),
        notes="SEC EDGAR pilot cohort — Humanoids / industrial automation.",
    ),
    TrackedCompany(
        name="Rocket Lab",
        exchange="NASDAQ",
        krx_code="RKLB",
        source="SEC EDGAR",
        themes=("space",),
        subthemes=("launch",),
        notes="SEC EDGAR pilot cohort — Space.",
    ),
    # Radar expansion, Phase 1 (registry-only) — three companies added
    # after a controlled, explicitly-approved live cik_resolver.py
    # validation (2026-08-19), not a hardcoded guess. corp_code is left
    # unset here, same as every other EDGAR entry above — the CIK is
    # already resolved into data/cache/edgar_ciks.json and will populate
    # automatically via with_resolved_ciks() the next time EDGAR
    # companies are loaded, exactly like NVIDIA/Micron/Coherent/Rockwell/
    # Rocket Lab already do.
    TrackedCompany(
        name="Advanced Micro Devices",
        exchange="NASDAQ",
        krx_code="AMD",
        source="SEC EDGAR",
        themes=("ai-buildout",),
        subthemes=("compute-accelerators",),
        notes=(
            "SEC EDGAR pilot cohort — AI Buildout. CIK verified via a "
            "controlled cik_resolver.resolve_and_cache() validation, "
            "2026-08-19 (ticker cross-checked against SEC's own "
            "submissions metadata; cached CIK 0000002488)."
        ),
    ),
    TrackedCompany(
        name="SanDisk Corp",
        exchange="NASDAQ",
        krx_code="SNDK",
        source="SEC EDGAR",
        themes=("memory",),
        notes=(
            "SEC EDGAR pilot cohort — Memory. CIK verified via a "
            "controlled cik_resolver.resolve_and_cache() validation, "
            "2026-08-19 (ticker cross-checked against SEC's own "
            "submissions metadata; cached CIK 0002023554)."
        ),
    ),
    TrackedCompany(
        name="Lumentum Holdings Inc.",
        exchange="NASDAQ",
        krx_code="LITE",
        source="SEC EDGAR",
        themes=("photonics",),
        notes=(
            "SEC EDGAR pilot cohort — Photonics. CIK verified via a "
            "controlled cik_resolver.resolve_and_cache() validation, "
            "2026-08-19 (ticker cross-checked against SEC's own "
            "submissions metadata; cached CIK 0001633978)."
        ),
    ),
    # Radar expansion, Phase 1 (registry-only), second batch — four
    # companies added after a controlled, explicitly-approved live
    # cik_resolver.py validation (2026-08-19). corp_code left unset,
    # same as every other EDGAR entry above — resolves automatically via
    # with_resolved_ciks() from the already-cached CIK.
    TrackedCompany(
        name="Intel Corp.",
        exchange="NASDAQ",
        krx_code="INTC",
        source="SEC EDGAR",
        themes=("ai-buildout",),
        subthemes=("compute-accelerators",),
        notes=(
            "SEC EDGAR pilot cohort — AI Buildout. CIK verified via a "
            "controlled cik_resolver.resolve_and_cache() validation, "
            "2026-08-19 (ticker cross-checked against SEC's own "
            "submissions metadata; cached CIK 0000050863)."
        ),
    ),
    TrackedCompany(
        name="Arm Holdings plc",
        exchange="NASDAQ",
        krx_code="ARM",
        source="SEC EDGAR",
        themes=("ai-buildout",),
        subthemes=("compute-accelerators",),
        notes=(
            "SEC EDGAR pilot cohort — AI Buildout. CIK verified via a "
            "controlled cik_resolver.resolve_and_cache() validation, "
            "2026-08-19 (ticker cross-checked against SEC's own "
            "submissions metadata; cached CIK 0001973239). SEC-registered "
            "as \"ARM HOLDINGS PLC /UK\" — a UK-domiciled foreign private "
            "issuer; cross-check passed against its real submissions "
            "metadata regardless."
        ),
    ),
    TrackedCompany(
        name="Applied Optoelectronics, Inc.",
        exchange="NASDAQ",
        krx_code="AAOI",
        source="SEC EDGAR",
        themes=("photonics",),
        notes=(
            "SEC EDGAR pilot cohort — Photonics. CIK verified via a "
            "controlled cik_resolver.resolve_and_cache() validation, "
            "2026-08-19 (ticker cross-checked against SEC's own "
            "submissions metadata; cached CIK 0001158114)."
        ),
    ),
    TrackedCompany(
        name="Corning Inc.",
        exchange="NYSE",
        krx_code="GLW",
        source="SEC EDGAR",
        themes=("photonics",),
        notes=(
            "SEC EDGAR pilot cohort — Photonics. CIK verified via a "
            "controlled cik_resolver.resolve_and_cache() validation, "
            "2026-08-19 (ticker cross-checked against SEC's own "
            "submissions metadata; cached CIK 0000024741)."
        ),
    ),
    # Radar expansion, Phase 1 (registry-only), third batch — four
    # companies added after a controlled, explicitly-approved live
    # cik_resolver.py validation (2026-08-19). corp_code left unset,
    # same as every other EDGAR entry above. Subthemes deliberately left
    # unset for all four (no `subthemes=` argument given, so each
    # defaults to `()`) — a subtheme decision (e.g. "ai-infrastructure",
    # "networking-interconnect") is explicitly deferred, not guessed.
    TrackedCompany(
        name="Nebius Group N.V.",
        exchange="NASDAQ",
        krx_code="NBIS",
        source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "SEC EDGAR pilot cohort — AI Buildout. CIK verified via a "
            "controlled cik_resolver.resolve_and_cache() validation, "
            "2026-08-19 (ticker cross-checked against SEC's own "
            "submissions metadata; cached CIK 0001513845). SEC-registered "
            "as a Netherlands-domiciled N.V.; cross-check passed against "
            "its real submissions metadata regardless."
        ),
    ),
    TrackedCompany(
        name="Penguin Solutions, Inc.",
        exchange="NASDAQ",
        krx_code="PENG",
        source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "SEC EDGAR pilot cohort — AI Buildout. CIK verified via a "
            "controlled cik_resolver.resolve_and_cache() validation, "
            "2026-08-19 (ticker cross-checked against SEC's own "
            "submissions metadata; cached CIK 0001616533)."
        ),
    ),
    TrackedCompany(
        name="Marvell Technology, Inc.",
        exchange="NASDAQ",
        krx_code="MRVL",
        source="SEC EDGAR",
        themes=("photonics",),
        notes=(
            "SEC EDGAR pilot cohort — Photonics. CIK verified via a "
            "controlled cik_resolver.resolve_and_cache() validation, "
            "2026-08-19 (ticker cross-checked against SEC's own "
            "submissions metadata; cached CIK 0001835632)."
        ),
    ),
    TrackedCompany(
        name="MaxLinear, Inc.",
        exchange="NASDAQ",
        krx_code="MXL",
        source="SEC EDGAR",
        themes=("photonics",),
        notes=(
            "SEC EDGAR pilot cohort — Photonics. CIK verified via a "
            "controlled cik_resolver.resolve_and_cache() validation, "
            "2026-08-19 (ticker cross-checked against SEC's own "
            "submissions metadata; cached CIK 0001288469)."
        ),
    ),
    # Radar expansion, Phase 1 (registry-only), fourth batch — six
    # companies added after a controlled, explicitly-approved live
    # cik_resolver.py validation (2026-08-19). corp_code left unset,
    # same as every other EDGAR entry above. Subthemes deliberately
    # reuse existing data/seed/themes.json vocabulary where a real match
    # exists (interconnect-switching under photonics; compute-
    # accelerators and power-cooling under ai-buildout) rather than
    # inventing near-duplicate strings — see the theme-model audit this
    # batch was approved from. semiconductor-test is the one genuinely
    # new subtheme, added to themes.json alongside this entry.
    TrackedCompany(
        name="Nokia Corp",
        exchange="NYSE",
        krx_code="NOK",
        source="SEC EDGAR",
        themes=("photonics",),
        subthemes=("interconnect-switching",),
        notes=(
            "SEC EDGAR pilot cohort — Photonics. CIK verified via a "
            "controlled cik_resolver.resolve_and_cache() validation, "
            "2026-08-19 (ticker cross-checked against SEC's own "
            "submissions metadata; cached CIK 0000924613). SEC-registered "
            "as a Finland-domiciled entity; cross-check passed against "
            "its real submissions metadata regardless."
        ),
    ),
    TrackedCompany(
        name="Tower Semiconductor Ltd",
        exchange="NASDAQ",
        krx_code="TSEM",
        source="SEC EDGAR",
        themes=("ai-buildout",),
        subthemes=("compute-accelerators",),
        notes=(
            "SEC EDGAR pilot cohort — AI Buildout. CIK verified via a "
            "controlled cik_resolver.resolve_and_cache() validation, "
            "2026-08-19 (ticker cross-checked against SEC's own "
            "submissions metadata; cached CIK 0000928876). SEC-registered "
            "as an Israel-domiciled entity; cross-check passed against "
            "its real submissions metadata regardless."
        ),
    ),
    TrackedCompany(
        name="Aehr Test Systems",
        exchange="NASDAQ",
        krx_code="AEHR",
        source="SEC EDGAR",
        themes=("ai-buildout",),
        subthemes=("semiconductor-test",),
        notes=(
            "SEC EDGAR pilot cohort — AI Buildout. CIK verified via a "
            "controlled cik_resolver.resolve_and_cache() validation, "
            "2026-08-19 (ticker cross-checked against SEC's own "
            "submissions metadata; cached CIK 0001040470)."
        ),
    ),
    TrackedCompany(
        name="Trio-Tech International",
        exchange="NYSE American",
        krx_code="TRT",
        source="SEC EDGAR",
        themes=("ai-buildout",),
        subthemes=("semiconductor-test",),
        notes=(
            "SEC EDGAR pilot cohort — AI Buildout. CIK verified via a "
            "controlled cik_resolver.resolve_and_cache() validation, "
            "2026-08-19 (ticker cross-checked against SEC's own "
            "submissions metadata; cached CIK 0000732026)."
        ),
    ),
    TrackedCompany(
        name="Navitas Semiconductor Corp",
        exchange="NASDAQ",
        krx_code="NVTS",
        source="SEC EDGAR",
        themes=("ai-buildout",),
        subthemes=("power-cooling",),
        notes=(
            "SEC EDGAR pilot cohort — AI Buildout. CIK verified via a "
            "controlled cik_resolver.resolve_and_cache() validation, "
            "2026-08-19 (ticker cross-checked against SEC's own "
            "submissions metadata; cached CIK 0001821769)."
        ),
    ),
    TrackedCompany(
        name="Bloom Energy Corp",
        exchange="NYSE",
        krx_code="BE",
        source="SEC EDGAR",
        themes=("ai-buildout",),
        subthemes=("power-cooling",),
        notes=(
            "SEC EDGAR pilot cohort — AI Buildout. CIK verified via a "
            "controlled cik_resolver.resolve_and_cache() validation, "
            "2026-08-19 (ticker cross-checked against SEC's own "
            "submissions metadata; cached CIK 0001664703)."
        ),
    ),
    # EDINET (Japan) pilot cohort (Gate 7) — one company per theme,
    # `krx_code`/`corp_code` hardcoded rather than left for runtime
    # resolution because both were already independently live-verified
    # (see module docstring). `name` is a curated English display label;
    # `native_name` is the exact Japanese legal name from the real
    # EDINET code-list artifact (Gate 2, 2026-08-17) — for four of the
    # five, `name` itself is ALSO that same code list's own English
    # filer-name field (real source evidence, not a curated guess); only
    # ispace's `name` is curated, since its code-list English-name field
    # was observed blank (confirmed live, Gate 2/Gate 6) — see its own
    # note below.
    TrackedCompany(
        name="SoftBank Group Corp.",
        native_name="ソフトバンクグループ株式会社",
        exchange="TSE",
        krx_code="99840",
        source="EDINET",
        themes=("ai-buildout",),
        corp_code="E02778",
        notes=(
            "EDINET pilot cohort — AI Buildout. `name` is the EDINET code "
            "list's own English filer name (Gate 2), not curated. "
            "corp_code/krx_code confirmed live twice: Gate 2 code-list "
            "resolution and Gate 6 document-list observation (docID S100YGH5)."
        ),
    ),
    TrackedCompany(
        name="Kioxia Holdings Corporation",
        native_name="キオクシアホールディングス株式会社",
        exchange="TSE",
        krx_code="285A0",
        source="EDINET",
        themes=("memory",),
        corp_code="E35948",
        notes=(
            "EDINET pilot cohort — Memory. `name` is the EDINET code "
            "list's own English filer name (Gate 2), not curated. "
            "corp_code/krx_code confirmed live via Gate 2 code-list resolution."
        ),
    ),
    TrackedCompany(
        name="Furukawa Electric Co., Ltd.",
        native_name="古河電気工業株式会社",
        exchange="TSE",
        krx_code="58010",
        source="EDINET",
        themes=("photonics",),
        corp_code="E01332",
        notes=(
            "EDINET pilot cohort — Photonics. `name` is the EDINET code "
            "list's own English filer name (Gate 2), not curated. "
            "corp_code/krx_code confirmed live via Gate 2 code-list resolution."
        ),
    ),
    TrackedCompany(
        name="FANUC CORPORATION",
        native_name="ファナック株式会社",
        exchange="TSE",
        krx_code="69540",
        source="EDINET",
        themes=("humanoids",),
        corp_code="E01946",
        notes=(
            "EDINET pilot cohort — Humanoids / industrial automation. `name` "
            "is the EDINET code list's own English filer name (Gate 2), not "
            "curated. corp_code/krx_code confirmed live via Gate 2 code-list "
            "resolution."
        ),
    ),
    TrackedCompany(
        name="ispace, inc.",
        native_name="株式会社ｉｓｐａｃｅ",
        exchange="TSE",
        krx_code="93480",
        source="EDINET",
        themes=("space",),
        corp_code="E37584",
        notes=(
            "EDINET pilot cohort — Space. Unlike the other four EDINET "
            "entries, `name` here is a CURATED display label, not sourced "
            "from the EDINET code list — that list's English-name field for "
            "this filer was observed blank (confirmed live, Gate 2/Gate 6); "
            "`native_name` (the Japanese legal name) IS real source "
            "evidence. corp_code/krx_code confirmed live via Gate 2 "
            "code-list resolution."
        ),
    ),
    # Radar expansion — INDI/AIP/CEVA, added after a controlled,
    # explicitly-approved bounded live cik_resolver.resolve_and_cache()
    # gate (2026-08-20; exactly 4 SEC requests: one company_tickers.json
    # bulk lookup + one submissions cross-check per ticker, all three
    # resolved and cross-check-passed). corp_code left unset here, same
    # as every other EDGAR entry above — the CIK is already resolved
    # into data/cache/edgar_ciks.json and populates automatically via
    # with_resolved_ciks() the next time EDGAR companies are loaded.
    #
    # `subthemes` is left unset for all three: none of the theme/layer
    # assignments requested for this batch (automotive-sensing,
    # soc-interconnect, edge-ai-connectivity) matched an existing
    # tracked-company subtheme string closely enough to reuse without
    # misrepresenting the issuer (e.g. the existing "interconnect"
    # subtheme means optical/photonic switching fabric elsewhere in this
    # registry, not Arteris's on-chip Network-on-Chip IP) — flagged as a
    # reported conflict rather than silently reused or invented. The
    # intended subtheme and a supply-chain-layer classification are
    # recorded in each entry's own `notes` below as an explicitly
    # informal, auditable research classification — not a structured
    # registry/Issuer field in this phase (TrackedCompany/Issuer carry no
    # supply-chain-layer field of their own yet for SEED_ISSUERS entries;
    # see design/DECISIONS.md).
    TrackedCompany(
        name="indie Semiconductor, Inc.",
        exchange="NASDAQ",
        krx_code="INDI",
        source="SEC EDGAR",
        themes=("humanoids",),
        notes=(
            "SEC EDGAR pilot cohort — Humanoids. CIK verified via a "
            "controlled cik_resolver.resolve_and_cache() bounded gate, "
            "2026-08-20 (ticker cross-checked against SEC's own "
            "submissions metadata; cached CIK 0001841925). `exchange` is "
            "a display label only, not part of the live-verified gate "
            "(same convention as every other EDGAR entry above). "
            "Intended subtheme (not applied — no accurate existing match, "
            "see module docstring): automotive-sensing. Informal "
            "supply-chain-layer classification (not a structured field): "
            "edge-physical-ai, compute-hardware. Automotive sensing/"
            "perception exposure — radar, vision, in-cabin sensing, and "
            "edge processing; classification may overlap physical AI and "
            "automotive ADAS."
        ),
    ),
    TrackedCompany(
        name="Arteris, Inc.",
        exchange="NASDAQ",
        krx_code="AIP",
        source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "SEC EDGAR pilot cohort — AI Buildout. CIK verified via a "
            "controlled cik_resolver.resolve_and_cache() bounded gate, "
            "2026-08-20 (ticker cross-checked against SEC's own "
            "submissions metadata; cached CIK 0001667011). `exchange` is "
            "a display label only, not part of the live-verified gate. "
            "Intended subtheme (not applied — no accurate existing match, "
            "see module docstring): soc-interconnect. Informal "
            "supply-chain-layer classification (not a structured field): "
            "compute-hardware, software-infrastructure. Semiconductor "
            "design infrastructure — Network-on-Chip IP, SoC integration, "
            "custom silicon, and AI-chip design complexity."
        ),
    ),
    TrackedCompany(
        name="CEVA INC",
        exchange="NASDAQ",
        krx_code="CEVA",
        source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "SEC EDGAR pilot cohort — AI Buildout. CIK verified via a "
            "controlled cik_resolver.resolve_and_cache() bounded gate, "
            "2026-08-20 (ticker cross-checked against SEC's own "
            "submissions metadata; cached CIK 0001173489). `exchange` is "
            "a display label only, not part of the live-verified gate. "
            "Intended subtheme (not applied — no accurate existing match, "
            "see module docstring): edge-ai-connectivity. Informal "
            "supply-chain-layer classification (not a structured field): "
            "edge-physical-ai, software-infrastructure. Edge AI, "
            "connectivity IP, DSP, sensor fusion, and smart-edge "
            "semiconductor design."
        ),
    ),
    # Core Issuer Expansion batch (weekend beta, 2026-09-04) — 30 net-new
    # active issuers (14 SEC EDGAR, 8 OpenDART / DART, 8 EDINET), added
    # after a bounded, read-only, live official-source identifier
    # verification pass (see design/DECISIONS.md's own Gate entry and
    # verified_core_expansion_candidates.md for the full evidence record
    # of every ID below). Simmtech was deliberately excluded from this
    # batch — a real parent/holding-company/subsidiary split was found
    # across three distinct DART entities and needs a separate decision,
    # not a guess.
    #
    # EDGAR (14): corp_code left unset for every entry here, same
    # convention as every other EDGAR entry above. Unlike the INDI/AIP/
    # CEVA batch, this verification pass ran against a scratchpad-only
    # cache directory (per this batch's own explicit no-resolver-call
    # constraint), so data/cache/edgar_ciks.json does NOT yet contain
    # these CIKs — a separate, later, explicitly-approved cik_resolver.
    # resolve_and_cache() run against the real cache is still required
    # before the worker can scan these companies. The CIK recorded in
    # each entry's own notes below is this session's own live-verified
    # value (SEC company_tickers.json + submissions cross-check,
    # 2026-09-04), kept for audit traceability only — never read by any
    # pipeline from `notes`.
    TrackedCompany(
        name="Cisco Systems, Inc.", exchange="NASDAQ", krx_code="CSCO", source="SEC EDGAR",
        themes=("ai-buildout",), subthemes=("interconnect-switching",),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. CIK "
            "verified live (SEC company_tickers.json + submissions "
            "cross-check): 0000858877. `interconnect-switching` reused "
            "from the existing Nokia entry's own subtheme — same product "
            "category (networking/switching hardware), not a stretch. "
            "Already present as issuer_registry.DISCOVERY_STUBS's "
            "'stub:CSCO' (Daily-News-verified, no CIK) — that stub entry "
            "is now redundant but was left untouched per this batch's "
            "strict scope; flagged for a future cleanup decision."
        ),
    ),
    TrackedCompany(
        name="Arista Networks, Inc.", exchange="NASDAQ", krx_code="ANET", source="SEC EDGAR",
        themes=("ai-buildout",), subthemes=("interconnect-switching",),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. CIK "
            "verified live: 0001596532. `interconnect-switching` reused "
            "for the same reason as the Cisco entry above — AI-datacenter "
            "switching hardware. Already present as DISCOVERY_STUBS's "
            "'stub:ANET' (Daily-News-verified, no CIK) — now redundant, "
            "left untouched per this batch's strict scope."
        ),
    ),
    TrackedCompany(
        name="Quanta Services, Inc.", exchange="NYSE", krx_code="PWR", source="SEC EDGAR",
        themes=("ai-buildout",), subthemes=("power-cooling",),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. CIK "
            "verified live: 0001050915. `power-cooling` reused from the "
            "existing Navitas/Bloom Energy entries — grid/power "
            "infrastructure for AI datacenter buildout. Already present "
            "as DISCOVERY_STUBS's 'stub:PWR' (Daily-News-verified, no "
            "CIK) — now redundant, left untouched per this batch's "
            "strict scope."
        ),
    ),
    TrackedCompany(
        name="nVent Electric plc", exchange="NYSE", krx_code="NVT", source="SEC EDGAR",
        themes=("ai-buildout",), subthemes=("power-cooling",),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. CIK "
            "verified live: 0001720635. `power-cooling` matches the "
            "subtheme already recorded on this same company's own "
            "DISCOVERY_STUBS 'stub:NVT' entry (Daily-News-verified, no "
            "CIK) — that stub is now redundant, left untouched per this "
            "batch's strict scope. Informal supply-chain-layer "
            "classification (not a structured field): power-infrastructure, "
            "thermal-management."
        ),
    ),
    TrackedCompany(
        name="Applied Materials, Inc.", exchange="NASDAQ", krx_code="AMAT", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. CIK "
            "verified live: 0000006951. No existing subtheme accurately "
            "represents general semiconductor deposition/etch equipment "
            "(the existing `semiconductor-test` subtheme is specifically "
            "about post-fabrication device test, a different step) — "
            "left unset rather than misapplied. Informal supply-chain-"
            "layer classification (not a structured field): "
            "semiconductor-equipment."
        ),
    ),
    TrackedCompany(
        name="Lam Research Corp", exchange="NASDAQ", krx_code="LRCX", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. CIK "
            "verified live: 0000707549. Same subtheme reasoning as the "
            "Applied Materials entry above — left unset. Informal "
            "supply-chain-layer classification (not a structured field): "
            "semiconductor-equipment."
        ),
    ),
    TrackedCompany(
        name="KLA Corp", exchange="NASDAQ", krx_code="KLAC", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. CIK "
            "verified live: 0000319201. Process-control/inspection "
            "(metrology) equipment — deliberately NOT tagged "
            "`semiconductor-test` despite the superficial similarity; "
            "that existing subtheme (Aehr/Trio-Tech) specifically means "
            "post-fabrication device test, not wafer metrology, and "
            "reusing it here would misrepresent the company. Left unset. "
            "Informal supply-chain-layer classification (not a "
            "structured field): semiconductor-equipment."
        ),
    ),
    TrackedCompany(
        name="Entegris, Inc.", exchange="NASDAQ", krx_code="ENTG", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. CIK "
            "verified live: 0001101302. Specialty materials/filtration "
            "for chip manufacturing — no existing subtheme fits; left "
            "unset. Informal supply-chain-layer classification (not a "
            "structured field): semiconductor-materials."
        ),
    ),
    TrackedCompany(
        name="Amkor Technology, Inc.", exchange="NASDAQ", krx_code="AMKR", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. CIK "
            "verified live: 0001047127. Largest US-listed OSAT/advanced-"
            "packaging provider — no existing subtheme fits; left unset. "
            "Informal supply-chain-layer classification (not a "
            "structured field): advanced-packaging."
        ),
    ),
    TrackedCompany(
        name="MKS Inc", exchange="NASDAQ", krx_code="MKSI", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. "
            "Legal name confirmed live as 'MKS INC' (formerly MKS "
            "Instruments) via SEC's own company_tickers.json entry. CIK "
            "verified live: 0001049502. Process-control instrumentation/"
            "specialty gases — no existing subtheme fits; left unset. "
            "Informal supply-chain-layer classification (not a "
            "structured field): semiconductor-equipment, "
            "semiconductor-materials."
        ),
    ),
    TrackedCompany(
        name="Vertiv Holdings Co", exchange="NYSE", krx_code="VRT", source="SEC EDGAR",
        themes=("ai-buildout",), subthemes=("power-cooling",),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. CIK "
            "verified live: 0001674101. Datacenter power/cooling systems "
            "integrator — `power-cooling` reused, same as Navitas/Bloom "
            "Energy/Quanta/nVent above. Informal supply-chain-layer "
            "classification (not a structured field): "
            "power-infrastructure, thermal-management."
        ),
    ),
    TrackedCompany(
        name="Teradyne, Inc", exchange="NASDAQ", krx_code="TER", source="SEC EDGAR",
        themes=("ai-buildout", "humanoids"), subthemes=("semiconductor-test", "industrial-automation"),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout and "
            "Humanoids (two themes, mirroring Samsung's own existing "
            "combined-theme entry). CIK verified live: 0000097210. "
            "`semiconductor-test` is a direct, accurate fit (Teradyne is "
            "a major ATE/semiconductor-test-equipment maker); "
            "`industrial-automation` reused from Rockwell Automation's "
            "own entry — Teradyne owns Universal Robots and MiR "
            "(collaborative/mobile robots). Informal supply-chain-layer "
            "classification (not a structured field): "
            "semiconductor-equipment, edge-physical-ai."
        ),
    ),
    TrackedCompany(
        name="Astera Labs, Inc.", exchange="NASDAQ", krx_code="ALAB", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. CIK "
            "verified live: 0001736297. PCIe/CXL connectivity "
            "semiconductors for AI-datacenter fabric — deliberately NOT "
            "tagged `interconnect` despite the superficial match; that "
            "existing subtheme (Coherent Corp) specifically means "
            "optical/photonic interconnect fabric elsewhere in this "
            "registry (same caution the Arteris entry above already "
            "documents for its own on-chip NoC IP), and Astera Labs is "
            "electrical/protocol-layer connectivity, a different "
            "technology. Left unset. Informal supply-chain-layer "
            "classification (not a structured field): interconnect."
        ),
    ),
    TrackedCompany(
        name="Redwire Corp", exchange="NYSE", krx_code="RDW", source="SEC EDGAR",
        themes=("space",),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — Space. CIK "
            "verified live: 0001819810. Space-hardware manufacturer "
            "(distinct from Rocket Lab's own launch-provider focus) — "
            "Rocket Lab's only subtheme, `launch`, does not fit; left "
            "unset. No dedicated ontology supply-chain layer exists for "
            "space manufacturing."
        ),
    ),
    # OpenDART / DART, Korea (8): corp_code left unset, same convention
    # as Samsung/SK Hynix above — same scratchpad-only-cache caveat as
    # the EDGAR batch; a separate, later corp_code_resolver.
    # resolve_and_cache() run against the real cache is still required.
    TrackedCompany(
        name="LG Innotek Co., Ltd.", exchange="KRX", krx_code="011070", source="OpenDART / DART",
        native_name="LG이노텍",
        themes=("ai-buildout",),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. "
            "corp_code verified live (DART corpCode.xml bulk fetch, "
            "single clean match): 00105961. Camera modules/optics and IC "
            "substrates — theme assignment is a judgment call (this "
            "company's own pre-existing issuer_registry.DISCOVERY_STUBS "
            "'011070.KS' entry explicitly left `theme=None` for the same "
            "reason, calling the fit unclear); AI Buildout chosen since "
            "substrates directly feed AI-chip packaging. That stub entry "
            "is now redundant but was left untouched per this batch's "
            "strict scope; flagged for a future cleanup decision. No "
            "existing subtheme fits; left unset. Informal supply-chain-"
            "layer classification (not a structured field): "
            "advanced-packaging."
        ),
    ),
    TrackedCompany(
        name="Hanwha Aerospace Co., Ltd.", exchange="KRX", krx_code="012450", source="OpenDART / DART",
        native_name="한화에어로스페이스",
        themes=("space",),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — Space. corp_code "
            "verified live: 00126566. Fills Korea's zero-space gap. No "
            "existing subtheme fits (`launch` is Rocket Lab-specific to "
            "launch vehicles; Hanwha Aerospace is broader — space, "
            "defense, gas turbines); left unset."
        ),
    ),
    TrackedCompany(
        name="Korea Aerospace Industries, Ltd.", exchange="KRX", krx_code="047810", source="OpenDART / DART",
        native_name="한국항공우주",
        themes=("space",),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — Space. corp_code "
            "verified live: 00309503. DART's bulk file returned two raw "
            "matches for 'Korea Aerospace' — 'Korea Aerospace University "
            "Industry-Cooperation Foundation' (a university research "
            "foundation, no stock_code, not a company) was excluded; "
            "this entry is the genuine, separately-listed manufacturer "
            "(stock_code 047810). Second, independent Korean space name "
            "alongside Hanwha Aerospace. No existing subtheme fits; left "
            "unset."
        ),
    ),
    TrackedCompany(
        name="Doosan Robotics Inc.", exchange="KRX", krx_code="454910", source="OpenDART / DART",
        native_name="두산로보틱스",
        themes=("humanoids",), subthemes=("industrial-automation",),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — Humanoids. "
            "corp_code verified live: 01105153. Fills Korea's zero-"
            "humanoids gap. `industrial-automation` reused directly from "
            "Rockwell Automation's own entry — collaborative robotics is "
            "the same product category. Recently listed (high stock-code "
            "number consistent with a 2023 IPO) — verify current listing "
            "status before the first live scan."
        ),
    ),
    TrackedCompany(
        name="Wonik IPS Co., Ltd.", exchange="KRX", krx_code="240810", source="OpenDART / DART",
        native_name="원익IPS",
        themes=("ai-buildout",),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. "
            "corp_code verified live: 01135941. Fills Korea's zero-"
            "semiconductor-equipment gap (deposition/etch equipment). No "
            "existing subtheme fits; left unset. Informal supply-chain-"
            "layer classification (not a structured field): "
            "semiconductor-equipment."
        ),
    ),
    TrackedCompany(
        name="SFA Engineering Corporation", exchange="KRX", krx_code="056190", source="OpenDART / DART",
        native_name="SFA",
        themes=("ai-buildout",),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. "
            "corp_code verified live: 00358271. Display/secondary-"
            "battery/semiconductor process equipment group. Confirmed a "
            "genuinely separate legal entity from 'SFA Semicon Co., Ltd' "
            "below (different corp_code and stock_code; same corporate-"
            "group name prefix only) — not a duplicate. No existing "
            "subtheme fits; left unset. Informal supply-chain-layer "
            "classification (not a structured field): "
            "semiconductor-equipment."
        ),
    ),
    TrackedCompany(
        name="SFA Semicon Co., Ltd", exchange="KRX", krx_code="036540", source="OpenDART / DART",
        native_name="SFA반도체",
        themes=("ai-buildout",),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. "
            "corp_code verified live: 00301246. Semiconductor packaging/"
            "test (OSAT) — see the SFA Engineering entry above for the "
            "confirmed-not-a-duplicate note. `semiconductor-test` was "
            "deliberately NOT applied despite this company doing test "
            "services alongside packaging — kept consistent with the "
            "conservative choice made for KLA above, to avoid a mixed "
            "judgment call across this batch; left unset. Informal "
            "supply-chain-layer classification (not a structured field): "
            "advanced-packaging."
        ),
    ),
    TrackedCompany(
        name="Hana Micron Inc.", exchange="KRX", krx_code="067310", source="OpenDART / DART",
        native_name="하나마이크론",
        themes=("ai-buildout",),
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. "
            "corp_code verified live: 00445054. The real listed entity's "
            "registered English name has no space ('HanaMicronInc.') — "
            "an initial space-separated name search missed it and "
            "returned only two unrelated, unlisted shell entities ('Hana "
            "micron 2nd Co.,Ltd', 'Hanamicron 3rd Co.,Ltd', both "
            "stock_code empty), correctly excluded; a corrected search "
            "found the real, listed parent. No existing subtheme fits; "
            "left unset. Informal supply-chain-layer classification (not "
            "a structured field): advanced-packaging."
        ),
    ),
    # EDINET, Japan (8): corp_code hardcoded directly, matching the
    # existing five-entry EDINET exception to the "never hardcode" rule
    # (see module docstring) — each value was independently live-verified
    # this session against the real, official EDINET code-list artifact
    # (bulk fetch, 2026-09-04; 11,392 real records). krx_code holds
    # EDINET's own 5-character source-native securities code, same
    # convention as the five existing EDINET entries.
    TrackedCompany(
        name="Tokyo Electron Limited", exchange="TSE", krx_code="80350", source="EDINET",
        themes=("ai-buildout",), corp_code="E02652",
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. "
            "EDINET code and securities code verified live against the "
            "official EDINET code-list CSV (single clean match after "
            "excluding a separately-listed subsidiary, 'Tokyo Electron "
            "Device Limited', EDINET code E02955, securities code 27600 "
            "— a distinct legal entity, not this company). Japan's "
            "largest semiconductor equipment maker. No existing subtheme "
            "fits; left unset. Informal supply-chain-layer "
            "classification (not a structured field): "
            "semiconductor-equipment."
        ),
    ),
    TrackedCompany(
        name="Advantest Corporation", exchange="TSE", krx_code="68570", source="EDINET",
        themes=("ai-buildout",), subthemes=("semiconductor-test",), corp_code="E01950",
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. "
            "EDINET code/securities code verified live, single clean "
            "match. Major ATE/semiconductor-test-equipment maker — "
            "`semiconductor-test` is a direct, accurate fit."
        ),
    ),
    TrackedCompany(
        name="Disco Corporation", exchange="TSE", krx_code="61460", source="EDINET",
        themes=("ai-buildout",), corp_code="E01506",
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. "
            "EDINET code/securities code verified live, single clean "
            "match. Dicing/grinding equipment critical to advanced "
            "packaging. No existing subtheme fits; left unset. Informal "
            "supply-chain-layer classification (not a structured field): "
            "semiconductor-equipment, advanced-packaging."
        ),
    ),
    TrackedCompany(
        name="Shin-Etsu Chemical Co., Ltd.", exchange="TSE", krx_code="40630", source="EDINET",
        themes=("ai-buildout", "memory"), corp_code="E00776",
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout and "
            "Memory. EDINET code/securities code verified live, single "
            "clean match. Major silicon-wafer/specialty-materials maker "
            "— fills Japan's zero-materials-layer gap. No existing "
            "subtheme fits; left unset. Informal supply-chain-layer "
            "classification (not a structured field): "
            "semiconductor-materials."
        ),
    ),
    TrackedCompany(
        name="SUMCO Corporation", exchange="TSE", krx_code="34360", source="EDINET",
        themes=("ai-buildout", "memory"), corp_code="E02103",
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout and "
            "Memory. EDINET code/securities code verified live, single "
            "clean match. Second Japanese silicon-wafer name alongside "
            "Shin-Etsu Chemical — depth, not just breadth. No existing "
            "subtheme fits; left unset. Informal supply-chain-layer "
            "classification (not a structured field): "
            "semiconductor-materials."
        ),
    ),
    TrackedCompany(
        name="Ibiden Co., Ltd.", exchange="TSE", krx_code="40620", source="EDINET",
        themes=("ai-buildout",), corp_code="E00775",
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. "
            "EDINET code/securities code verified live, single clean "
            "match. IC-substrate maker — fills Japan's zero-packaging-"
            "layer gap. No existing subtheme fits; left unset. Informal "
            "supply-chain-layer classification (not a structured field): "
            "advanced-packaging."
        ),
    ),
    TrackedCompany(
        name="Mitsubishi Electric Corporation", exchange="TSE", krx_code="65030", source="EDINET",
        themes=("humanoids",), subthemes=("industrial-automation",), corp_code="E01739",
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — Humanoids. "
            "EDINET code/securities code verified live, single clean "
            "match. `industrial-automation` reused directly from "
            "Rockwell Automation/Doosan Robotics — factory automation/"
            "robotics is the same product category. Deepens Japan's "
            "previously single-issuer (FANUC) humanoids coverage."
        ),
    ),
    TrackedCompany(
        name="Renesas Electronics Corporation", exchange="TSE", krx_code="67230", source="EDINET",
        themes=("ai-buildout",), corp_code="E02081",
        notes=(
            "Core Issuer Expansion batch (2026-09-04) — AI Buildout. "
            "EDINET code/securities code verified live, single clean "
            "match. Deliberately NOT tagged `compute-accelerators` "
            "despite being a chipmaker — that existing subtheme (NVIDIA/"
            "AMD/Samsung/SK Hynix/Intel/Arm/Tower Semiconductor) "
            "specifically means AI/GPU-style accelerator silicon "
            "elsewhere in this registry; Renesas makes general-purpose "
            "embedded/automotive/industrial MCUs, a different product "
            "category, and reusing the tag would misrepresent it. Left "
            "unset. Informal supply-chain-layer classification (not a "
            "structured field): compute-hardware. Deepens Japan's "
            "previously single-issuer (SoftBank, a holding company) "
            "AI Buildout coverage with an actual chipmaker."
        ),
    ),
    # ============================================================
    # Filings Radar issuer-expansion batch (2026-09-04) — 19 new SEC
    # EDGAR issuers, all AI Buildout. corp_code deliberately left at its
    # default (None) for every entry below, per this module's own
    # "never hardcode a CIK" discipline — each awaits the existing,
    # separately-approved post-addition resolver/cross-check
    # (scripts/resolve_tracked_identifiers.py --source edgar), never a
    # guessed value. See design/DECISIONS.md for the full evidence/
    # rationale record this batch was approved against.
    # ============================================================
    TrackedCompany(
        name="Alphabet Inc.", exchange="NASDAQ", krx_code="GOOGL", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch (2026-09-04) — AI "
            "Buildout. Hyperscaler; AI/TPU infrastructure capex is a "
            "primary demand-side driver for this theme."
        ),
    ),
    TrackedCompany(
        name="Amazon.com, Inc.", exchange="NASDAQ", krx_code="AMZN", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch (2026-09-04) — AI "
            "Buildout. Hyperscaler (AWS); same capex-driver role as the "
            "other hyperscalers added this batch."
        ),
    ),
    TrackedCompany(
        name="Microsoft Corporation", exchange="NASDAQ", krx_code="MSFT", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch (2026-09-04) — AI "
            "Buildout. Hyperscaler (Azure); same capex-driver role as "
            "the other hyperscalers added this batch."
        ),
    ),
    TrackedCompany(
        name="Meta Platforms, Inc.", exchange="NASDAQ", krx_code="META", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch (2026-09-04) — AI "
            "Buildout. Hyperscaler-scale AI infrastructure capex; same "
            "capex-driver role as the other hyperscalers added this "
            "batch."
        ),
    ),
    TrackedCompany(
        name="Oracle Corporation", exchange="NYSE", krx_code="ORCL", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch (2026-09-04) — AI "
            "Buildout. Cloud/AI infrastructure (OCI) capex driver."
        ),
    ),
    TrackedCompany(
        name="Broadcom Inc.", exchange="NASDAQ", krx_code="AVGO", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch (2026-09-04) — AI "
            "Buildout. Custom AI ASICs and networking silicon; direct "
            "peer of already-tracked MRVL/NVDA. Taxonomy-consistency "
            "correction (2026-09-04): the `interconnect` subtheme "
            "originally applied here was removed — that subtheme's "
            "established usage elsewhere in this registry (Coherent "
            "Corp) specifically means optical/photonic interconnect "
            "fabric, and its explicit non-use for Astera Labs' "
            "electrical PCIe/CXL connectivity is the closer precedent "
            "for Broadcom's own networking/ASIC silicon; left unset "
            "rather than reused."
        ),
    ),
    TrackedCompany(
        name="Qualcomm Incorporated", exchange="NASDAQ", krx_code="QCOM", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch (2026-09-04) — AI "
            "Buildout. Edge/mobile AI silicon; adjacent to the existing "
            "tracked semiconductor cohort."
        ),
    ),
    TrackedCompany(
        name="Dell Technologies Inc.", exchange="NYSE", krx_code="DELL", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch (2026-09-04) — AI "
            "Buildout. AI server/infrastructure systems vendor."
        ),
    ),
    TrackedCompany(
        name="Super Micro Computer, Inc.", exchange="NASDAQ", krx_code="SMCI", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch (2026-09-04) — AI "
            "Buildout. AI server systems vendor. Single registry entry "
            "only, per this batch's explicit instruction. Note: this "
            "issuer had a public governance/audit-timeliness episode in "
            "2024 — included as a real, currently-listed EDGAR filer; "
            "the identifier resolver's own cross-check (never a "
            "guessed CIK) is unaffected by this history either way."
        ),
    ),
    TrackedCompany(
        name="Credo Technology Group Holding Ltd", exchange="NASDAQ", krx_code="CRDO", source="SEC EDGAR",
        themes=("ai-buildout",), subthemes=("interconnect",),
        notes=(
            "Filings Radar issuer-expansion batch (2026-09-04) — AI "
            "Buildout. AI data-center interconnect (AEC cables, SerDes "
            "IP, optical DSPs); direct peer of already-tracked ALAB/"
            "MRVL. Tagged `interconnect` per this batch's explicit "
            "approval; this subtheme's established usage elsewhere in "
            "this registry (Coherent Corp) means optical/photonic "
            "interconnect fabric specifically — Credo's own optical-"
            "DSP and AEC connectivity lines support the tag here, "
            "distinct from Astera Labs' electrical-only PCIe/CXL "
            "connectivity, which the tag deliberately excludes."
        ),
    ),
    TrackedCompany(
        name="Eaton Corporation plc", exchange="NYSE", krx_code="ETN", source="SEC EDGAR",
        themes=("ai-buildout",), subthemes=("power-cooling",),
        notes=(
            "Filings Radar issuer-expansion batch (2026-09-04) — AI "
            "Buildout. Data-center power infrastructure; direct peer "
            "of already-tracked NVT/VRT, same `power-cooling` subtheme."
        ),
    ),
    TrackedCompany(
        name="Cadence Design Systems, Inc.", exchange="NASDAQ", krx_code="CDNS", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch (2026-09-04) — AI "
            "Buildout. EDA tooling enabling AI chip design — an "
            "enabling, not hardware, layer of the same theme."
        ),
    ),
    TrackedCompany(
        name="Synopsys, Inc.", exchange="NASDAQ", krx_code="SNPS", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch (2026-09-04) — AI "
            "Buildout. EDA tooling enabling AI chip design — same "
            "enabling-layer rationale as Cadence, added this same "
            "batch."
        ),
    ),
    TrackedCompany(
        name="FormFactor, Inc.", exchange="NASDAQ", krx_code="FORM", source="SEC EDGAR",
        themes=("ai-buildout",), subthemes=("semiconductor-test",),
        notes=(
            "Filings Radar issuer-expansion batch (2026-09-04) — AI "
            "Buildout. Probe-card semiconductor test equipment; direct "
            "peer of already-tracked AEHR/TER, same `semiconductor-"
            "test` subtheme."
        ),
    ),
    TrackedCompany(
        name="Cohu, Inc.", exchange="NASDAQ", krx_code="COHU", source="SEC EDGAR",
        themes=("ai-buildout",), subthemes=("semiconductor-test",),
        notes=(
            "Filings Radar issuer-expansion batch (2026-09-04) — AI "
            "Buildout. Semiconductor test equipment; direct peer of "
            "already-tracked AEHR/TER, same `semiconductor-test` "
            "subtheme."
        ),
    ),
    TrackedCompany(
        name="Axcelis Technologies, Inc.", exchange="NASDAQ", krx_code="ACLS", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch (2026-09-04) — AI "
            "Buildout. Semiconductor process equipment (ion implant); "
            "peer of already-tracked AMAT/LRCX/KLAC."
        ),
    ),
    TrackedCompany(
        name="Onto Innovation Inc.", exchange="NYSE", krx_code="ONTO", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch (2026-09-04) — AI "
            "Buildout. Process-control/inspection equipment; same peer "
            "group as Axcelis, added this same batch."
        ),
    ),
    TrackedCompany(
        name="Photronics, Inc.", exchange="NASDAQ", krx_code="PLAB", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch (2026-09-04) — AI "
            "Buildout. Photomask manufacturer for semiconductor fabs; "
            "same peer group as the other equipment/test issuers added "
            "this batch."
        ),
    ),
    TrackedCompany(
        name="CoreWeave, Inc.", exchange="NASDAQ", krx_code="CRWV", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch (2026-09-04) — AI "
            "Buildout. AI/GPU cloud infrastructure provider. Note: a "
            "recent (2025) IPO with a shorter public EDGAR filing "
            "history than the rest of this batch — included as a real, "
            "currently-listed filer; the identifier resolver's own "
            "cross-check (never a guessed CIK) applies the same way "
            "regardless of filing history length."
        ),
    ),
    # ============================================================
    # Filings Radar issuer-expansion batch 2 (2026-09-04) — 19 more new
    # SEC EDGAR issuers, same conventions as the first Filings Radar
    # batch above: corp_code deliberately left at its default (None) for
    # every entry below, per this module's own "never hardcode a CIK"
    # discipline — each awaits the existing, separately-approved
    # post-addition resolver/cross-check
    # (scripts/resolve_tracked_identifiers.py --source edgar), never a
    # guessed value. `exchange` is a display label only, same convention
    # as every other EDGAR entry above — based on current public listing
    # knowledge, not independently verified against a live source.
    #
    # Infinera Corporation (INFN) was explicitly excluded from this batch
    # — Nokia completed its acquisition of Infinera in 2025, so it is no
    # longer an independent EDGAR issuer.
    # ============================================================
    TrackedCompany(
        name="Texas Instruments Incorporated", exchange="NASDAQ", krx_code="TXN", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch 2 (2026-09-04) — AI "
            "Buildout. Analog/embedded semiconductor maker; broad "
            "industrial and data-center power-management/analog exposure "
            "adjacent to the existing tracked semiconductor cohort. No "
            "existing subtheme fits generically; left unset."
        ),
    ),
    TrackedCompany(
        name="Analog Devices, Inc.", exchange="NASDAQ", krx_code="ADI", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch 2 (2026-09-04) — AI "
            "Buildout. Analog/mixed-signal semiconductor maker; direct "
            "peer of Texas Instruments, added this same batch. No "
            "existing subtheme fits generically; left unset."
        ),
    ),
    TrackedCompany(
        name="Monolithic Power Systems, Inc.", exchange="NASDAQ", krx_code="MPWR", source="SEC EDGAR",
        themes=("ai-buildout",), subthemes=("power-cooling",),
        notes=(
            "Filings Radar issuer-expansion batch 2 (2026-09-04) — AI "
            "Buildout. Power-delivery semiconductors for AI accelerators "
            "and data-center servers; `power-cooling` reused, same "
            "precedent as Navitas/Bloom Energy/Vertiv/Eaton above."
        ),
    ),
    TrackedCompany(
        name="ON Semiconductor Corporation", exchange="NASDAQ", krx_code="ON", source="SEC EDGAR",
        themes=("ai-buildout",), subthemes=("power-cooling",),
        notes=(
            "Filings Radar issuer-expansion batch 2 (2026-09-04) — AI "
            "Buildout. Power/SiC semiconductor maker; `power-cooling` "
            "reused, same precedent as Navitas/Wolfspeed-class power-"
            "silicon issuers in this registry."
        ),
    ),
    TrackedCompany(
        name="Microchip Technology Incorporated", exchange="NASDAQ", krx_code="MCHP", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch 2 (2026-09-04) — AI "
            "Buildout. Embedded microcontroller/analog semiconductor "
            "maker; broad industrial/data-center exposure. No existing "
            "subtheme fits generically; left unset."
        ),
    ),
    TrackedCompany(
        name="Western Digital Corporation", exchange="NASDAQ", krx_code="WDC", source="SEC EDGAR",
        themes=("memory",),
        notes=(
            "Filings Radar issuer-expansion batch 2 (2026-09-04) — "
            "Memory. Included for HDD/storage exposure following the "
            "2025 SanDisk spin-off, which separated Western Digital's "
            "former NAND/flash business into the already-tracked "
            "'SanDisk Corp' entry above — Western Digital itself is NOT "
            "a current NAND/flash issuer post-spin-off; this entry "
            "represents its remaining HDD/enterprise-storage business "
            "only."
        ),
    ),
    TrackedCompany(
        name="GlobalFoundries Inc.", exchange="NASDAQ", krx_code="GFS", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch 2 (2026-09-04) — AI "
            "Buildout. Specialty-node semiconductor foundry; no existing "
            "subtheme accurately represents foundry manufacturing "
            "(distinct from the equipment-vendor `semiconductor-"
            "equipment` informal classification used elsewhere); left "
            "unset."
        ),
    ),
    TrackedCompany(
        name="Constellation Energy Corporation", exchange="NASDAQ", krx_code="CEG", source="SEC EDGAR",
        themes=("ai-buildout",), subthemes=("power-cooling",),
        notes=(
            "Filings Radar issuer-expansion batch 2 (2026-09-04) — AI "
            "Buildout. Power generation/utility with direct AI-datacenter "
            "power-purchase-agreement exposure; `power-cooling` reused, "
            "same precedent as the other grid/power infrastructure "
            "issuers in this registry."
        ),
    ),
    TrackedCompany(
        name="Skyworks Solutions, Inc.", exchange="NASDAQ", krx_code="SWKS", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch 2 (2026-09-04) — AI "
            "Buildout. RF/analog semiconductor maker; broad connectivity-"
            "silicon exposure. No existing subtheme fits generically; "
            "left unset."
        ),
    ),
    TrackedCompany(
        name="Modine Manufacturing Company", exchange="NYSE", krx_code="MOD", source="SEC EDGAR",
        themes=("ai-buildout",), subthemes=("power-cooling",),
        notes=(
            "Filings Radar issuer-expansion batch 2 (2026-09-04) — AI "
            "Buildout. Thermal-management systems, including data-center "
            "liquid cooling; `power-cooling` is a direct, accurate fit."
        ),
    ),
    TrackedCompany(
        name="Wolfspeed, Inc.", exchange="NYSE", krx_code="WOLF", source="SEC EDGAR",
        themes=("ai-buildout",), subthemes=("power-cooling",),
        notes=(
            "Filings Radar issuer-expansion batch 2 (2026-09-04) — AI "
            "Buildout. Silicon-carbide power semiconductor maker; "
            "`power-cooling` reused, same precedent as ON Semiconductor/"
            "Navitas power-silicon issuers above."
        ),
    ),
    TrackedCompany(
        name="Advanced Energy Industries, Inc.", exchange="NASDAQ", krx_code="AEIS", source="SEC EDGAR",
        themes=("ai-buildout",), subthemes=("power-cooling",),
        notes=(
            "Filings Radar issuer-expansion batch 2 (2026-09-04) — AI "
            "Buildout. `power-cooling` applied (correction, 2026-09-04): "
            "Advanced Energy makes power-conversion and power-delivery "
            "systems for semiconductor fabrication and data-center power "
            "infrastructure — the same power-conversion/power-delivery "
            "exposure already captured by the `power-cooling` tag "
            "elsewhere in this registry (ON Semiconductor, Navitas, "
            "Wolfspeed), not a stretch. Informal supply-chain-layer "
            "classification (not a structured field): "
            "semiconductor-equipment, power-infrastructure."
        ),
    ),
    TrackedCompany(
        name="Ichor Systems, Inc.", exchange="NASDAQ", krx_code="ICHR", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch 2 (2026-09-04) — AI "
            "Buildout. Fluid-delivery subsystems for semiconductor "
            "fabrication equipment; peer of the existing AMAT/LRCX/KLAC "
            "equipment cohort. No existing subtheme fits; left unset. "
            "Informal supply-chain-layer classification (not a "
            "structured field): semiconductor-equipment."
        ),
    ),
    TrackedCompany(
        name="International Business Machines Corporation", exchange="NYSE", krx_code="IBM", source="SEC EDGAR",
        themes=("ai-buildout",),
        notes=(
            "Filings Radar issuer-expansion batch 2 (2026-09-04) — AI "
            "Buildout. Enterprise AI infrastructure and compute systems "
            "vendor. No existing subtheme fits generically; left unset."
        ),
    ),
    TrackedCompany(
        name="Symbotic Inc.", exchange="NASDAQ", krx_code="SYM", source="SEC EDGAR",
        themes=("humanoids",), subthemes=("industrial-automation",),
        notes=(
            "Filings Radar issuer-expansion batch 2 (2026-09-04) — "
            "Humanoids. Warehouse robotics/automation systems; "
            "`industrial-automation` reused directly from Rockwell "
            "Automation/Doosan Robotics/Teradyne/Mitsubishi Electric — "
            "same product category."
        ),
    ),
    TrackedCompany(
        name="Generac Holdings Inc.", exchange="NYSE", krx_code="GNRC", source="SEC EDGAR",
        themes=("ai-buildout",), subthemes=("power-cooling",),
        notes=(
            "Filings Radar issuer-expansion batch 2 (2026-09-04) — AI "
            "Buildout. Backup power/generator systems, including "
            "data-center standby power; `power-cooling` reused, same "
            "precedent as the other grid/backup-power infrastructure "
            "issuers in this registry."
        ),
    ),
    TrackedCompany(
        name="Intuitive Machines, Inc.", exchange="NASDAQ", krx_code="LUNR", source="SEC EDGAR",
        themes=("space",),
        notes=(
            "Filings Radar issuer-expansion batch 2 (2026-09-04) — "
            "Space. Lunar-lander/space-services provider; no existing "
            "subtheme fits (`launch` is Rocket Lab-specific to launch "
            "vehicles); left unset."
        ),
    ),
    TrackedCompany(
        name="AST SpaceMobile, Inc.", exchange="NASDAQ", krx_code="ASTS", source="SEC EDGAR",
        themes=("space",),
        notes=(
            "Filings Radar issuer-expansion batch 2 (2026-09-04) — "
            "Space. Satellite direct-to-device connectivity constellation "
            "operator; no existing subtheme fits; left unset."
        ),
    ),
    TrackedCompany(
        name="Planet Labs PBC", exchange="NYSE", krx_code="PL", source="SEC EDGAR",
        themes=("space",),
        notes=(
            "Filings Radar issuer-expansion batch 2 (2026-09-04) — "
            "Space. Earth-observation satellite operator; no existing "
            "subtheme fits; left unset."
        ),
    ),
    # EDINET Filings Radar issuer-expansion batch (2026-09-04) — 5 new
    # EDINET issuers, all AI Buildout. corp_code hardcoded directly, same
    # convention as the existing 13-entry EDINET exception to the "never
    # hardcode" rule (see module docstring) — each value was independently
    # live-verified this session against the real, official EDINET code
    # list (live download via disclosure2.edinet-fsa.go.jp/weee0010.aspx,
    # 11,392 records, dated 2026-09-05). krx_code holds EDINET's own
    # 5-character source-native securities code, same convention as every
    # other EDINET entry above. No subtheme fits any of the five (broad
    # semiconductor-equipment/components/motors businesses, no clean
    # match to existing subtheme vocabulary); left unset for all five.
    TrackedCompany(
        name="SCREEN Holdings Co., Ltd.",
        native_name="株式会社ＳＣＲＥＥＮホールディングス",
        exchange="TSE", krx_code="77350", source="EDINET", corp_code="E02288",
        themes=("ai-buildout",),
        notes=(
            "EDINET Filings Radar issuer-expansion batch (2026-09-04) — "
            "AI Buildout. EDINET code and securities code verified live "
            "against the official EDINET code-list CSV (single clean "
            "match). Semiconductor equipment maker. No existing subtheme "
            "fits; left unset."
        ),
    ),
    TrackedCompany(
        name="Nidec Corporation",
        native_name="ニデック株式会社",
        exchange="TSE", krx_code="65940", source="EDINET", corp_code="E01975",
        themes=("ai-buildout",),
        notes=(
            "EDINET Filings Radar issuer-expansion batch (2026-09-04) — "
            "AI Buildout. EDINET code and securities code verified live, "
            "single clean match. Filer name confirmed live as ニデック株式会社 "
            "(\"NIDEC CORPORATION\") — the company's 2023 rename from 日本電産 "
            "is reflected in the official code list. `power-cooling` was "
            "considered (Nidec makes data-center cooling fans) but left "
            "unset — that is a minority segment of a much broader motors "
            "business (EVs, appliances, precision motors), the same "
            "left-unset judgment already applied to AMAT/LRCX above rather "
            "than a direct fit like Modine's."
        ),
    ),
    TrackedCompany(
        name="TDK Corporation",
        native_name="ＴＤＫ株式会社",
        exchange="TSE", krx_code="67620", source="EDINET", corp_code="E01780",
        themes=("ai-buildout",),
        notes=(
            "EDINET Filings Radar issuer-expansion batch (2026-09-04) — "
            "AI Buildout. EDINET code and securities code verified live, "
            "single clean match. Broad electronic-components maker. No "
            "existing subtheme fits; left unset."
        ),
    ),
    TrackedCompany(
        name="Murata Manufacturing Co., Ltd.",
        native_name="株式会社村田製作所",
        exchange="TSE", krx_code="69810", source="EDINET", corp_code="E01914",
        themes=("ai-buildout",),
        notes=(
            "EDINET Filings Radar issuer-expansion batch (2026-09-04) — "
            "AI Buildout. EDINET code and securities code verified live, "
            "single clean match. Broad electronic-components maker "
            "(passives). No existing subtheme fits; left unset."
        ),
    ),
    TrackedCompany(
        name="TOWA Corporation",
        native_name="ＴＯＷＡ株式会社",
        exchange="TSE", krx_code="63150", source="EDINET", corp_code="E01708",
        themes=("ai-buildout",),
        notes=(
            "EDINET Filings Radar issuer-expansion batch (2026-09-04) — "
            "AI Buildout. EDINET code and securities code verified live, "
            "single clean match. Semiconductor packaging/molding "
            "equipment maker. No existing subtheme fits; left unset. "
            "Informal supply-chain-layer classification (not a "
            "structured field): advanced-packaging."
        ),
    ),
    # Tier 1 Cohort 1 batch (2026-09-15) — 10 net-new active issuers (5
    # SEC EDGAR, 2 OpenDART / DART, 3 EDINET), added after a bounded,
    # read-only, live official-source identifier verification pass. See
    # design/TIER1_COHORT1_TRACKED_COMPANIES_IMPLEMENTATION_DESIGN_2026_09_15
    # .md, design/TIER1_COHORT1_REGISTRY_READINESS_2026_09_15.md, and
    # design/THEMATIC_COVERAGE_UNIVERSE_AUDIT_2026_09_15.md for the full
    # evidence record.
    TrackedCompany(
        name="Hanmi Semiconductor Co., Ltd.",
        exchange="KRX",
        krx_code="042700",
        source="OpenDART / DART",
        native_name="한미반도체",
        themes=("memory", "ai-buildout"),
        subthemes=(),
        notes=(
            "Tier 1 Cohort 1 batch (2026-09-15) — Memory / HBM thermal-"
            "compression bonding equipment, ~80% reported global share in "
            "this equipment category (trade press, TheElec/TrendForce, not "
            "independently re-verified). Secondary ai-buildout theme "
            "mirrors the existing SK Hynix/Samsung Electronics HBM-bridge "
            "pattern. DART corp_code independently confirmed live this "
            "session as 00161383 (2026-09-15, via DartClient."
            "fetch_all_corp_codes() against the real bulk corpCode.xml "
            "endpoint) — a cross-check value only; corp_code left "
            "unresolved here per the existing DART-entry convention (all "
            "current DART entries leave it None, resolved lazily via "
            "with_resolved_corp_codes()). Proposed subtheme "
            "'hbm-packaging-equipment' does NOT exist in today's subtheme "
            "vocabulary and is deliberately left unset rather than "
            "invented — same 'documented, not invented' discipline "
            "already established for the INDI/AIP/CEVA batch."
        ),
    ),
    TrackedCompany(
        name="HD Hyundai Electric Co., Ltd.",
        exchange="KRX",
        krx_code="267260",
        source="OpenDART / DART",
        native_name="HD현대일렉트릭",
        themes=("ai-buildout",),
        subthemes=("power-cooling",),
        notes=(
            "Tier 1 Cohort 1 batch (2026-09-15) — AI Buildout / transformer "
            "and grid-interconnect equipment, a bottleneck for new AI-"
            "datacenter power connections (trade press, general industry "
            "observation, not a specific named contract). Renamed from "
            "\"Hyundai Electric & Energy Systems Co., Ltd.\" in March 2023 "
            "(established public profile, not independently re-verified "
            "against a primary DART filing) — DART's own corp_eng_name "
            "field confirms the current legal name. DART corp_code "
            "independently confirmed live this session as 01205851 "
            "(2026-09-15) — cross-check value only, corp_code left "
            "unresolved per convention. `power-cooling` reused as the "
            "closest existing subtheme fit (imperfect — transformers are a "
            "narrower category than this tag's current broader usage)."
        ),
    ),
    TrackedCompany(
        name="Nabtesco Corporation",
        native_name="ナブテスコ株式会社",
        exchange="TSE",
        krx_code="62680",
        source="EDINET",
        themes=("humanoids",),
        subthemes=(),
        corp_code="E01726",
        notes=(
            "Tier 1 Cohort 1 batch (2026-09-15) — Humanoids / precision "
            "reduction-gear (RV/cycloidal) manufacturer for large-joint "
            "robot actuation, reported ~60% global RV-reducer share (trade "
            "press, not independently re-verified). EDINET code and "
            "securities code independently re-confirmed live this session "
            "(2026-09-15) against the official EDINET code-list bulk file "
            "(11,389 entries). Multi-segment company — also reports rail/"
            "aircraft/construction-equipment segments; event "
            "classification should filter to the robotics-component "
            "segment specifically. Proposed subtheme 'precision-reducers' "
            "does NOT exist in today's vocabulary and is deliberately "
            "left unset."
        ),
    ),
    TrackedCompany(
        name="Harmonic Drive Systems Inc.",
        native_name="株式会社ハーモニック・ドライブ・システムズ",
        exchange="TSE",
        krx_code="63240",
        source="EDINET",
        themes=("humanoids",),
        subthemes=(),
        corp_code="E01712",
        notes=(
            "Tier 1 Cohort 1 batch (2026-09-15) — Humanoids / strain-wave "
            "(harmonic-drive) gear manufacturer, the second dominant "
            "precision-reduction technology alongside Nabtesco's RV/"
            "cycloidal gears; together the two cover nearly the entire "
            "addressable reducer market for robot-joint actuation. EDINET "
            "code and securities code confirmed live this session "
            "(2026-09-15) against the official EDINET code-list bulk "
            "file — fiscal year end 3/31, industry classification 機械 "
            "(Machinery), listed. Also serves space and semiconductor-"
            "equipment end-markets — same multi-segment event-filtering "
            "caveat as Nabtesco. Proposed subtheme 'precision-reducers' "
            "(shared with Nabtesco) does NOT exist in today's vocabulary "
            "and is deliberately left unset."
        ),
    ),
    TrackedCompany(
        name="YASKAWA Electric Corporation",
        native_name="株式会社安川電機",
        exchange="TSE",
        krx_code="65060",
        source="EDINET",
        themes=("humanoids",),
        subthemes=("industrial-automation",),
        corp_code="E01741",
        notes=(
            "Tier 1 Cohort 1 batch (2026-09-15) — Humanoids / one of the "
            "world's top-three industrial-robot OEMs and a major servo-"
            "motor/drive maker; the most surprising pre-existing single-"
            "name gap found in the coverage audit (FANUC already tracked "
            "as the registry's sole robot-OEM name; Yaskawa is a direct "
            "peer at comparable scale). EDINET code and securities code "
            "confirmed live this session (2026-09-15) — fiscal year end "
            "end-of-February, industry classification 電気機器 "
            "(Electric Machinery), listed. Two unrelated individual "
            "filers sharing the same surname (E08569, E40004) confirmed "
            "distinct by entity type (個人, 'individual', not "
            "内国法人・組合, 'domestic corporation') and absence "
            "of a stock code — no collision risk. `industrial-automation` "
            "reused (already-existing subtheme, matches Doosan Robotics/"
            "Rockwell/Symbotic/Mitsubishi Electric usage)."
        ),
    ),
    # --- Japan Batch 1 (2026-09-24) ---------------------------------
    # Issuer and securities codes resolved against the official EDINET
    # code list; English filer names preserved verbatim from it.
    # native_name is unset throughout: native legal names were not part
    # of that validation.
    TrackedCompany(
        name="Lasertec corporation",
        exchange="TSE",
        krx_code="69200",
        source="EDINET",
        themes=("ai-buildout",),
        subthemes=(),
        corp_code="E01991",
        notes=(
            "EUV photomask and blank inspection. EDINET code and "
            "securities code validated against the official EDINET "
            "code list (2026-09-24); English filer name verbatim from "
            "that list. No subtheme: inspection/metrology is distinct "
            "from `semiconductor-test`, which denotes ATE."
        ),
    ),
    TrackedCompany(
        name="Fujikura Ltd.",
        exchange="TSE",
        krx_code="58030",
        source="EDINET",
        themes=("photonics",),
        subthemes=("lasers-optical-components",),
        corp_code="E01334",
        notes=(
            "Optical fibre, cable and connectors; data-centre "
            "interconnect exposure. EDINET code and securities code "
            "validated against the official EDINET code list "
            "(2026-09-24); English filer name verbatim from that list."
        ),
    ),
    TrackedCompany(
        name="HAMAMATSU PHOTONICS K.K.",
        exchange="TSE",
        krx_code="69650",
        source="EDINET",
        themes=("photonics",),
        subthemes=("lasers-optical-components",),
        corp_code="E01955",
        notes=(
            "Photodetectors, light sources and sensing components. "
            "EDINET code and securities code validated against the "
            "official EDINET code list (2026-09-24); English filer "
            "name verbatim from that list."
        ),
    ),
    TrackedCompany(
        name="TOKYO OHKA KOGYO CO., LTD.",
        exchange="TSE",
        krx_code="41860",
        source="EDINET",
        themes=("ai-buildout",),
        subthemes=(),
        corp_code="E00854",
        notes=(
            "Photoresist and EUV process materials. Distinct from Tokyo "
            "Electron Limited (E02652). EDINET code and securities code "
            "validated against the official EDINET code list "
            "(2026-09-24); English filer name verbatim from that list. "
            "No subtheme: ai-buildout has no semiconductor-materials "
            "subtheme."
        ),
    ),
    TrackedCompany(
        name="KOKUSAI ELECTRIC CORPORATION",
        exchange="TSE",
        krx_code="65250",
        source="EDINET",
        themes=("memory",),
        subthemes=(),
        corp_code="E37488",
        notes=(
            "Batch deposition equipment for DRAM and 3D NAND. EDINET "
            "code and securities code validated against the official "
            "EDINET code list (2026-09-24); English filer name verbatim "
            "from that list. No subtheme: an equipment supplier to "
            "memory makers, so `dram`/`nand-flash` would mis-type it as "
            "a memory producer."
        ),
    ),
    TrackedCompany(
        name="THK CO., LTD.",
        exchange="TSE",
        krx_code="64810",
        source="EDINET",
        themes=("humanoids",),
        subthemes=(),
        corp_code="E01678",
        notes=(
            "Linear-motion guides and bearings; precision-motion layer "
            "alongside Nabtesco and Harmonic Drive. EDINET code and "
            "securities code validated against the official EDINET code "
            "list (2026-09-24); English filer name verbatim from that "
            "list. No subtheme: `actuators-motors` denotes actuation, "
            "not guides and bearings."
        ),
    ),
    TrackedCompany(
        name="GE Vernova Inc.",
        exchange="NYSE",
        krx_code="GEV",
        source="SEC EDGAR",
        themes=("ai-buildout",),
        subthemes=("power-cooling",),
        notes=(
            "Tier 1 Cohort 1 batch (2026-09-15) — AI Buildout / power-grid "
            "bottleneck. CIK 0001996810 confirmed live via SEC EDGAR "
            "submissions API, 2026-09-15 (standard domestic filer: 8-K, "
            "10-Q, 11-K, Form 4, SD — 2024 spin-off from General Electric). "
            "corp_code left unresolved per existing SEC EDGAR convention — "
            "requires a separate cik_resolver.resolve_and_cache() gate "
            "against data/cache/edgar_ciks.json before scan-ready."
        ),
    ),
    TrackedCompany(
        name="Digital Realty Trust, Inc.",
        exchange="NYSE",
        krx_code="DLR",
        source="SEC EDGAR",
        themes=("ai-buildout",),
        subthemes=(),
        notes=(
            "Tier 1 Cohort 1 batch (2026-09-15) — AI Buildout / datacenter "
            "infrastructure REIT, a first-order buildout-pace signal (direct "
            "development-pipeline/pre-lease disclosures) distinct from every "
            "other tracked ai-buildout name, which is a component/equipment "
            "supplier. CIK 0001297996 confirmed live, 2026-09-15 (Maryland "
            "incorporation, standard REIT filer: 8-K, 10-Q, Form 4, 424B7, "
            "Schedule 13G). No existing subtheme fits a REIT; left unset "
            "rather than reused inaccurately. corp_code left unresolved "
            "per convention."
        ),
    ),
    TrackedCompany(
        name="Equinix, Inc.",
        exchange="NASDAQ",
        krx_code="EQIX",
        source="SEC EDGAR",
        themes=("ai-buildout",),
        subthemes=(),
        notes=(
            "Tier 1 Cohort 1 batch (2026-09-15) — AI Buildout / colocation "
            "and interconnection REIT, recommended alongside Digital Realty "
            "(DLR) deliberately, for interconnection-specific disclosure "
            "coverage rather than as a duplicate signal. CIK 0001101239 "
            "confirmed live, 2026-09-15 (Delaware incorporation, standard "
            "REIT filer: 8-K, 424B2, 424B5, Form 4/144). No subtheme fits; "
            "left unset. corp_code left unresolved per convention."
        ),
    ),
    TrackedCompany(
        name="Firefly Aerospace Inc.",
        exchange="NASDAQ",
        krx_code="FLY",
        source="SEC EDGAR",
        themes=("space",),
        subthemes=("launch",),
        notes=(
            "Tier 1 Cohort 1 batch (2026-09-15) — Space / launch, a second, "
            "independent launch provider alongside the existing Rocket Lab "
            "(RKLB) entry for direct cadence/manifest comparison. CIK "
            "0001860160 confirmed live, 2026-09-15 (Delaware incorporation, "
            "standard domestic filer: Form 4, Schedule 13G/A, 424B3, 10-Q, "
            "8-K, Form D, Form 3 — reflects its 2025-08-07 IPO, not a "
            "foreign-filer pattern). corp_code left unresolved per "
            "convention."
        ),
    ),
    TrackedCompany(
        name="L3Harris Technologies, Inc.",
        exchange="NYSE",
        krx_code="LHX",
        source="SEC EDGAR",
        themes=("space",),
        subthemes=(),
        notes=(
            "Tier 1 Cohort 1 batch (2026-09-15) — Space / satellite payloads "
            "and space-domain-awareness systems. Multi-segment company — "
            "its much larger defense-electronics business is NOT space-"
            "specific; event classification at implementation time should "
            "not assume every 8-K is space-relevant (same caveat already "
            "applied to Nabtesco's rail/aircraft segments above). CIK "
            "0000202058 confirmed live, 2026-09-15 (Delaware incorporation, "
            "formerly \"HARRIS CORP /DE/\" prior to the 2019 Harris/L3 "
            "merger; standard domestic filer: Form 144, Form 4, Form 3, "
            "8-K, Schedule 13G/A). corp_code left unresolved per "
            "convention."
        ),
    ),
    # ============================================================
    # Tier 1 Cohort 2 batch (2026-09-16) — 8 more SEC EDGAR issuers,
    # closing the most material foundry/lithography/advanced-packaging/
    # server-manufacturing/optical-networking/humanoids-sensing/space-
    # communications gaps identified in design/COMPANY_UNIVERSE_AND_
    # SUPPLY_CHAIN_AUDIT_PLAN_2026_09_16.md and validated (identifiers
    # live-confirmed against SEC's own data.sec.gov/www.sec.gov endpoints,
    # 2026-09-16) in design/TIER1_COMPANY_COHORT2_VALIDATION_AND_
    # IMPLEMENTATION_PLAN_2026_09_16.md and design/TIER1_COHORT2_
    # IMPLEMENTATION_READINESS_2026_09_16.md. corp_code left unset for
    # every entry, same never-hardcode-a-CIK convention as every other
    # EDGAR entry above — each CIK below is recorded in `notes` only, for
    # audit-trail purposes, never read by any pipeline from `notes`.
    # No new subtheme string is introduced by this batch (per the
    # readiness report's own "minimum necessary metadata, no ontology
    # redesign" constraint) — every entry below leaves `subthemes=()`,
    # following the same established convention already used for
    # Applied Materials/Lam Research/KLA/Entegris/Nebius/Penguin
    # Solutions/Marvell/MaxLinear/Broadcom, with an informal intended
    # subtheme recorded in prose only.
    # ============================================================
    TrackedCompany(
        name="Taiwan Semiconductor Manufacturing Co Ltd",
        exchange="NYSE",
        krx_code="TSM",
        source="SEC EDGAR",
        themes=("ai-buildout",),
        subthemes=(),
        notes=(
            "Tier 1 Cohort 2 batch (2026-09-16) — AI Buildout / leading-edge "
            "logic foundry. The single largest concentration-risk bottleneck "
            "previously absent from this registry — most already-tracked "
            "fabless names (NVIDIA, AMD, Broadcom, Marvell, Qualcomm, Astera "
            "Labs, Credo, Arm-designed silicon) ultimately depend on it. CIK "
            "0001046179 confirmed live this session against SEC's own "
            "data.sec.gov submissions endpoint (most recent filing: 6-K, "
            "2026-09-10) — a 20-F/6-K foreign private issuer (Taiwan "
            "incorporation/primary TWSE listing; this NYSE ADR is the "
            "EDGAR-relevant listing). Its recurring monthly-revenue 6-K "
            "(real filename observed live this session: "
            "tsm-revenue20260910.htm) is admitted by this same batch's "
            "companion change to src/data_access/edgar/edgar_rules.py's "
            "6-K allow-list; its AGM 6-K (tsm-agmx20260604x6k.htm) and its "
            "annual 20-F both continue to behave exactly as designed, "
            "unaffected by that change. Intended informal subtheme "
            "(no accurate existing match, left unset per convention): "
            "foundry-fabrication. corp_code left unresolved per "
            "convention."
        ),
    ),
    TrackedCompany(
        name="ASML Holding N.V.",
        exchange="NASDAQ",
        krx_code="ASML",
        source="SEC EDGAR",
        themes=("ai-buildout",),
        subthemes=(),
        notes=(
            "Tier 1 Cohort 2 batch (2026-09-16) — AI Buildout / EUV "
            "lithography. Effective monopoly on EUV lithography systems — "
            "the second most concentrated bottleneck this batch closes. "
            "CIK 0000937966 confirmed live this session against SEC's own "
            "data.sec.gov submissions endpoint (most recent filing: 6-K, "
            "2026-07-15) — a 20-F/6-K foreign private issuer (Netherlands "
            "incorporation/primary Euronext Amsterdam listing; this NASDAQ "
            "ADR is the EDGAR-relevant listing). This filer's own real "
            "filenames (form6-kquarterlyfilings.htm, "
            "pressreleasefinancialresults.htm, both observed live in its "
            "most recent quarterly 6-K) are the direct evidentiary basis "
            "src/data_access/edgar/edgar_rules.py's existing 6-K allow-list "
            "terms were already built from — the highest-confidence "
            "candidate validated in this batch. Intended informal subtheme "
            "(no accurate existing match, left unset per convention): "
            "semiconductor-equipment (EUV lithography). corp_code left "
            "unresolved per convention."
        ),
    ),
    TrackedCompany(
        name="Fabrinet",
        exchange="NYSE",
        krx_code="FN",
        source="SEC EDGAR",
        themes=("photonics",),
        subthemes=(),
        notes=(
            "Tier 1 Cohort 2 batch (2026-09-16) — Photonics / optical-"
            "component packaging and assembly, closing a gap distinct "
            "from every already-tracked photonics name (all component/"
            "systems vendors, not the assembly layer). CIK 0001408710 "
            "confirmed live this session against SEC's own data.sec.gov "
            "submissions endpoint (most recent filing: Form 4, 2026-09-03; "
            "most recent 10-K: 2026-08-18) — Cayman Islands-incorporated "
            "but a standard domestic-style filer (10-K/8-K/Form 4), not a "
            "20-F/6-K foreign private issuer. Intended informal subtheme "
            "(no accurate existing match, left unset per convention): "
            "optical-packaging-assembly. corp_code left unresolved per "
            "convention."
        ),
    ),
    TrackedCompany(
        name="Ciena Corp",
        exchange="NYSE",
        krx_code="CIEN",
        source="SEC EDGAR",
        themes=("photonics",),
        subthemes=(),
        notes=(
            "Tier 1 Cohort 2 batch (2026-09-16) — Photonics / optical-"
            "networking systems, closing the dedicated networking-systems-"
            "vendor gap (existing photonics names are components/"
            "transceivers/materials, not a systems vendor). CIK 0000936395 "
            "confirmed live this session against SEC EDGAR's own company "
            "search (Maryland incorporation; standard domestic-style "
            "filer, most recent filing: Form 144, 2026-09-16). Intended "
            "informal subtheme (no accurate existing match, left unset "
            "per convention): optical-networking-systems. corp_code left "
            "unresolved per convention."
        ),
    ),
    TrackedCompany(
        name="Kulicke & Soffa Industries, Inc.",
        exchange="NASDAQ",
        krx_code="KLIC",
        source="SEC EDGAR",
        themes=("ai-buildout",),
        subthemes=(),
        notes=(
            "Tier 1 Cohort 2 batch (2026-09-16) — AI Buildout / advanced-"
            "packaging wire-bonding equipment, a direct HBM/AI-chip "
            "packaging bottleneck category. CIK 0000056978 confirmed live "
            "this session against SEC's own data.sec.gov submissions "
            "endpoint (most recent filing: Form 4, 2026-09-02; standard "
            "domestic-style filer). Intended informal subtheme (no "
            "accurate existing match, left unset per convention): "
            "advanced-packaging (wire-bonding). corp_code left unresolved "
            "per convention."
        ),
    ),
    TrackedCompany(
        name="Hewlett Packard Enterprise Company",
        exchange="NYSE",
        krx_code="HPE",
        source="SEC EDGAR",
        themes=("ai-buildout",),
        subthemes=(),
        notes=(
            "Tier 1 Cohort 2 batch (2026-09-16) — AI Buildout / AI server "
            "systems, the direct third name in the already-established "
            "server-manufacturing subcategory alongside already-tracked "
            "Dell Technologies and Super Micro Computer — not a generic "
            "AI-adjacent add. CIK 0001645590 confirmed live this session "
            "against SEC's own data.sec.gov submissions endpoint (most "
            "recent filing: Form 4, 2026-09-16; standard domestic-style "
            "filer; SEC's own data.sec.gov conformed name is 'Hewlett "
            "Packard Enterprise Co' — this entry instead uses 'Hewlett "
            "Packard Enterprise Company', matching this company's own "
            "pre-existing DISCOVERY_STUBS legal_name verbatim, so the "
            "graduation below is a true name match, not a near-duplicate). "
            "Graduates this company's own pre-existing Daily-News-only "
            "DISCOVERY_STUBS entry ('stub:HPE', Daily News source-"
            "expansion batch 5, 2026-09-13) to a real, verified "
            "TrackedCompany — that stub entry is left untouched, now "
            "redundant, same precedent already established for Quanta "
            "Services/nVent Electric/Arista Networks/Cisco Systems above. "
            "No subtheme fits (same as Dell Technologies' and Super Micro "
            "Computer's own existing entries); left unset. corp_code left "
            "unresolved per convention."
        ),
    ),
    TrackedCompany(
        name="Cognex Corp",
        exchange="NASDAQ",
        krx_code="CGNX",
        source="SEC EDGAR",
        themes=("humanoids",),
        subthemes=(),
        notes=(
            "Tier 1 Cohort 2 batch (2026-09-16) — Humanoids / machine-"
            "vision sensing, closing a layer the prior coverage audit "
            "found had zero tracked-company coverage despite being a "
            "named subtheme in the existing demo catalog "
            "(data/seed/themes.json's own 'sensors-vision'). CIK "
            "0000851205 confirmed live this session against SEC's own "
            "data.sec.gov submissions endpoint (most recent filing: Form "
            "4, 2026-08-12; standard domestic-style filer). Intended "
            "informal subtheme (no accurate existing match in "
            "TrackedCompany's own subtheme vocabulary, left unset per "
            "convention): sensors-vision. corp_code left unresolved per "
            "convention."
        ),
    ),
    TrackedCompany(
        name="Viasat, Inc.",
        exchange="NASDAQ",
        krx_code="VSAT",
        source="SEC EDGAR",
        themes=("space",),
        subthemes=(),
        notes=(
            "Tier 1 Cohort 2 batch (2026-09-16) — Space / satellite "
            "communications, closing a layer the prior coverage audit "
            "found had zero tracked-company coverage. CIK 0000797721 "
            "confirmed live this session against SEC's own data.sec.gov "
            "submissions endpoint (most recent filing: 8-K, 2026-09-15; "
            "standard domestic-style filer). Distinct from Iridium "
            "Communications (deferred — under a pending acquisition by "
            "already-tracked Rocket Lab, per the validation report's own "
            "HOLD disposition). Intended informal subtheme (no accurate "
            "existing match — the space theme's only existing subtheme, "
            "'launch', does not fit; left unset per convention): "
            "satellite-communications. corp_code left unresolved per "
            "convention."
        ),
    ),
    # Korea DART expansion batch (2026-12-15) — 44 net-new active OpenDART /
    # DART issuers. Every KRX code was checked against DART's own corp-code
    # list (corpCode.xml, fetched 2026-12-15 by the operator through
    # DartClient.fetch_all_corp_codes()); each code matched exactly one
    # listed company, the one intended. native_name is DART's corp_name,
    # copied from that output, never typed or romanized. `name` is DART's
    # corp_eng_name; where DART ran words together or wrote CO.,LTD with
    # no space, only spacing/punctuation was restored (the letters are
    # unchanged — pinned by tests/test_tracked_companies_dart_expansion.py).
    # corp_code left unset per the DART convention above; the identifier
    # resolver fills it after merge. See design/DECISIONS.md.
    TrackedCompany(
        name="Eugene Technology Co., Ltd.", exchange="KRX", krx_code="084370", source="OpenDART / DART",
        native_name="유진테크",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00531014 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name EugeneTechnologyCo.,Ltd. with spacing restored."
        ),
    ),
    TrackedCompany(
        name="JUSUNG ENGINEERING Co., Ltd.", exchange="KRX", krx_code="036930", source="OpenDART / DART",
        native_name="주성엔지니어링",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00252135 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name JUSUNG ENGINEERING Co.,Ltd. with spacing restored."
        ),
    ),
    TrackedCompany(
        name="PSK INC.", exchange="KRX", krx_code="319660", source="OpenDART / DART",
        native_name="피에스케이",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 01365825 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="Techwing, Inc.", exchange="KRX", krx_code="089030", source="OpenDART / DART",
        native_name="테크윙",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00535676 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="ZEUS Co., Ltd.", exchange="KRX", krx_code="079370", source="OpenDART / DART",
        native_name="제우스",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00442570 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name ZEUSCO.,LTD. with spacing restored."
        ),
    ),
    TrackedCompany(
        name="TES Co., Ltd.", exchange="KRX", krx_code="095610", source="OpenDART / DART",
        native_name="테스",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00524421 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name TESCO.,LTD. with spacing restored."
        ),
    ),
    TrackedCompany(
        name="Park Systems Corp.", exchange="KRX", krx_code="140860", source="OpenDART / DART",
        native_name="파크시스템스",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00244747 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="NEXTIN Inc.", exchange="KRX", krx_code="348210", source="OpenDART / DART",
        native_name="넥스틴",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 01080252 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="AUROS TECHNOLOGY, INC.", exchange="KRX", krx_code="322310", source="OpenDART / DART",
        native_name="오로스테크놀로지",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 01016479 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="HPSP Co., Ltd.", exchange="KRX", krx_code="403870", source="OpenDART / DART",
        native_name="HPSP",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 01288827 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="Advanced Process Systems Corporation", exchange="KRX", krx_code="265520", source="OpenDART / DART",
        native_name="AP시스템",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 01203808 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim. Commonly called \"AP Systems\"; DART's "
            "English name is used, so news written as \"AP Systems\" is not "
            "alias-matched yet."
        ),
    ),
    TrackedCompany(
        name="Exicon Co., Ltd.", exchange="KRX", krx_code="092870", source="OpenDART / DART",
        native_name="엑시콘",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00611736 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="UniTest Inc.", exchange="KRX", krx_code="086390", source="OpenDART / DART",
        native_name="유니테스트",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00540447 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name UniTestInc. with spacing restored."
        ),
    ),
    TrackedCompany(
        name="Global Standard Technology Co., Ltd.", exchange="KRX", krx_code="083450", source="OpenDART / DART",
        native_name="GST",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00540863 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name GlobalStandardTechnologyCo.,Ltd. with spacing "
            "restored."
        ),
    ),
    TrackedCompany(
        name="WONIK QnC CORPORATION", exchange="KRX", krx_code="074600", source="OpenDART / DART",
        native_name="원익QnC",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00468374 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="ISC Co., LTD.", exchange="KRX", krx_code="095340", source="OpenDART / DART",
        native_name="ISC",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00572905 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="LEENO Industrial Inc", exchange="KRX", krx_code="058470", source="OpenDART / DART",
        native_name="리노공업",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00369657 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="TSE Co., Ltd.", exchange="KRX", krx_code="131290", source="OpenDART / DART",
        native_name="티에스이",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00372226 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name TSE CO.,Ltd with spacing restored."
        ),
    ),
    TrackedCompany(
        name="LB SEMICON, INC.", exchange="KRX", krx_code="061970", source="OpenDART / DART",
        native_name="LB세미콘",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00412348 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="NEPES Corporation", exchange="KRX", krx_code="033640", source="OpenDART / DART",
        native_name="네패스",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00227333 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="DOOSAN TESNA Inc.", exchange="KRX", krx_code="131970", source="OpenDART / DART",
        native_name="두산테스나",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00563545 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="SAMSUNG ELECTRO-MECHANICS Co., Ltd.", exchange="KRX", krx_code="009150", source="OpenDART / DART",
        native_name="삼성전기",
        themes=("ai-buildout",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — AI Buildout. KRX code "
            "checked against DART corpCode.xml: corp_code 00126371 (cross-check "
            "value only; left unresolved per convention). English name: DART's "
            "corp_eng_name SAMSUNG ELECTRO-MECHANICS CO.,LTD with spacing "
            "restored."
        ),
    ),
    TrackedCompany(
        name="DAEDUCK ELECTRONICS Co., Ltd.", exchange="KRX", krx_code="353200", source="OpenDART / DART",
        native_name="대덕전자",
        themes=("ai-buildout",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — AI Buildout. KRX code "
            "checked against DART corpCode.xml: corp_code 01478712 (cross-check "
            "value only; left unresolved per convention). English name: DART's "
            "corp_eng_name DAEDUCK ELECTRONICS CO.,LTD with spacing restored."
        ),
    ),
    TrackedCompany(
        name="ISU PETASYS Co., Ltd.", exchange="KRX", krx_code="007660", source="OpenDART / DART",
        native_name="이수페타시스",
        themes=("ai-buildout",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — AI Buildout. KRX code "
            "checked against DART corpCode.xml: corp_code 00107613 (cross-check "
            "value only; left unresolved per convention). English name: DART's "
            "corp_eng_name ISUPETASYS CO.,LTD with spacing restored."
        ),
    ),
    TrackedCompany(
        name="SIMMTECH Co., Ltd.", exchange="KRX", krx_code="222800", source="OpenDART / DART",
        native_name="심텍",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 01095722 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim. DART holds three Simmtech entities: this "
            "one (stock_code 222800, the listed operating company), SIMMTECH "
            "HOLDINGS Co., Ltd. (036710, corp_code 00152127, its listed holding "
            "company) and GLOBAL SIMMTECH Co., Ltd. (unlisted, corp_code "
            "01279926). Only the operating company is tracked; the earlier "
            "batch's open question on the split is settled that way, not by "
            "guess."
        ),
    ),
    TrackedCompany(
        name="KOREA CIRCUIT Co., Ltd.", exchange="KRX", krx_code="007810", source="OpenDART / DART",
        native_name="코리아써키트",
        themes=("ai-buildout",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — AI Buildout. KRX code "
            "checked against DART corpCode.xml: corp_code 00152686 (cross-check "
            "value only; left unresolved per convention). English name: DART's "
            "corp_eng_name KOREA CIRCUIT CO.,LTD with spacing restored."
        ),
    ),
    TrackedCompany(
        name="Soulbrain Co., Ltd.", exchange="KRX", krx_code="357780", source="OpenDART / DART",
        native_name="솔브레인",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 01489648 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="DONGJIN SEMICHEM CO., LTD.", exchange="KRX", krx_code="005290", source="OpenDART / DART",
        native_name="동진쎄미켐",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00118804 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="Hansol Chemical Co., Ltd", exchange="KRX", krx_code="014680", source="OpenDART / DART",
        native_name="한솔케미칼",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00140955 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="ENF Technology Co., Ltd", exchange="KRX", krx_code="102710", source="OpenDART / DART",
        native_name="이엔에프테크놀로지",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00530185 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="WONIK Materials Co., Ltd.", exchange="KRX", krx_code="104830", source="OpenDART / DART",
        native_name="원익머트리얼즈",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00623661 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name WONIK Materials Co.,Ltd. with spacing restored."
        ),
    ),
    TrackedCompany(
        name="Hana Materials Inc.", exchange="KRX", krx_code="166090", source="OpenDART / DART",
        native_name="하나머티리얼즈",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00660750 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="DUKSAN HI-METAL Co., Ltd.", exchange="KRX", krx_code="077360", source="OpenDART / DART",
        native_name="덕산하이메탈",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00471068 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name DUKSANHIMETALCO.,LTD. with spacing restored."
        ),
    ),
    TrackedCompany(
        name="SKC LTD", exchange="KRX", krx_code="011790", source="OpenDART / DART",
        native_name="SKC",
        themes=("ai-buildout",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — AI Buildout. KRX code "
            "checked against DART corpCode.xml: corp_code 00139889 (cross-check "
            "value only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="LS ELECTRIC CO., LTD", exchange="KRX", krx_code="010120", source="OpenDART / DART",
        native_name="엘에스일렉트릭",
        themes=("ai-buildout",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — AI Buildout. KRX code "
            "checked against DART corpCode.xml: corp_code 00105855 (cross-check "
            "value only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="Hyosung Heavy Industries Corporation", exchange="KRX", krx_code="298040", source="OpenDART / DART",
        native_name="효성중공업",
        themes=("ai-buildout",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — AI Buildout. KRX code "
            "checked against DART corpCode.xml: corp_code 01316245 (cross-check "
            "value only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="LS Corp.", exchange="KRX", krx_code="006260", source="OpenDART / DART",
        native_name="LS",
        themes=("ai-buildout",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — AI Buildout. KRX code "
            "checked against DART corpCode.xml: corp_code 00105952 (cross-check "
            "value only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="DOOSAN ENERBILITY CO., LTD.", exchange="KRX", krx_code="034020", source="OpenDART / DART",
        native_name="두산에너빌리티",
        themes=("ai-buildout",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — AI Buildout. KRX code "
            "checked against DART corpCode.xml: corp_code 00159616 (cross-check "
            "value only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="ILJIN ELECTRIC Co., Ltd.", exchange="KRX", krx_code="103590", source="OpenDART / DART",
        native_name="일진전기",
        themes=("ai-buildout",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — AI Buildout. KRX code "
            "checked against DART corpCode.xml: corp_code 00683469 (cross-check "
            "value only; left unresolved per convention). English name: DART's "
            "corp_eng_name ILJIN ELECTRIC CO.,LTD with spacing restored."
        ),
    ),
    TrackedCompany(
        name="Taihan Cable & Solution Co., Ltd.", exchange="KRX", krx_code="001440", source="OpenDART / DART",
        native_name="대한전선",
        themes=("ai-buildout",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — AI Buildout. KRX code "
            "checked against DART corpCode.xml: corp_code 00113207 (cross-check "
            "value only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="OE Solutions Co., Ltd.", exchange="KRX", krx_code="138080", source="OpenDART / DART",
        native_name="오이솔루션",
        themes=("photonics",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Photonics. KRX code "
            "checked against DART corpCode.xml: corp_code 00571483 (cross-check "
            "value only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="Rainbow Robotics", exchange="KRX", krx_code="277810", source="OpenDART / DART",
        native_name="레인보우로보틱스",
        themes=("humanoids",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Humanoids. KRX code "
            "checked against DART corpCode.xml: corp_code 01261644 (cross-check "
            "value only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="HANWHA SYSTEMS Co., Ltd.", exchange="KRX", krx_code="272210", source="OpenDART / DART",
        native_name="한화시스템",
        themes=("space",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Space. KRX code checked "
            "against DART corpCode.xml: corp_code 00339391 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="Satrec Initiative Co., Ltd.", exchange="KRX", krx_code="099320", source="OpenDART / DART",
        native_name="쎄트렉아이",
        themes=("space",),
        notes=(
            "Korea DART expansion batch (2026-12-15) — Space. KRX code checked "
            "against DART corpCode.xml: corp_code 00449254 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name SatrecInitiativeCo.,Ltd. with spacing restored."
        ),
    ),
    TrackedCompany(
        name="PSK HOLDINGS INC.", exchange="KRX", krx_code="031980", source="OpenDART / DART",
        native_name="피에스케이홀딩스",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00208444 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name, "
            "verbatim."
        ),
    ),
    TrackedCompany(
        name="MIRAE CORPORATION", exchange="KRX", krx_code="025560", source="OpenDART / DART",
        native_name="미래산업",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00197759 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name, "
            "verbatim."
        ),
    ),
    TrackedCompany(
        name="PROTEC Co., Ltd.", exchange="KRX", krx_code="053610", source="OpenDART / DART",
        native_name="프로텍",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00325112 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name, "
            "verbatim."
        ),
    ),
    TrackedCompany(
        name="KCTECH CO., LTD", exchange="KRX", krx_code="281820", source="OpenDART / DART",
        native_name="케이씨텍",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 01261893 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name, "
            "verbatim."
        ),
    ),
    TrackedCompany(
        name="EO Technics Co., Ltd.", exchange="KRX", krx_code="039030", source="OpenDART / DART",
        native_name="이오테크닉스",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00246417 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name EO "
            "Technics CO.,LTD with spacing restored."
        ),
    ),
    TrackedCompany(
        name="FINE SEMITECH Corp.", exchange="KRX", krx_code="036810", source="OpenDART / DART",
        native_name="에프에스티",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00223434 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name, "
            "verbatim."
        ),
    ),
    TrackedCompany(
        name="S&S TECH CORPORATION", exchange="KRX", krx_code="101490", source="OpenDART / DART",
        native_name="에스앤에스텍",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00411048 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name, "
            "verbatim."
        ),
    ),
    TrackedCompany(
        name="UNION SEMICONDUCTOR EQUIPMENT Co., Ltd.", exchange="KRX", krx_code="036200", source="OpenDART / DART",
        native_name="유니셈",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00260569 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name with "
            "its doubled space and trailing semicolon removed; letters unchanged."
        ),
    ),
    TrackedCompany(
        name="TOKAI CARBON KOREA CO., LTD", exchange="KRX", krx_code="064760", source="OpenDART / DART",
        native_name="티씨케이",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00245472 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name, "
            "verbatim."
        ),
    ),
    TrackedCompany(
        name="KoMiCo Ltd.", exchange="KRX", krx_code="183300", source="OpenDART / DART",
        native_name="코미코",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00997812 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name, "
            "verbatim."
        ),
    ),
    TrackedCompany(
        name="INTEKPLUS CO., LTD", exchange="KRX", krx_code="064290", source="OpenDART / DART",
        native_name="인텍플러스",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00479787 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name, "
            "verbatim."
        ),
    ),
    TrackedCompany(
        name="Koh Young Technology Inc.", exchange="KRX", krx_code="098460", source="OpenDART / DART",
        native_name="고영",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00579999 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name "
            "KohYoungTechnologyInc. with spacing restored."
        ),
    ),
    TrackedCompany(
        name="FADU INC.", exchange="KRX", krx_code="440110", source="OpenDART / DART",
        native_name="파두",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 01292291 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name, "
            "verbatim."
        ),
    ),
    TrackedCompany(
        name="Lake Materials Co., Ltd.", exchange="KRX", krx_code="281740", source="OpenDART / DART",
        native_name="레이크머티리얼즈",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 01255652 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name, "
            "verbatim."
        ),
    ),
    TrackedCompany(
        name="DNF Co., Ltd.", exchange="KRX", krx_code="092070", source="OpenDART / DART",
        native_name="디엔에프",
        themes=("memory",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Memory. KRX code checked "
            "against DART corpCode.xml: corp_code 00569691 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name "
            "DNFCo.,Ltd. with spacing restored."
        ),
    ),
    TrackedCompany(
        name="PHILOPTICS CO., LTD.", exchange="KRX", krx_code="161580", source="OpenDART / DART",
        native_name="필옵틱스",
        themes=("ai-buildout",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — AI Buildout. KRX code "
            "checked against DART corpCode.xml: corp_code 00938721 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="Openedges Technology, Inc.", exchange="KRX", krx_code="394280", source="OpenDART / DART",
        native_name="오픈엣지테크놀로지",
        themes=("ai-buildout",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — AI Buildout. KRX code "
            "checked against DART corpCode.xml: corp_code 01571107 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="GAONCHIPS CO., LTD.", exchange="KRX", krx_code="399720", source="OpenDART / DART",
        native_name="가온칩스",
        themes=("ai-buildout",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — AI Buildout. KRX code "
            "checked against DART corpCode.xml: corp_code 01364747 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="ADTechnology Co., Ltd.", exchange="KRX", krx_code="200710", source="OpenDART / DART",
        native_name="에이디테크놀로지",
        themes=("ai-buildout",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — AI Buildout. KRX code "
            "checked against DART corpCode.xml: corp_code 00657002 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="Solus Advanced Materials Co. Ltd.", exchange="KRX", krx_code="336370", source="OpenDART / DART",
        native_name="솔루스첨단소재",
        themes=("ai-buildout",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — AI Buildout. KRX code "
            "checked against DART corpCode.xml: corp_code 01412822 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="GAON CABLE Co., Ltd.", exchange="KRX", krx_code="000500", source="OpenDART / DART",
        native_name="가온전선",
        themes=("ai-buildout",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — AI Buildout. KRX code "
            "checked against DART corpCode.xml: corp_code 00104768 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name GAON CABLE CO.,LTD with spacing restored."
        ),
    ),
    TrackedCompany(
        name="SANIL ELECTRIC CO., LTD", exchange="KRX", krx_code="062040", source="OpenDART / DART",
        native_name="산일전기",
        themes=("ai-buildout",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — AI Buildout. KRX code "
            "checked against DART corpCode.xml: corp_code 00366438 (cross-check value "
            "only; left unresolved per convention). English name: DART's "
            "corp_eng_name, verbatim."
        ),
    ),
    TrackedCompany(
        name="LIGHTRON FIBER-OPTIC DEVICES INC.", exchange="KRX", krx_code="069540", source="OpenDART / DART",
        native_name="빛과전자",
        themes=("photonics",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Photonics. KRX code checked "
            "against DART corpCode.xml: corp_code 00367482 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name, "
            "verbatim."
        ),
    ),
    TrackedCompany(
        name="ROBOTIS", exchange="KRX", krx_code="108490", source="OpenDART / DART",
        native_name="로보티즈",
        themes=("humanoids",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Humanoids. KRX code checked "
            "against DART corpCode.xml: corp_code 00946030 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name, "
            "verbatim."
        ),
    ),
    TrackedCompany(
        name="SPG CO., LTD", exchange="KRX", krx_code="058610", source="OpenDART / DART",
        native_name="에스피지",
        themes=("humanoids",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Humanoids. KRX code checked "
            "against DART corpCode.xml: corp_code 00220686 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name, "
            "verbatim."
        ),
    ),
    TrackedCompany(
        name="HIGEN RNM CO., LTD", exchange="KRX", krx_code="160190", source="OpenDART / DART",
        native_name="하이젠알앤엠",
        themes=("humanoids",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Humanoids. KRX code checked "
            "against DART corpCode.xml: corp_code 00650771 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name, "
            "verbatim."
        ),
    ),
    TrackedCompany(
        name="Asia Pacific Satellite Inc.", exchange="KRX", krx_code="211270", source="OpenDART / DART",
        native_name="AP위성",
        themes=("space",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Space. KRX code checked "
            "against DART corpCode.xml: corp_code 00874803 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name with "
            "its typo 'lnc.' written 'Inc.'; every other letter unchanged."
        ),
    ),
    TrackedCompany(
        name="INNOSPACE Co., Ltd.", exchange="KRX", krx_code="462350", source="OpenDART / DART",
        native_name="이노스페이스",
        themes=("space",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Space. KRX code checked "
            "against DART corpCode.xml: corp_code 01700587 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name, "
            "verbatim."
        ),
    ),
    TrackedCompany(
        name="CONTEC Co., Ltd.", exchange="KRX", krx_code="451760", source="OpenDART / DART",
        native_name="컨텍",
        themes=("space",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Space. KRX code checked "
            "against DART corpCode.xml: corp_code 01685251 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name "
            "CONTEC Co.,Ltd with spacing restored."
        ),
    ),
    TrackedCompany(
        name="Kencoa Aerospace Corporation", exchange="KRX", krx_code="274090", source="OpenDART / DART",
        native_name="켄코아에어로스페이스",
        themes=("space",),
        notes=(
            "Korea DART expansion batch 2 (2026-12-16) — Space. KRX code checked "
            "against DART corpCode.xml: corp_code 01158553 (cross-check value only; "
            "left unresolved per convention). English name: DART's corp_eng_name, "
            "verbatim."
        ),
    ),

)


def get_tracked_companies(active_only: bool = True) -> tuple[TrackedCompany, ...]:
    if not active_only:
        return TRACKED_COMPANIES
    return tuple(c for c in TRACKED_COMPANIES if c.active)


def get_tracked_companies_for_source(source: str, active_only: bool = True) -> tuple[TrackedCompany, ...]:
    return tuple(c for c in get_tracked_companies(active_only) if c.source == source)


def with_resolved_corp_codes(
    companies: tuple[TrackedCompany, ...], resolved: dict[str, str],
) -> tuple[TrackedCompany, ...]:
    """Returns a new tuple with corp_code filled in from a
    {krx_code: corp_code} mapping (typically loaded from the on-disk
    resolver cache) — frozen dataclasses can't be mutated in place, so
    unresolved entries pass through unchanged rather than erroring."""
    return tuple(
        replace(c, corp_code=resolved[c.krx_code]) if c.krx_code in resolved else c
        for c in companies
    )


def with_resolved_ciks(
    companies: tuple[TrackedCompany, ...], resolved: dict[str, str],
) -> tuple[TrackedCompany, ...]:
    """SEC EDGAR equivalent of with_resolved_corp_codes — fills in
    `corp_code` (holding a CIK for EDGAR entries, see module docstring)
    from a {ticker: cik} mapping. Same reused-field-slot approach, same
    pass-through-unresolved behavior."""
    return tuple(
        replace(c, corp_code=resolved[c.krx_code]) if c.krx_code in resolved else c
        for c in companies
    )

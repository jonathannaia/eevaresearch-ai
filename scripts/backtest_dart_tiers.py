"""Read-only backtest: how noisy would these DART issuers be in Signals?

Fetches each issuer's OpenDART disclosure list for a past window and
runs every filing through the same projection the live filing bridge
uses, then reports what tier each filing would have been given. Nothing
is resolved, stored or published.

WHY. The 44 issuers added on 2026-12-15 (PR 156) have no
resolved_identifiers rows yet, so they are not scanned. Resolving them
switches on hourly scanning and, with EDGE_FILING_SIGNALS_ENABLED, puts
their filings in the Signals feed. This answers "how much High would
that add, and of what kind" before anyone flips that switch.

THE SAME PATH, NOT A COPY OF IT. Each step below calls the real
function the live system calls, imported, never reimplemented:

  list.json, pagination, retry   scan_service._search_with_retry,
                                 PAGE_SIZE, MAX_PAGES_PER_COMPANY
  FilingEvent from a list row    scan_service._filing_event_from_record
  rule match (the candidate's    dart_rules.evaluate_report_name — what
  matched_rules)                 scan_service.scan() stores on a candidate
  which filings get a document   dart_filing_candidate_adapter.
                                 map_dart_filing_to_candidate, the
                                 adapter the bridge itself routes DART to
  document.xml, retry            document_service._fetch_with_retry
  excerpt                        document_extractor.extract_excerpt, so
                                 the 600-character excerpt is the one the
                                 live candidate would hold
  dividend history               dart_structured_fields.parse_structured_
                                 fields + build_dividend_history, as the
                                 Daily News worker builds it
  category, structured facts,    filing_signal_bridge.
  tier, amendments, headline     build_filing_signal_story — the function
                                 project_filing_signals() calls once per
                                 filing. Inside it: the adapter's
                                 category, tier_for_structured_facts,
                                 tier_for_amendment,
                                 tier_for_filing_category, in that order.
  parent's copy of a subsidiary  filing_signal_bridge.
  filing                         subsidiary_copy_decisions — the check
                                 project_filing_signals() runs over the
                                 whole batch before tiering anything

Corp codes come from DART's own corp code list (corpCode.xml, one
request), keyed by KRX code — not from resolved_identifiers, which has
no rows for these issuers yet.

WRITES NOTHING. No database connection is opened (backend_factory is
never imported), no cache file is written (the scan and document caches
are bypassed: only their retry helpers are used), no candidate, no
story, no translation. Output is stdout only.

DIFFERENCES FROM LIVE:
  - No translated excerpt. The headline does not read it, but since
    2027-01-01 the tier does: a High story whose card carries no
    evidence from the filing is Watchlist (filing_tier_cap:
    no_filing_excerpt). A DART card's evidence is its translation OR a
    checked excerpt of its own field table (dart_field_table,
    2027-01-02), and the second needs no translation, so it is built
    here exactly as live. A filing whose table cannot be read back is
    capped here and live alike, unless live also has a translation whose
    card text passes its checks; the report lists those in their own
    section ("Capped from High").
  - Dividend comparison sees only dividends inside this window. A
    newly resolved issuer has no dividend history in the store either,
    so the first live ticks behave the same way. This can only lower a
    dividend's tier (High -> Early), never raise it.
  - Above --max-documents, the remaining filings are tiered without a
    document, as live tiers a filing whose document has not arrived
    yet. That is NOT always lower: with no field table to read, a
    dividend falls back to the category table, which says High rather
    than Early. The report counts these; if the count is not zero, run
    again with a higher cap.

REQUESTS. One corpCode.xml, then per issuer one list.json per 100
filings (at most 5), then one document.xml per filing the adapter
accepts, up to --max-documents. Every request waits --pause-seconds
first, retries included. Retries are the existing ones: up to 2 on a
rate-limit or timeout, with the existing 1.5s x attempt backoff.

    .venv/bin/python -m scripts.backtest_dart_tiers
    .venv/bin/python -m scripts.backtest_dart_tiers --days 30 --ticker 319660 --ticker 095610

The key is read from the environment variable named by --api-key-env
(default EDGE_DART_API_KEY) and is never printed.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime, timezone

from src.config.tracked_companies import TrackedCompany, get_tracked_companies_for_source
from src.data_access.daily_news import dart_structured_fields as D
from src.data_access.daily_news.dart_filing_candidate_adapter import map_dart_filing_to_candidate
from src.data_access.daily_news.filing_signal_tiers import tier_for_filing_category
from src.data_access.daily_news.filing_signal_bridge import (
    TIER_CAP_NO_FILING_EXCERPT,
    build_filing_signal_story,
    results_sibling_decisions,
    story_id_for,
    subsidiary_copy_decisions,
)
from src.data_access.dart import dart_rules
from src.data_access.dart.client import DartClient
from src.data_access.dart.document_extractor import extract_excerpt
from src.data_access.dart.document_service import _fetch_with_retry
from src.data_access.dart.errors import DartApiError, DartError
from src.data_access.dart.scan_service import (
    MAX_LOOKBACK_DAYS,
    MAX_PAGES_PER_COMPANY,
    PAGE_SIZE,
    _filing_event_from_record,
    _search_with_retry,
    date_window,
)
from src.models.daily_news_models import NewsMaterialityTier
from src.models.models import ExtractionState, FilingEvent

DART_SOURCE = "OpenDART / DART"
DEFAULT_DAYS = 90
DEFAULT_PAUSE_SECONDS = 1.0
DEFAULT_MAX_DOCUMENTS = 400
DEFAULT_API_KEY_ENV = "EDGE_DART_API_KEY"

#: The 44 issuers added by the Korea DART expansion (2026-12-15, PR 156),
#: in registry order. A test pins this against the registry.
KOREA_EXPANSION_TICKERS: tuple[str, ...] = (
    "084370", "036930", "319660", "089030", "079370", "095610", "140860", "348210",
    "322310", "403870", "265520", "092870", "086390", "083450", "074600", "095340",
    "058470", "131290", "061970", "033640", "131970", "009150", "353200", "007660",
    "222800", "007810", "357780", "005290", "014680", "102710", "104830", "166090",
    "077360", "011790", "010120", "298040", "006260", "034020", "103590", "001440",
    "138080", "277810", "272210", "099320",
)

#: Report order and wording. "Early" is the reader-facing name of
#: WATCHLIST (src/ui/components/tier_labels.py).
TIER_ORDER: tuple[tuple[NewsMaterialityTier | None, str], ...] = (
    (NewsMaterialityTier.HIGH_SIGNAL, "High"),
    (NewsMaterialityTier.WATCHLIST, "Early"),
    (NewsMaterialityTier.BACKGROUND, "Background"),
    (None, "not published"),
)
_TIER_LABEL = dict(TIER_ORDER)

_CATEGORY_REASON_PREFIX = "filing_event:"


class PacedClient:
    """DartClient with a fixed pause before every request and a count of
    requests made. Sits under the existing retry helpers, so a retry is
    paced and counted like any other request."""

    def __init__(self, client: DartClient, pause_seconds: float, sleep=time.sleep) -> None:
        self._client = client
        self._pause = max(0.0, pause_seconds)
        self._sleep = sleep
        self.requests = 0

    def _before(self) -> None:
        if self.requests and self._pause:
            self._sleep(self._pause)
        self.requests += 1

    def fetch_all_corp_codes(self):
        self._before()
        return self._client.fetch_all_corp_codes()

    def search_disclosures(self, *args, **kwargs):
        self._before()
        return self._client.search_disclosures(*args, **kwargs)

    def fetch_document_zip(self, rcept_no: str) -> bytes:
        self._before()
        return self._client.fetch_document_zip(rcept_no)


@dataclass(frozen=True)
class FilingOutcome:
    company: TrackedCompany
    filing: FilingEvent
    tier: NewsMaterialityTier | None
    category: str | None
    headline: str | None
    #: Why a filing was not published, or "" when it was.
    unpublished_reason: str
    facts: D.StructuredFilingFacts | None
    #: "fetched", "failed", "not needed" or "over cap".
    document: str
    #: The 600-character excerpt the live candidate would hold, or None.
    excerpt: str | None = None
    #: High by the event rules, Watchlist for want of a card excerpt.
    evidence_capped: bool = False


def select_companies(
    tickers: list[str] | None, *, all_tracked: bool = False,
) -> tuple[list[TrackedCompany], list[str]]:
    """The tracked DART companies for these KRX codes, in the order
    given, and any code that is not a tracked DART issuer. With
    all_tracked, every active DART issuer in registry order."""
    if all_tracked:
        return list(get_tracked_companies_for_source(DART_SOURCE)), []
    wanted = list(dict.fromkeys(tickers or KOREA_EXPANSION_TICKERS))
    by_code = {c.krx_code: c for c in get_tracked_companies_for_source(DART_SOURCE, active_only=False)}
    unknown = [code for code in wanted if code not in by_code]
    return [by_code[code] for code in wanted if code in by_code], unknown


def _matched_rules(report_nm: str) -> tuple[str, ...]:
    """What a live candidate would carry: scan_service.scan() keeps the
    evaluation's matched_rules only when it promotes the filing."""
    evaluation = dart_rules.evaluate_report_name(report_nm)
    return evaluation.matched_rules if evaluation.confidence is not None else ()


def safe_error(exc: DartError) -> str:
    """An error line that cannot carry the API key. A network failure's
    message is the HTTP library's, which can quote the request URL and
    with it the crtfc_key parameter. So no exception text is shown at
    all: the error type, and DART's own status code where DART sent
    one ("020" is the request limit)."""
    if isinstance(exc, DartApiError) and exc.status != "network":
        return f"{type(exc).__name__} (DART status {exc.status})"
    return type(exc).__name__


def _unpublished_reason(filing: FilingEvent, adapter_accepted: bool) -> str:
    if adapter_accepted:
        return "category has no tier"
    evaluation = dart_rules.evaluate_report_name(filing.report_nm)
    if evaluation.confidence is None:
        return "no rule match or routine"
    categories = sorted({
        rule.split(":", 1)[0] for rule in evaluation.matched_rules if ":" in rule
    })
    return "excluded category: " + ",".join(categories)


def fetch_filings(
    client: PacedClient, company: TrackedCompany, corp_code: str, bgn_de: str, end_de: str, retrieved_at: str,
) -> list[FilingEvent]:
    """One issuer's disclosures in the window, paged exactly as the live
    scan pages them. A corp_code from the corp code list is set on a
    copy of the company, the only change from scan()."""
    from dataclasses import replace

    company = replace(company, corp_code=corp_code)
    filings: list[FilingEvent] = []
    seen: set[str] = set()
    page_no = 1
    while page_no <= MAX_PAGES_PER_COMPANY:
        records, total_count = _search_with_retry(client, corp_code, bgn_de, end_de, page_no)
        for record in records:
            if record.rcept_no in seen:
                continue
            seen.add(record.rcept_no)
            filings.append(_filing_event_from_record(record, company, retrieved_at))
        if not records or page_no * PAGE_SIZE >= total_count:
            break
        page_no += 1
    return filings


def run_backtest(
    client: PacedClient,
    companies: list[TrackedCompany],
    *,
    days: int,
    max_documents: int,
    today: datetime | None = None,
) -> tuple[list[FilingOutcome], dict]:
    """Every filing's outcome, plus run notes for the report."""
    retrieved_at = (today or datetime.now(timezone.utc)).isoformat()
    bgn_de, end_de = date_window(days, today=today)
    notes: dict = {"window": (bgn_de, end_de), "errors": [], "documents": Counter()}

    corp_codes = {r.stock_code: r.corp_code for r in client.fetch_all_corp_codes() if r.stock_code}

    filings_by_company: list[tuple[TrackedCompany, list[FilingEvent]]] = []
    for company in companies:
        corp_code = corp_codes.get(company.krx_code)
        if not corp_code:
            notes["errors"].append(f"{company.krx_code} {company.name}: not in DART's corp code list")
            continue
        try:
            filings = fetch_filings(client, company, corp_code, bgn_de, end_de, retrieved_at)
        except DartError as exc:
            notes["errors"].append(f"{company.krx_code} {company.name}: {safe_error(exc)}")
            continue
        filings_by_company.append((company, filings))

    # Documents, for the filings the bridge's own DART adapter accepts:
    # only those reach the tier and headline code that reads one.
    excerpts: dict[str, str | None] = {}
    document_state: dict[str, str] = {}
    fetched = 0
    for _company, filings in filings_by_company:
        for filing in filings:
            if map_dart_filing_to_candidate(filing, include_amendments=True) is None:
                document_state[filing.rcept_no] = "not needed"
                continue
            if fetched >= max_documents:
                document_state[filing.rcept_no] = "over cap"
                continue
            fetched += 1
            try:
                extraction = extract_excerpt(_fetch_with_retry(client, filing.rcept_no))
            except DartError:
                document_state[filing.rcept_no] = "failed"
                continue
            if extraction.state == ExtractionState.EXTRACTED:
                excerpts[filing.rcept_no] = extraction.excerpt_original
                document_state[filing.rcept_no] = "fetched"
            else:
                document_state[filing.rcept_no] = "failed"
    notes["documents"] = Counter(document_state.values())

    # Built before anything is tiered, as the Daily News worker builds it.
    dividend_entries: list[tuple[str, str, int]] = []
    for _company, filings in filings_by_company:
        for filing in filings:
            facts = D.parse_structured_fields(excerpts.get(filing.rcept_no))
            if facts is not None and facts.template == D.CASH_DIVIDEND and facts.per_share_won is not None:
                dividend_entries.append((filing.corp_code, facts.record_date or filing.rcept_dt, facts.per_share_won))
    dividend_history = D.build_dividend_history(dividend_entries)

    # A parent's copy of a tracked subsidiary's own filing is withheld
    # across the whole batch, as project_filing_signals() withholds it.
    all_filings = [filing for _company, filings in filings_by_company for filing in filings]
    excerpts_by_story_id = {story_id_for(f): excerpts.get(f.rcept_no) for f in all_filings}
    withheld = subsidiary_copy_decisions(all_filings, excerpts_by_story_id, now=retrieved_at)
    # A second same-day results filing with no figures, as the
    # projection withholds it.
    for story_id, reason in results_sibling_decisions(all_filings, excerpts_by_story_id).items():
        withheld.setdefault(story_id, reason)

    outcomes: list[FilingOutcome] = []
    for company, filings in filings_by_company:
        for filing in filings:
            excerpt = excerpts.get(filing.rcept_no)
            withheld_reason = withheld.get(story_id_for(filing))
            if withheld_reason:
                outcomes.append(FilingOutcome(
                    company=company, filing=filing, tier=None, category=None, headline=None,
                    unpublished_reason=withheld_reason,
                    facts=D.parse_structured_fields(excerpt),
                    document=document_state.get(filing.rcept_no, "not needed"),
                    excerpt=excerpt,
                ))
                continue
            story = build_filing_signal_story(
                filing,
                matched_rules=_matched_rules(filing.report_nm),
                retrieved_at=retrieved_at,
                excerpt=excerpt,
                excerpt_translated=None,
                item_anchor=None,
                dividend_history=dividend_history,
            )
            category = None
            if story is not None:
                category = next(
                    (r[len(_CATEGORY_REASON_PREFIX):] for r in story.materiality_reasons
                     if r.startswith(_CATEGORY_REASON_PREFIX)),
                    None,
                )
            adapter_accepted = document_state.get(filing.rcept_no) != "not needed"
            outcomes.append(FilingOutcome(
                company=company,
                filing=filing,
                tier=story.materiality_tier if story is not None else None,
                category=category,
                headline=story.headline if story is not None else None,
                unpublished_reason="" if story is not None else _unpublished_reason(filing, adapter_accepted),
                facts=D.parse_structured_fields(excerpt),
                document=document_state.get(filing.rcept_no, "not needed"),
                excerpt=excerpt,
                evidence_capped=story is not None and _EVIDENCE_CAP_REASON in story.materiality_reasons,
            ))
    return outcomes, notes


_EVIDENCE_CAP_REASON = f"filing_tier_cap:{TIER_CAP_NO_FILING_EXCERPT}"


def _contract_note(facts: D.StructuredFilingFacts | None) -> str:
    """Amount and share of revenue for a supply contract, as filed.
    Empty for anything else."""
    if facts is None or facts.template != D.SUPPLY_CONTRACT:
        return ""
    amount = D.exact_won(facts.amount_won) if facts.amount_won is not None else (
        "amount withheld" if "amount" in facts.withheld else "amount not stated")
    if facts.ratio_percent is not None:
        ratio = f"{facts.ratio_percent}% of revenue"
    else:
        ratio = "% of revenue withheld" if "ratio" in facts.withheld else "% of revenue not stated"
    return f" | {amount}, {ratio}"


def _listed_as_early(o: FilingOutcome) -> bool:
    """An Early card whose document type alone would be High, or a
    forecast: the cards the figure rules moved (no figures in the
    headline, an in-group acquisition, a contract under the floor, a
    non-cash derivatives loss, an amended contract), so a re-run shows
    where each went."""
    if o.tier != NewsMaterialityTier.WATCHLIST or not o.category or o.evidence_capped:
        return False
    return o.category == "results_forecast" or tier_for_filing_category(o.category) == NewsMaterialityTier.HIGH_SIGNAL


def _filing_line(o: FilingOutcome) -> str:
    return (
        f"  {o.filing.rcept_dt}  {o.filing.rcept_no}  {o.company.name}  [{o.category}]  "
        f"{o.headline}{_contract_note(o.facts)}"
    )


def _excerpt_lines(o: FilingOutcome) -> list[str]:
    """The excerpt the tier and headline were read from: filing text
    only, never anything from the request."""
    if not o.excerpt:
        return [f"      excerpt: none ({o.document})"]
    return [f"      excerpt: {' '.join(o.excerpt.split())}"]


def format_report(
    outcomes: list[FilingOutcome], notes: dict, companies: list[TrackedCompany], requests: int,
    *, show_excerpts: bool = False,
) -> str:
    lines: list[str] = []
    bgn_de, end_de = notes["window"]
    lines.append(f"DART tier backtest — {len(companies)} issuers, {bgn_de}..{end_de}, read-only")
    lines.append(f"filings: {len(outcomes)}   DART requests: {requests}")
    docs = notes["documents"]
    lines.append(
        "documents: "
        + ", ".join(f"{name} {docs.get(name, 0)}" for name in ("fetched", "failed", "over cap"))
        + f" (adapter declined {docs.get('not needed', 0)}, no document needed)"
    )
    if docs.get("over cap") or docs.get("failed"):
        lines.append(
            "  note: filings without a document are tiered as live tiers them before one "
            "arrives: never High, since no figure has been read"
        )
    if notes["errors"]:
        lines.append(f"issuers skipped: {len(notes['errors'])}")
        lines.extend(f"  {error}" for error in notes["errors"])
    lines.append("")

    tiers = Counter(o.tier for o in outcomes)
    lines.append("Per tier")
    for tier, label in TIER_ORDER:
        lines.append(f"  {label:<14}{tiers.get(tier, 0):>6}")
    reasons = Counter(o.unpublished_reason for o in outcomes if o.tier is None)
    for reason, count in sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0])):
        lines.append(f"    {count:>5}  {reason}")
    lines.append("")

    high = [o for o in outcomes if o.tier == NewsMaterialityTier.HIGH_SIGNAL]
    by_company = Counter(o.company.krx_code for o in high)
    lines.append("High per issuer")
    for company in sorted(companies, key=lambda c: (-by_company.get(c.krx_code, 0), c.name)):
        lines.append(f"  {by_company.get(company.krx_code, 0):>4}  {company.krx_code}  {company.name}")
    lines.append("")

    lines.append("High per filing category")
    by_category = Counter(o.category or "?" for o in high)
    if not by_category:
        lines.append("  (none)")
    for category, count in sorted(by_category.items(), key=lambda kv: (-kv[1], kv[0])):
        lines.append(f"  {count:>4}  {category}")
    lines.append("")

    lines.append(f"High filings ({len(high)})")
    if not high:
        lines.append("  (none)")
    for o in sorted(high, key=lambda o: (o.filing.rcept_dt, o.company.name, o.filing.rcept_no)):
        lines.append(_filing_line(o))
        if show_excerpts:
            lines.extend(_excerpt_lines(o))
    lines.append("")

    capped = [o for o in outcomes if o.evidence_capped]
    lines.append(
        "Capped from High: no filing excerpt and no checked field-table excerpt on the card"
        f" (this run translates nothing) ({len(capped)})"
    )
    if not capped:
        lines.append("  (none)")
    for o in sorted(capped, key=lambda o: (o.filing.rcept_dt, o.company.name, o.filing.rcept_no)):
        lines.append(_filing_line(o))
        if show_excerpts:
            lines.extend(_excerpt_lines(o))
    lines.append("")

    early = [o for o in outcomes if _listed_as_early(o)]
    lines.append(f"Early cards of High document types, and forecasts ({len(early)})")
    if not early:
        lines.append("  (none)")
    for o in sorted(early, key=lambda o: (o.filing.rcept_dt, o.company.name, o.filing.rcept_no)):
        lines.append(_filing_line(o))
        if show_excerpts:
            lines.extend(_excerpt_lines(o))
    return "\n".join(lines)


def main(argv: list[str] | None = None, *, client_factory=DartClient, sleep=time.sleep) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS,
                        help=f"window length in days, 1-{MAX_LOOKBACK_DAYS} (default {DEFAULT_DAYS})")
    parser.add_argument("--ticker", action="append", default=None, metavar="KRX_CODE",
                        help="a tracked DART issuer's KRX code; repeatable (default: the 44 added in PR 156)")
    parser.add_argument("--pause-seconds", type=float, default=DEFAULT_PAUSE_SECONDS,
                        help=f"wait before every DART request (default {DEFAULT_PAUSE_SECONDS})")
    parser.add_argument("--max-documents", type=int, default=DEFAULT_MAX_DOCUMENTS,
                        help=f"cap on document.xml fetches (default {DEFAULT_MAX_DOCUMENTS})")
    parser.add_argument("--all-tracked", action="store_true",
                        help="every active tracked DART issuer instead of --ticker")
    parser.add_argument("--show-excerpts", action="store_true",
                        help="print the document excerpt under every listed filing")
    parser.add_argument("--api-key-env", default=DEFAULT_API_KEY_ENV,
                        help=f"environment variable holding the OpenDART key (default {DEFAULT_API_KEY_ENV})")
    args = parser.parse_args(argv)

    if not 1 <= args.days <= MAX_LOOKBACK_DAYS:
        print(f"ERROR: --days must be between 1 and {MAX_LOOKBACK_DAYS}.", file=sys.stderr)
        return 2
    if args.max_documents < 0:
        print("ERROR: --max-documents cannot be negative.", file=sys.stderr)
        return 2
    if args.all_tracked and args.ticker:
        print("ERROR: --all-tracked and --ticker cannot be combined.", file=sys.stderr)
        return 2
    companies, unknown = select_companies(args.ticker, all_tracked=args.all_tracked)
    if unknown:
        print(f"ERROR: not tracked DART issuers: {', '.join(unknown)}", file=sys.stderr)
        return 2
    api_key = os.environ.get(args.api_key_env) or None
    if api_key is None:
        print(f"ERROR: environment variable {args.api_key_env} is not set.", file=sys.stderr)
        return 2

    client = PacedClient(client_factory(api_key), args.pause_seconds, sleep=sleep)
    try:
        outcomes, notes = run_backtest(client, companies, days=args.days, max_documents=args.max_documents)
    except DartError as exc:
        # Only the corp code list can fail the whole run; per-issuer
        # failures are reported and skipped.
        print(f"ERROR: DART corp code list could not be fetched: {safe_error(exc)}", file=sys.stderr)
        return 1
    print(format_report(outcomes, notes, companies, client.requests, show_excerpts=args.show_excerpts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

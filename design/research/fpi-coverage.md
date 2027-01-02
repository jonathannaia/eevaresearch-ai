# Foreign private issuers on SEC EDGAR: research (no code)

Research only, 2027-01-02. This document adds no code, registry entry,
flag or schema. It asks how Eeva can read the current and annual reports
that foreign private issuers (FPIs) file on EDGAR (6-K, 20-F, 40-F) on the
same rules as the domestic 8-K/10-K/10-Q lane:
- every claim is quote-verified against the filing's own text;
- headlines are deletion-only spans or structured-field templates
  (`CLAUDE.md`, `design/EVIDENCE_RULES.md` R2);
- we fail closed.

**How it was checked.**
- **Client.** Every SEC request went through the production
  `EdgarClient` (`src/data_access/edgar/client.py`), with the User-Agent
  configured in the session's `EDGE_EDGAR_USER_AGENT` setting and the
  client's own 0.5 s minimum interval. That is at most 2 requests a second,
  against SEC's published ceiling of 10 ("Current max request rate: 10
  requests/second", https://www.sec.gov/os/accessing-edgar-data).
- **Volume.** 404 requests on 2027-01-02, 02:32–03:30 UTC. Every one was
  answered 200. No request was refused, so there was nothing to stop on.
  Each response was cached and read once.
- **Hosts.** Only `www.sec.gov` and `data.sec.gov`. We fetched no company
  website and no MOPS page (the MOPS terms are in
  `design/research/taiwan-coverage.md` §3.2).
- **Production.** Read-only SQL on the production database: coverage
  rows, resolved identifiers, filing events and editorial stories. We
  wrote nothing.
- **Sample.** The most recent 5–14 6-Ks of each of 16 FPIs: 133 filing
  indexes and 228 documents, all listed by accession number below.

**Citations.** An accession number such as `0001046179-26-000870` stands
for its filing index at
`https://www.sec.gov/Archives/edgar/data/<CIK>/<accession without dashes>/<accession>-index.htm`.
For example, TSMC's November 2026 revenue 6-K is at
https://www.sec.gov/Archives/edgar/data/1046179/000104617926000870/0001046179-26-000870-index.htm.
A company's submissions record is at
`https://data.sec.gov/submissions/CIK<10-digit CIK>.json`.

## 0. Answers in brief

1. **A 6-K is a wrapper, not a form with items.**
   - Its `items` field is empty in all 224 sampled submissions rows.
   - Its `primaryDocDescription` is just the form name ("6-K", "FORM
     6-K", "REPORT OF FOREIGN PRIVATE ISSUER").
   - The content is **not always in an exhibit**:
     - 9 of 16 filers put it mostly in the 6-K document itself, after the
       signature block: TSMC, ASE, Sony, STMicro, Nokia, Tower, Nova,
       Camtek, ChipMOS.
     - 6 attach it as EX-99 or EX-99.x: ASML, UMC, Ericsson, Himax,
       Silicon Motion, Nebius.
     - Arm uses both.
   - One 6-K can carry several unrelated announcements. UMC bundles up
     to five.
   - Only the filing index page (`-index.htm`) gives each document's
     type. `index.json` does not.
2. **The filename gate we run today misses most of what matters.**
   - The Phase 1 6-K gate (`edgar_rules.evaluate_six_k`, filename only)
     admits **15 of the 133** sampled 6-Ks.
   - It misses TSMC's quarterly results, its board's US$40.9 billion
     capital appropriation and its Texas fab, plus every results release
     from ASE, Arm, STMicro, Nokia, Ericsson, Tower, Nova, Camtek, Himax,
     Silicon Motion and Nebius.
   - It admits ChipMOS's routine equipment purchases.
   - Production holds **one** FPI-form filing event in total, a
     GlobalFoundries results 6-K. That is although Arm, Nebius, Tower,
     Nokia and GlobalFoundries are all scanned ("Covered").
   - A content-based classifier is needed (section 2).
3. **Tiers.** Results releases, acquisitions with a named counterparty,
   capex plans with a stated amount and CEO/CFO changes are High, with an
   excerpt from the filing. Guidance-only pre-announcements, dividends and
   new buyback programmes are Early. AGM material, buyback progress
   reports, insider transactions, conference and results-date notices, and
   monthly month-end reports are Background. Monthly revenue follows the
   Taiwan rule: Background, Early on a large year-on-year move, never High
   on its own (section 3).
4. **Headlines.**
   - Most results and event releases have a usable title: a deletion-only
     span of the exhibit's first heading, e.g. "ASML reports €11.7
     billion total net sales and €5.0 billion net income in Q3 2026".
   - TSMC's revenue 6-K has a fixed NT$ million table, so it can take a
     structured template: **"TSMC: November 2026 revenue NT$561.9bn,
     +63.5% year on year"**. Every number comes from that 6-K's own table.
   - The same filing gives the figure three ways, and they agree:
     - NT$561.91 billion in the prose;
     - 561,907 in the NT$ million table;
     - 561,906,541 in the NT$ thousand section.
   - TWSE's table also has 561,906,541 NT$ thousand (section 4).
5. **Companies.**
   - 17 AI-hardware FPIs file 20-F + 6-K, each verified on EDGAR.
   - 7 are tracked already: TSMC, ASML, Arm, GlobalFoundries, Nebius,
     Tower, Nokia.
   - Celestica, NXP, TE Connectivity, Flex, Seagate, Credo, Mobileye and
     Fabrinet are foreign-incorporated but file 10-K/10-Q/8-K, so the
     existing reader already covers them.
   - Infineon, Advantest and ABB file no current reports.
   - No candidate files 40-F (section 5).
6. **Identity.**
   - TSMC and ASML show "Being added" because production has no resolved
     CIK for them (`Unmapped`), by the 2026-12-15 decision to hold them
     until 20-F/6-K support exists.
   - Both CIKs verify today.
   - TSMC's Taiwan entry already points at `edgar:TSM`. UMC and ASE need
     the same link.
   - One event key, (company, event type, period), merges the Taiwan
     filing, the 6-K and news into one card (section 6).
7. **Timing.**
   - TSMC's 24 monthly-revenue 6-Ks of 2025–2026 were all accepted on the
     release day, between 18:04 and 20:01 Taipei.
   - That is about 4½–5½ hours after news stories in our own store
     reported the same figures, and about a week before TWSE's open-data
     table was dated.
   - Nokia's 6-Ks came 2–7 hours after the stated time of its stock
     exchange release.
   - UMC's lag is 0–15 days per announcement (section 7).

## 1. Forms: how 6-K, 20-F and 40-F differ from 8-K, 10-K and 10-Q

### 1.1 What SEC's instructions say

- **6-K.**
  - It is furnished, not filed: "shall not be deemed 'filed' for the
    purposes of Section 18".
  - It carries "whatever information ... such issuer (i) makes or is
    required to make public pursuant to the law of the jurisdiction of
    its domicile ... (ii) files ... with a stock exchange ... or (iii)
    distributes ... to its security holders".
  - The topic list is close to 8-K's: "changes in business; changes in
    management or control; acquisitions or dispositions of assets; ...
    the financial condition and results of operations; ... material
    cybersecurity incident; and any other information which the
    registrant deems of material importance".
  - It is due "promptly after the material contained in the report is
    made public".
  - It "shall consist of a cover page, the report or document furnished by
    the issuer, and a signature page", with **no item numbers**.
  - Press releases and documents with interim financial information need
    "a full English translation".
  - Source: Form 6-K General Instructions A–C and D,
    https://www.sec.gov/files/form6-k.pdf.
- **20-F.** The annual report. Like 10-K it is organized by item: "Item
  4. Information on the Company", "Item 5. Operating and Financial
  Review and Prospects", "Item 18. Financial Statements". It is due within
  four "months after the end of the fiscal year covered by the report"
  (https://www.sec.gov/files/form20-f.pdf, line "months after the end of
  the fiscal year covered by the report").
- **40-F.**
  - The Canadian multijurisdictional annual report. Only a registrant
    "incorporated or organized under the laws of Canada", an FPI, with 12
    months of Canadian reporting and a US$75 million float may use it.
  - It wraps "the annual information form required under Canadian law and
    the Registrant's audited annual financial statements and accompanying
    management's discussion and analysis".
  - Other material information goes on 6-K.
  - Source: Form 40-F General Instructions A.(2) and B.(3),
    https://www.sec.gov/files/form40-f.pdf.

### 1.2 What the submissions JSON shows

From `data.sec.gov/submissions/CIK##########.json`, `filings.recent`:

| Field | 8-K | 6-K (observed) | 20-F (observed) |
|---|---|---|---|
| `items` | "2.02,9.01" etc.: the classification | **empty** in 224 of 224 sampled 6-Ks (16 filers) | empty |
| `primaryDocDescription` | varies | "6-K" 145, "FORM 6-K" 66, "REPORT OF FOREIGN PRIVATE ISSUER" 8, "FORM 6-K/A" 2, "6-K/A" 1, "REPORT OF FOREIGN ISSUER" 1, "" 1 | "20-F" |
| `primaryDocument` | the 8-K | descriptive for some filers, opaque for most (section 2.3) | e.g. `tsm-20251231.htm` |
| `reportDate` | event date | the period covered: **2026-11-30** on TSMC's November revenue 6-K; the event date on others | fiscal year end, 2025-12-31 |
| `acceptanceDateTime` | UTC | UTC (see below) | UTC |
| `isXBRL` / `isInlineXBRL` | — | 0 / 0 on TSMC's revenue 6-K | 1 / 1 on TSMC's 20-F |

Sources: submissions records of the 16 FPIs in section 5; TSMC's 20-F
`0001628280-26-025362` and revenue 6-K `0001046179-26-000870`.

**`acceptanceDateTime` is real UTC.**
- The "Z" suffix is correct. The filing index's "Accepted" time is US
  Eastern: it trails the JSON by exactly 4 hours from March to October
  (EDT) and by 5 hours from November to February (EST).
- That held on all 133 sampled filings. For example, TSMC
  `0001046179-26-000884`: JSON `2026-12-23T11:00:42.000Z`, index
  "2026-12-23 06:00:42".
- So acceptance times can be compared with other clocks directly.

### 1.3 What the filing index shows, and where the content is

- **The index page.** `{accession}-index.htm` has a "Document Format
  Files" table with Seq, Description, Document, **Type** and Size. Type
  is `6-K` for the wrapper and `EX-99`, `EX-99.1`, `EX-99.2`… for the
  attachments.
- **`index.json` has no document types.** Its `type` field is an icon
  name (`"type": "text.gif"`, e.g.
  https://www.sec.gov/Archives/edgar/data/1046179/000104617926000726/index.json).
  So the `-index.htm` page is the one to read.
- **Where the content sat, by filer** (in the sampled filings):

| Filer | Content location | Evidence |
|---|---|---|
| TSMC | In the 6-K document after the signature, 12 of 14. EX-99.1/99.2 for quarterly results and for financial statements | `0001046179-26-000870` (inline), `0001046179-26-000726` (EX-99.1 results, EX-99.2 slides) |
| ASML | Always exhibits (10 of 10). The 6-K is a cover listing them | `0001628280-26-065813`: EX-99.1 press release, EX-99.2 slides, EX-99.3 US GAAP statements |
| UMC | Always one exhibit (`umc-ex99.htm`) holding **several** numbered announcements (99.1–99.5) | `0001193125-26-487665`: five announcements dated 2026/11/26 to 2026/12/04 |
| ASE | Inline, 12 of 12 | `0000950103-26-019019` |
| Arm | EX-99 / EX-99.1–99.2 (8 of 10); quarterly report inline | `0001973239-26-000141` (EX-99.1 release, EX-99.2 shareholder letter), `0001973239-26-000142` (inline report) |
| Sony | Inline, after a "List of Materials" | `0001104659-26-136797` |
| STMicro | Inline after an "Enclosure:" sentence (9 of 10); one EX-4.1 warrant | `0000947871-26-001112`, `0000947871-26-001106` |
| Nokia | Inline after "Enclosures:" (6 of 6); one 6-K can enclose five releases | `0001104659-26-126794` |
| Ericsson | EX-99.1 (6 of 6) | `0001628280-26-078749` |
| Tower | Inline (6 of 8); EX-99.1 for results and proxy | `0001178913-26-004949` |
| Nova, Camtek | Inline (6 of 6 each), after a contact block | `0001178913-26-005034`, `0001178913-26-005000` |
| Himax, Silicon Motion, Nebius | EX-99.1 (and 99.2/99.3) | `0001171843-26-007146`, `0001193125-26-436478`, `0001104659-26-126008` |
| ChipMOS | Inline (6 of 8); EX-99.1 for press releases | `0001193125-26-492565`, `0001193125-26-513910` |

Across the sample, the content-bearing documents were: 132 `6-K`
primaries, 43 `EX-99.1`, 23 `EX-99`, 17 `EX-99.2`, 9 `EX-99.3`, 2
`EX-99.4`, 1 `6-K/A`, 1 `EX-4.1`.

**Proposed way to find the content** (for PR F1, section 8):
1. From the submissions row, take `accessionNumber`, `primaryDocument`,
   `reportDate` and `acceptanceDateTime`.
2. Read `{accession}-index.htm` (one request) and list the documents by
   Seq and Type.
3. If there are `EX-99*` documents, they are the content, in Seq order.
   Otherwise the content is the 6-K document after its signature block.
   Sony, Nokia and STMicro first list their enclosures, which is a useful
   table of contents.
4. Split a multi-announcement document into announcements:
   - UMC's "Exhibit 99.N" headings;
   - Nokia's repeated "Stock exchange release" headers;
   - STMicro's "(i) … and (ii)" enclosure list.
   Classify each announcement on its own.
5. Treat very large exhibits as financial statements, not excerpts. TSMC's
   Taiwan-IFRS statements EX-99.1 in `0001046179-26-000801` is 4.9 MB.
   The index Description already says what they are.
6. Fail closed. No recognisable content block means the fallback headline
   and no tier above Background, as today for an empty excerpt.

The full submission `.txt` file would give every document in one request,
but it is much larger (5 MB for TSMC's statements 6-K). Index plus documents
costs 2–4 requests a filing. For the companies in section 5 that is
about 450 6-Ks a year (2026 counts), a few requests a business day.

**20-F and 40-F.**
- TSMC's 20-F (`0001628280-26-025362`) is inline XBRL (`isInlineXBRL`
  1), with 19 exhibits: EX-1.1, EX-2.1, eleven EX-4.x agreements, EX-8.1,
  EX-12.1/12.2 and EX-13.1/13.2 certifications, EX-15.1.
- Like a 10-K, its primary document will fail our readable-prose check
  and take the fallback headline.
- No 40-F was fetched: no candidate files one (section 5). Cameco
  (0001009001, latest 40-F 2026-03-19) and Thomson Reuters (0001075124,
  2026-03-05) show the form is in current use.

## 2. What we do with 6-Ks today, and why it misses

### 2.1 The code path

- **Radar.** `scan_service._evaluate_row()` sends a 6-K to
  `edgar_rules.evaluate_six_k(primaryDocument)`. That is a deny-list, then
  an allow-list, over the filename only. The allow-list terms are:
  quarterly, annualreport, financialresults, earnings, guidance,
  investorday, investorpresentation, acquisition, merger, transaction,
  financing, contract, capacity, expansion, revenue.
  `design/EDGAR_FOREIGN_PRIVATE_ISSUER_20F_6K_ADMISSION_DESIGN.md` §7
  already names the limitation: "will not immediately surface every
  genuinely material Arm 6-K".
- **20-F** maps to `earnings_or_results` in `FORM_TYPE_CATEGORIES`.
- **Signals (the filing-story lane).**
  `daily_news/edgar_filing_candidate_adapter.py` admits only 10-K, 10-Q
  and approved 8-K items (`_INCLUDED_FORM_TYPES = {"10-K", "10-Q"}`). So
  **no 6-K or 20-F can become a story today**, even when Radar admits it.

### 2.2 The gate against the sample

We ran the live `evaluate_six_k()` over the 133 sampled `primaryDocument`
names:

| Filer | Admitted | What was admitted |
|---|---|---|
| TSMC | 3 of 14 | the three `tsm-revenue…` 6-Ks |
| ASML | 8 of 10 | `form6-kquarterlyfilings.htm` ×7, `form6-kannualreportbasedon.htm` |
| UMC | 1 of 14 | `2026q3_quarterly_reports.htm` |
| ChipMOS | 3 of 8 | `acquisition_real_propert.htm`, `acquisition_ppe_261223.htm` (routine equipment purchases), `imos-6-k-202611revenue.htm` |
| ASE, Arm, Sony, STMicro, Nokia, Ericsson, Tower, Nova, Camtek, Himax, Silicon Motion, Nebius | 0 of 87 | — |

**Missed, among others:**
- TSMC's Q3 results, `tsm-20261015x6k.htm`, `0001046179-26-000726`;
- TSMC's board resolutions with a NT$9.0 dividend and US$40,926.70
  million of capital appropriations, `0001046179-26-000797`;
- TSMC's Texas fab plan, "estimated to reach approximately US$22.6
  billion", `0001046179-26-000878`;
- Arm's Q2 FY2027 results, `0001973239-26-000141`;
- STMicro's acquisitions of PICadvanced and of laser capabilities from
  Almae, `0000947871-26-001078` and `0000947871-26-001103`;
- Tower's record Q3 results with Q4 guidance, `0001178913-26-004949`.

The cause is in the filenames. Most filers name 6-Ks by date or by their
filing agent's job number, e.g. `arm-20261104.htm`, `dp258329_6k.htm`,
`zk2636309.htm`, `tm2629571d1_6k.htm`, `ss7187411_6k.htm`. Those names say
nothing about the content.

### 2.3 What production holds

Read-only queries, 2027-01-02:
- `instrument_lane_coverage`: `edgar:ARM`, `edgar:NBIS`, `edgar:TSEM`,
  `edgar:NOK` and `edgar:GFS` are **Covered**, with a last success on
  2027-01-02. `edgar:TSM` and `edgar:ASML` are **Unmapped**, with no
  success ever.
- `resolved_identifiers` has ARM 0001973239, NBIS 0001513845, TSEM
  0000928876 and FN 0001408710. It has **no TSM or ASML row**.
- `filing_events` holds 652 SEC EDGAR rows, every one with a Radar
  candidate. Exactly **one** is an FPI form: GlobalFoundries' 6-K
  `0001709048-26-000259` (`form6-kshellxearningsrelea.htm`, matched
  `foreign_issuer_current_report:6-K:earnings`, status "Needs review").
  Arm, Nebius, Tower and Nokia have no 6-K or 20-F rows at all.

So the scanned FPIs' 6-Ks are rejected by the filename gate and leave no
trace. That is consistent with section 2.2. We did not trace the worker
further.

## 3. Which 6-Ks matter, and their tiers

**Vocabulary.**
- Tiers are those of `filing_signal_tiers.py`: High, Early (the code's
  `WATCHLIST`) and Background.
- The evidence rule stands: **a High story needs an excerpt from the
  filing itself**, and a 6-K's exhibits count as part of the filing. A
  High candidate whose content block cannot be excerpted drops to Early,
  as `tier_with_figures_invariant` does for DART.
- Categories reuse existing strings where the event is the same. New ones
  are marked *new*.

### 3.1 Classification of the sampled 6-Ks

| Class | Real examples (accession) | Category | Tier proposal | Headline |
|---|---|---|---|---|
| **Monthly revenue** | TSMC `0001046179-26-000870` (Nov 2026, inline, three tables); ASE `0000950103-26-019019` (NT$ and US$ tables); UMC `0001193125-26-448404` ("Sales volume (NT$ Thousand)" table); ChipMOS `0001193125-26-492565` | `monthly_revenue` *(new; same as taiwan-coverage §6.2)* | Background by default; **Early** when YoY is at or below −20% or at or above +50% (the Taiwan placeholders, to be set by backtest); **never High** on its own. TSMC +63.5% and ASE +61.6% in November 2026 would be Early | Structured template (section 4.2) |
| **Quarterly or annual results release** | TSMC `0001046179-26-000726` EX-99.1 "TSMC Reports Third Quarter EPS of NT$29.43"; ASML `0001628280-26-065813` EX-99.1; ASE `0000950103-26-016324`; Arm `0001973239-26-000141`; Tower `0001178913-26-004949`; Nova `0001178913-26-005034`; Camtek `0001178913-26-005000`; Himax `0001171843-26-007146`; Silicon Motion `0001193125-26-436478`; Nebius `0001104659-26-126008`; Nokia `0001104659-26-117972`; Sony `0001104659-26-122935` | `earnings_or_results` (as 8-K 2.02) | **High**, with the release's own excerpt | Title span (4.1) |
| **Interim statements or reports without a release** | TSMC Taiwan-IFRS statements `0001046179-26-000801`; UMC `0001193125-26-435003`; ASE `0001193125-26-329634`; Arm quarterly report `0001973239-26-000142`; Nebius OFR `0001104659-26-126238`; Sony semi-annual report translation `0001193125-26-454312` | `interim_report` (as DART's v2 lexicon) | **Early**: routine and expected; the results release is the event. Attach to the results card for the same period when there is one | Fallback (document type + period) |
| **Annual report furnished on 6-K** | ASML "2025 Annual Report based on IFRS" `0001628280-26-011377`; Arm U.K. annual report `0001973239-26-000135` | `interim_report`-like *(new: `annual_report_furnished`)* | **Background**, attached to the 20-F card for the same fiscal year; the 20-F itself stays as `earnings_or_results` High, at parity with 10-K | Fallback |
| **Guidance or pre-announcement on its own** | Camtek "PRE-ANNOUNCES RECORD Q3 REVENUES ABOVE GUIDANCE; PROVIDES RECORD Q4 GUIDANCE" `0001178913-26-004767` | `results_forecast` (as DART) | **Early**. Guidance inside a results release stays on the results card | Title span |
| **Capex or investment plan** | TSMC Texas fab, US$22.6 billion, `0001046179-26-000878`; TSMC board capital appropriations, US$40,926.70 million, `0001046179-26-000797`; UMC "The board meeting approved capital budget execution" `0001193125-26-498401` | `capex_or_facility_investment` | **High** when the excerpt states an amount for a new plant or a board appropriation; Early without an amount | Title span; a template only after a fixed table is confirmed |
| **Routine equipment and property purchases** | ChipMOS `0001193125-26-507315`, `0001193125-26-511229`; UMC "acquisition of machinery and equipment" `0001193125-26-464702` (a date range, 2026/01/27~2026/11/13) | `capex_or_facility_investment` | **Early**: these are running totals (the Taiwan 第20款 rule, taiwan-coverage §6.1) | Title span |
| **Acquisitions and disposals** | STMicro PICadvanced announced `0000947871-26-001078`, closed `0000947871-26-001112`; STMicro–Almae `0000947871-26-001103`; Nebius acquires Inferize `0001104659-26-112824`; Himax investee sale `0001171843-26-004416`; ChipMOS JTRON private placement `0001193125-26-511227` | `acquisition_or_disposition` | **High** with a named non-group counterparty in the excerpt. A closing of an announced deal attaches to the announcement's card, as one event | Title span |
| **Agreements and partnerships** | STMicro–AWS laser supply, with an EX-4.1 warrant, `0000947871-26-001106`; Tower–Innolight `0001178913-26-004972`; Tower–Semtech `0001178913-26-004752`; Nebius–Palantir `0001104659-26-105749` | `material_agreement` | **High** only when the excerpt states a definitive agreement or an amount (the EX-4.1 warrant qualifies); otherwise **Early**, as the issuer-lane partnership rule | Title span |
| **Financing** | Nebius US$3.5 billion Citi facility `0001104659-26-117978`; ChipMOS NT$24.0 billion syndicated facility `0001193125-26-513910`; UMC convertible-bond repurchase `0001193125-26-492561` and pricing (6-K/A) `0001193125-26-413417` | `financing_or_debt` | **High** for a new facility or issue with its amount stated (parity with 8-K 2.03); Early for repurchases and pricing of an announced issue | Title span |
| **Management changes** | Nova chairman transition `0001178913-26-005794`; Ericsson "appoints Sean Cryan Head of Market Area EMEA" `0001628280-26-078749`; Arm CEO retention agreement `0001973239-26-000155`; UMC subsidiary general manager `0001193125-26-429369` | `governance_or_management_change` | As the EDGAR 5.02 rule (PR 173 and later): **High** only for a CEO or CFO change of the filer; company President Early; others, subsidiaries and compensation arrangements **Background**. Chairman: **Early** (a decision, see 3.2) | Title span |
| **Dividends** | Silicon Motion "Annual Dividend Increase" to $2.30 per ADS `0001193125-26-424083`; TSMC's NT$9.0 quarterly dividend inside board resolutions `0001046179-26-000797`; TSMC dividend adjustment to NT$7.00000137 `0001046179-26-000807` | cash dividend | **Early** for a declared or changed dividend; **Background** for a per-share adjustment | Title span |
| **Shareholder meetings** | ASML AGM agenda `0001628280-26-016671` and results `0001628280-26-026703`; Arm GM notice `0001973239-26-000161`, AGM results `0001973239-26-000128`; Tower EGM `0001178913-26-004761` and result `0001178913-26-005369`; Camtek `0001178913-26-003316`; Himax `0001171843-26-004076`, `0001171843-26-005436`; Silicon Motion `0001193125-26-397926`; TSMC Arizona written consent `0001046179-26-000876` | — | **Background** | Fallback |
| **Share buybacks** | New programme: Nova "$200M Share Repurchase Program" `0001178913-26-004385`. Progress: Ericsson weekly `0001628280-26-081208`, STMicro weekly `0000947871-26-001067`, Sony monthly Share Buyback Report `0001104659-26-136797`, Nokia "Changes in Nokia Corporation's own shares" `0001104659-26-135481` | `share_buyback_status` | New programme **Early**; progress **Background** (as taiwan-coverage §6.1 第35款) | Title span / fallback |
| **Insider and month-end reports** | TSMC month-end report (insider holdings, pledges, capital appropriations, bonds) `0001046179-26-000884`; Nokia managers' transactions `0001104659-26-139382`; UMC director trading and pledges in `0001193125-26-492561`; Sony RSU treasury disposal `0001104659-26-126552` | — | **Background**. TSMC's month-end report repeats board appropriations already reported; an appropriation appearing here first would be Early | Fallback |
| **Notices** | Conferences: Tower `0001178913-26-005440`, Nova `0001178913-26-005111`, UMC `0001193125-26-456932`, ChipMOS `0001193125-26-473004`, STMicro `0000947871-26-001013`. Results dates: Tower `0001178913-26-004755`, Nova `0001178913-26-004775`, Silicon Motion `0001193125-26-417926`. Nokia financial calendar `0001104659-26-132970`; Silicon Motion address change `0001193125-26-473064` | `results_date_notice` | **Background** | Fallback |
| **Statements on incidents or news** | TSMC "Statement Regarding the Unauthorized Access of Employee Personal Data" `0001046179-26-000800`; UMC "To clarify news reported by Chinatimes" `0001193125-26-419602` | `risk_disclosure` | **Early**; High only when the excerpt states a material impact. TSMC's says "we have found no evidence that TSMC's systems have been compromised" | Title span |
| **Amendments (6-K/A)** | UMC `0001193125-26-413417` (read); ASE `0000950103-26-007005` and Nebius `0001104659-26-084606` (seen in the submissions records only) | `amended_*` | **Early**, unless the title shows a changed amount (the existing `tier_for_amendment`) | Fallback |

### 3.2 Decisions for review

1. **Chairman changes.** The EDGAR rule has High only for CEO/CFO. The
   Taiwan rule (taiwan-coverage §6.1, 第6款) has High for 董事長 as well.
   At many Taiwan and Israeli FPIs the chairman is a non-executive role,
   as Nova's release says ("will continue to serve as a member of Nova's
   Board"). We propose Early, not High.
2. **Monthly revenue is never High, even for TSMC.** TSMC's month is the
   most-watched datapoint in the sector. But the Taiwan rule's reason
   (routine, expected, about 2,000 filers a month) also applies here, and
   High would then depend on which company filed rather than what
   happened. We propose keeping one rule for all companies, with the YoY
   lines set by backtest.
3. **One tier per announcement, not per 6-K.** UMC's one 6-K
   `0001193125-26-487665` holds a plant construction, two facility
   acquisitions and a record-date notice. Each is its own event, with its
   own key and tier.

## 4. Headlines

### 4.1 Title spans (rule a)

- **What the releases offer.** Almost every press release in the sample
  opens with a one-line title. Examples, exactly as filed:
  - "ASML reports €11.7 billion total net sales and €5.0 billion net
    income in Q3 2026" (`0001628280-26-065813`, EX-99.1, 83 characters);
  - "TSMC Announces Plan to Build and Operate an Advanced Semiconductor
    Fab in Texas" (`0001046179-26-000878`);
  - "Tower Semiconductor Reports Third Quarter Record Results, Providing
    Record Fourth Quarter Guidance Resulting in 2026 $2 Billion Annual
    Revenue" (`0001178913-26-004949`, 140 characters);
  - "Nebius secures $3.5 billion financing facility with Citi"
    (`0001104659-26-117978`).
- **The rule.** The headline is the title, or a deletion-only span of it,
  checked by `is_grounded_in()` against the content block. Keep the
  existing 160-character cap and its clause trimming. The company prefix
  is the registry name, as `_prefixed_with_company` does today.
- **Two existing extractors apply as they are.**
  - Cover sentences in the "On <date>, …" form already fit
    `edgar_event_headline()`. Examples: Tower's "On November 3, 2026, the
    Registrant and Innolight Announce …" and Arm's "On November 23, 2026,
    Arm Holdings plc … issued a press release announcing that Rene Haas
    affirmed …".
  - Nova's cover quotes the release title: "a press release … entitled:
    'Nova Announces Board Leadership Transition'". The quoted span is
    usable.
- **What needs a per-filer layout.** The title is not always the first
  line:
  - Nova, Camtek and ChipMOS put a contact block first;
  - the document starts with agent lines such as "EX-99.1 2 exh_991.htm
    PRESS RELEASE EdgarFiling EXHIBIT 99.1" (Himax);
  - STMicro prefixes a release number ("PR n° C3432C").
  Finding the title needs a small layout table per filer, tested on
  stored fixtures. An unknown layout takes the fallback.
- **Capitals.** Camtek files its titles in capitals ("CAMTEK ANNOUNCES
  RESULTS FOR THE THIRD QUARTER OF 2026"). Changing the case is not
  deletion, even though `tokens()` compares in lower case. We propose
  showing it as filed, with the case left for review.
- **Titles that say nothing.** Examples are "TSMC November 2026 Revenue
  Report", "Form 6-K" and "Report of Foreign Private Issuer". These get
  the template (4.2) or the fallback, never the title. That needs a short
  reviewed list of non-titles on top of the existing
  `is_bare_form_headline` check, which only catches form names.
- **Fallback.** `fallback_headline()` with the company, the category and
  "(Form 6-K)", in its existing form ("Analog Devices, Inc. — Results of
  operations (Form 10-K)"). The class names of 3.1 need reviewed English
  labels for it. Every 6-K gets a headline. Provenance
  records which kind it was.

### 4.2 TSMC monthly revenue: a structured template (rule b)

TSMC's revenue 6-K has a fixed table (`0001046179-26-000870`, in the 6-K
document, after the press paragraph):

```
TSMC November Revenue Report (Consolidated):            (Unit:NT$ million)
Period       November 2026 | October 2026 | M-o-M % | November 2025 | Y-o-Y % | Jan–Nov 2026 | Jan–Nov 2025 | Y-o-Y %
Net Revenue  561,907       | 586,890      | (4.3)   | 343,614       | 63.5    | 5,047,524    | 3,474,051    | 45.3
```

Proposed headline:

> **TSMC: November 2026 revenue NT$561.9bn, +63.5% year on year**

| Part | Source in the same 6-K | Unit as filed |
|---|---|---|
| "TSMC" | our registry's reviewed name, not parsed | — |
| "November 2026" | the table's first period column header. It must agree with the submissions `reportDate` 2026-11-30 | — |
| "NT$561.9bn" | "Net Revenue" row × "November 2026" column: `561,907` | **NT$ million** |
| "+63.5%" | "Net Revenue" row × the first "Y-o-Y Increase (Decrease) %" column: `63.5`, filed to one decimal. A decrease is filed in parentheses, e.g. `(4.3)`, and must parse as negative | percent |
| "revenue", "year on year" | fixed, reviewed English labels | — |

**Units.**
- The same month appears in three places and three units. The 6-K's
  press table is in **NT$ million** (561,907). The 6-K's own second
  section, "1. Revenue (in NT$ thousands)", and TWSE's `t187ap05_L` are in
  **NT$ thousand** (561,906,541).
- TWSE's row is in our stored fixture
  `tests/fixtures/taiwan/openapi_responses_20270102.json`:
  `營業收入-當月營收` `561906541`, `營業收入-去年同月增減(%)`
  `63.52851303685409`.
- The 6-K's prose says "approximately NT$561.91 billion … an increase of
  63.5 percent from November 2025".

**Checks before the headline is returned** (all within the one filing):
1. The NT$ million value and the NT$ thousand value agree within one unit
   of the coarser figure: |561,906,541 ÷ 1,000 − 561,907| = 0.46 ≤ 1.
2. The prose's NT$561.91 billion agrees within its own precision (NT$10
   million): |561,910 − 561,907| = 3 ≤ 10.
3. `is_structured_headline_filed()` accepts "NT$561.9bn" as a rounding of
   561,907 NT$ million and "+63.5%" as the filed growth rate.

If any check fails, use the fallback. Never pick one figure.

**The unit step.**
- The checker needs a whitelisted scale rule for NT$ million → billion.
  That is the same decision taiwan-coverage §6.2 raises for NT$ thousand.
- The 6-K case is milder: the filing itself prints the month in billions
  (NT$561.91 billion). The rounded NT$561.9bn is therefore a rounding of a
  figure the filing states in that unit.
- The field note shows the table row as filed: "NT$ million, as filed".

**Earlier month.** The November 2025 6-K (`0001046179-25-000137`,
https://www.sec.gov/Archives/edgar/data/1046179/000104617925000137/tsm-revenue20251210.htm)
has the same layout: 343,614 in the NT$ million table, 343,613,802 in the
NT$ thousand section, "approximately NT$343.61 billion" in the prose. That
confirms, from the filing itself, the figures taiwan-coverage §7 took from
a search result.

**Other monthly-revenue 6-Ks.** Each has its own fixed layout and needs
its own parser and tests. Not proposed for the first build:
- ASE: an NT$ Million table plus a US$ Million table, with "Sequential"
  and "YoY" columns (`0000950103-26-019019`: 95,030, +61.6%).
- UMC: "Sales volume (NT$ Thousand)" with "Changes %"
  (`0001193125-26-448404`: 25,197,532, 18.33%).
- ChipMOS: prose.

**Excerpt.** The verbatim excerpt is the press paragraph ("On a
consolidated basis, revenue for November 2026 was approximately NT$561.91
billion …"), labelled "Fact · verbatim from the Form 6-K". It is English
as filed, so it carries no translation label.

## 5. Companies: a first list

Each CIK was taken from SEC's `company_tickers.json` and checked against
that CIK's submissions record on 2027-01-02. Form counts are for filings
dated 2026-01-01 to 2027-01-02. "Tracked" means present in
`src/config/tracked_companies.py` today.

### 5.1 FPIs filing 20-F + 6-K (proposed first list)

| # | Company | Ticker | CIK | 2026 forms | Latest annual | Tracked / production state | Why |
|---|---|---|---|---|---|---|---|
| 1 | Taiwan Semiconductor Manufacturing | TSM | 0001046179 | 6-K 55, 20-F 1 | 20-F 2026-04-16 | yes / **Unmapped** | Leading-edge foundry; monthly revenue on 6-K; Texas 2 nm fab plan (`0001046179-26-000878`) |
| 2 | ASML Holding | ASML | 0000937966 | 6-K 7, 20-F 1 | 20-F 2026-02-25 | yes / **Unmapped** | Lithography; quarterly results and guidance on 6-K (`0001628280-26-065813`) |
| 3 | Arm Holdings | ARM | 0001973239 | 6-K 15, 20-F 1 | 20-F 2026-05-26 | yes / Covered | CPU IP for data centres; results on 6-K (`0001973239-26-000141`) |
| 4 | GlobalFoundries | GFS | 0001709048 | 6-K 21 | 20-F 2026-02-27 | yes / Covered | Foundry; Cayman-incorporated, files 20-F |
| 5 | Nebius Group | NBIS | 0001513845 | 6-K 25, 6-K/A 1, 20-F 1, 20-F/A 1 | 20-F 2026-04-30 | yes / Covered | AI cloud; US$3.5 billion facility (`0001104659-26-117978`) |
| 6 | Tower Semiconductor | TSEM | 0000928876 | 6-K 42, 20-F 1 | 20-F 2026-04-30 | yes / Covered | Analog and SiGe foundry; near-package optics for AI infrastructure (`0001178913-26-004972`) |
| 7 | Nokia | NOK | 0000924613 | 6-K 47, 20-F 1 | 20-F 2026-03-05 | yes / Covered | Its own words: "connectivity infrastructure, enabling the AI supercycle" (`0001104659-26-139382`) |
| 8 | United Microelectronics | UMC | 0001033767 | 6-K 61, 6-K/A 1, 20-F 1 | 20-F 2026-04-30 | no (Taiwan list: 2303) | Mature-node foundry; MOPS announcements mirrored on 6-K |
| 9 | ASE Technology Holding | ASX | 0001122411 | 6-K 24, 6-K/A 1, 20-F 1 | 20-F 2026-04-01 | no (Taiwan list: 3711) | Packaging and test; monthly revenue on 6-K |
| 10 | STMicroelectronics | STM | 0000932787 | 6-K 46, 20-F 1 | 20-F 2026-02-26 | no | Silicon photonics and lasers for AI data centres (`0000947871-26-001103`, `-001106`) |
| 11 | Nova | NVMI | 0001109345 | 6-K 21, 20-F 1 | 20-F 2026-02-17 | no | Metrology; record advanced-packaging revenue "driven by capacity expansions in HBM" (`0001178913-26-005034`) |
| 12 | Camtek | CAMT | 0001109138 | 6-K 14, 20-F 1 | 20-F 2026-03-19 | no | Inspection; "advanced packaging driven by the rapidly expanding demand for AI" (`0001178913-26-005000`) |
| 13 | ChipMOS Technologies | IMOS | 0001123134 | 6-K 50, 20-F 1 | 20-F 2026-04-14 | no (TWSE 8150, not on the Taiwan list) | Memory and driver-IC assembly and test; mirrors its MOPS filings in English |
| 14 | Silicon Motion | SIMO | 0001329394 | 6-K 17, 20-F 1 | 20-F 2026-04-30 | no | NAND and SSD controllers; Q3 sales +131% year on year (`0001193125-26-436478`) |

**Checked but not proposed first** (weaker AI-hardware case):
- Sony, SONY, 0000313838. 6-K 53, 20-F 2026-06-18. Image sensors. Many of
  its 6-Ks are buyback and RSU routine.
- Ericsson, ERIC, 0000717826. 6-K 53, 20-F 2026-03-12. Most 2026 6-Ks are
  weekly buyback reports.
- Himax, HIMX, 0001342338. 6-K 8, 20-F 2026-03-27. Display drivers; edge
  AI processors for glasses (`0001171843-26-007146`).
- Also found but off-theme: LG Display, Philips and SAP (20-F + 6-K).

### 5.2 Foreign-incorporated, but filing domestic forms (already covered)

| Company | Ticker | CIK | 2026 forms | Note |
|---|---|---|---|---|
| Celestica | CLS | 0001030894 | 10-K 1, 10-Q 3, 8-K 13 | Ontario. **Switched**: last 20-F 2024-03-11, last 6-K 2024-10-30, first 10-K 2025-03-03. Not a 40-F filer |
| NXP Semiconductors | NXPI | 0001413447 | 10-K 1, 10-Q 3, 8-K 15 | Netherlands |
| TE Connectivity | TEL | 0001385157 | 10-K 1, 10-Q 3, 8-K 9 | |
| Flex | FLEX | 0000866374 | 10-K 1, 10-Q 3, 8-K 24 | Singapore |
| Seagate Technology | STX | 0001137789 | 10-K 1, 10-Q 3, 8-K 13 | |
| Credo Technology | CRDO | 0001807794 | 10-K 1, 10-Q 3, 8-K 8 | Cayman; tracked, Covered |
| Mobileye | MBLY | 0001910139 | 10-K 1, 10-Q 3, 8-K 12 | Delaware |
| Fabrinet | FN | 0001408710 | 10-K 1, 10-Q 3, 8-K 5 | Cayman; tracked (DECISIONS 2026-12-15) |
| Logitech | LOGI | 0001032975 | 10-K 1, 10-Q 3, 8-K 6 | Off-theme |

### 5.3 No current SEC reporting

| Company | CIK | What EDGAR shows |
|---|---|---|
| Infineon | 0001107457 | ADR registrations only (F-6 2025-03-24, EFFECT 2025-04-01); last 20-F 2009-12-08 |
| Advantest | 0001158838 | F-6 2026-08-06, EFFECT 2026-08-11; last 20-F 2015-06-25 |
| ABB | 0001091587 | 15F-12B (deregistration) 2024-06-10; last 6-K 2024-05-23 |
| ASM International, Aixtron, BE Semiconductor, Tokyo Electron (TOELY), AUO | — | not in SEC's `company_tickers.json` under those tickers or names |

For these, news and home-market sources remain the only routes. Advantest
already has its consented issuer-release source (DECISIONS 2026-12-23).

## 6. Identity

### 6.1 Why TSMC and ASML show "Being added"

- `customer_coverage.company_status()` returns "Being added" for an
  `Unmapped` coverage row. Production's rows for `edgar:TSM` and
  `edgar:ASML` are `Unmapped` with no success ever (2027-01-02).
- They are unmapped because `resolved_identifiers` has no row for either.
  The 2026-12-15 entry in `design/DECISIONS.md` ("EDGAR identifier gap —
  resolve the 11 domestic filers, leave the 2 FPIs") held them back:
  "ASML and TSM stay unresolved until 20-F/6-K support is decided; nothing
  should report their absence as a fault."
- Arm, Nebius, Tower, Nokia and GlobalFoundries were resolved earlier.
  They are "Live", and their 6-Ks are scanned and dropped (2.3).

### 6.2 How to resolve them

- **The CIKs.** Both pass the resolver's own check today:
  `company_tickers.json` maps TSM → 1046179 ("TAIWAN SEMICONDUCTOR
  MANUFACTURING CO LTD") and ASML → 937966 ("ASML HOLDING NV"). The
  submissions records match, and both are "Large accelerated filer"
  FPIs filing 20-F.
- **The step.** `scripts/resolve_tracked_identifiers.py --ticker TSM
  --ticker ASML`: a dry run first, then the operator's production write,
  as for the 11 domestic filers on 2026-12-15.
- **What it changes.**
  - Coverage shows them "Live" after the next scan.
  - The Phase 1 gate admits their revenue and quarterly 6-Ks as Radar
    candidates, like GlobalFoundries' today.
  - Signals still shows none until PR F4, because the story adapter
    excludes 6-K.
  - "Live" on Coverage would then be true ("its own filing source has
    read it") but would say more than Signals delivers. We therefore
    propose resolving them in PR F4's release, not before (section 8).

### 6.3 Linking TSMC's EDGAR identity to its Taiwan entry

- **TSMC.** `src/config/taiwan_issuers.py` (PR 195) already has
  `tw:2330` with `same_company_as="edgar:TSM"`. One company, two
  identities, as taiwan-coverage §7 ¶1 planned.
- **UMC and ASE** (`2303`, `3711`) have no such link. When they are added
  on EDGAR (PR F6), their Taiwan entries gain `same_company_as="edgar:UMC"`
  and `"edgar:ASX"`.
- **ChipMOS** (8150) is not on the Taiwan list. If it is added to both,
  the same rule applies.
- **Per-share figures.** The link is at company level. Per-share figures
  differ by listing. TSMC's results release gives EPS "NT$29.43 (US$4.60
  per ADR unit)" (`0001046179-26-000726`). Never compare a per-share
  value across the two identities.

### 6.4 One event, several sources

taiwan-coverage §7 sets the rules: one company, one event key, the Taiwan
filing primary, unit-aware matching, the merge before tiering. The 6-K
evidence adds four refinements.

1. **The key.** (company, event type, period or fact date).
   - For monthly revenue the period is the company-month. It comes from
     the 6-K's table header, which must agree with `reportDate` (2026-11-30
     → 2026-11), and from TWSE's 資料年月 (`11511` → 2026-11).
   - For mirrored material information, use the event date the filer
     states. UMC and ChipMOS print the MOPS date, e.g. "Announcement on
     2026/12/16" and "filing at Market Observation Post System (MOPS) …
     on December 29, 2026" (`0001193125-26-511229`).
2. **Arrival order is not source priority.**
   - The 6-K arrives first on the open-data route: TWSE's November
     revenue table is dated 17 December (taiwan-coverage §2.1) and the
     6-K 10 December.
   - So the card is created from whichever source comes first. A later
     source **attaches** to it as a second official source, with its own
     link.
   - When both exist, the Taiwan filing is shown as the primary source.
   - The merge happens at ingestion, before the card's tier is set.
     Attaching a source with the same figures does not change the tier.
3. **Figures must match.**
   - Compare the 6-K's NT$ million value with TWSE's NT$ thousand value
     after conversion, within one unit of the coarser figure (NT$1
     million). November 2026: 561,907 vs 561,906.541, a match.
   - A mismatch beyond that keeps two cards and raises a review flag,
     never a silent choice.
4. **News attaches to the filing card.**
   - Production has CNBC's "TSMC's November sales jump as AI chip demand
     stays strong" (Early, published 2026-12-10 05:56 UTC) and "TSMC
     September sales hit another record as AI boom rolls on" (Early,
     2026-10-08 05:45 UTC).
   - Both came before the 6-K. So the news card exists first, and the
     filing card must absorb it through the existing same-story dedup,
     keyed on (company, company-month) rather than text similarity.
   - Until that works, the two would show as two cards. PR F5 tests that.

## 7. Timing

### 7.1 TSMC's monthly revenue: 6-K vs home-market release

**EDGAR acceptance.** All 24 revenue 6-Ks of January 2025 to December 2026
were accepted on the release day itself. The times ran from 18:04 to 20:01
Taipei (10:04–12:01 UTC), before the NYSE open.

| Filed | Accession | Accepted (UTC) | Taipei |
|---|---|---|---|
| 2026-12-10 | 0001046179-26-000870 | 11:25 | 19:25 |
| 2026-11-10 | 0001046179-26-000796 | 12:01 | 20:01 |
| 2026-10-08 | 0001046179-26-000680 | 10:12 | 18:12 |
| 2026-09-10 | 0001046179-26-000658 | 10:15 | 18:15 |
| 2026-08-10 | 0001046179-26-000471 | 10:28 | 18:28 |
| 2026-07-13 | 0001046179-26-000447 | 11:01 | 19:01 |
| 2026-06-10 | 0001046179-26-000367 | 10:18 | 18:18 |
| 2026-05-08 | 0001046179-26-000213 | 10:07 | 18:07 |
| 2026-04-10 | 0001046179-26-000136 | 10:14 | 18:14 |
| 2026-03-10 | 0001046179-26-000031 | 10:19 | 18:19 |
| 2026-02-10 | 0001046179-26-000015 | 12:00 | 20:00 |
| 2026-01-09 | 0001046179-26-000005 | 11:02 | 19:02 |
| 2025 (12 filings) | 0001046179-25-000002 … -000137 | 10:04–11:39 | 18:04–19:39 |

**The home-market release.**
- **MOPS time: not measured.** We did not read MOPS (terms), and
  `pr.tsmc.com` is outside this environment's allowed hosts.
- **An upper bound from our own store.** CNBC reported the November
  figure at 05:56 UTC (13:56 Taipei) and the September figure at 05:45 UTC
  (13:45 Taipei). So the figures were public at least **5 h 29 min** and
  **4 h 27 min** before the 6-Ks were accepted (11:25 and 10:12 UTC).
- **The open-data route.** TWSE's November table is dated 1151217, 17
  December (taiwan-coverage §2.1). The 6-K is about **a week earlier**
  there. That is one month observed, and whether the table is rebuilt
  earlier in the month is still unknown.
- **In practice.** The 6-K is the first official English copy Eeva can
  read, the same evening in Taipei, hours after the news. It is not
  first to market.

### 7.2 Other filers

- **Nokia** prints its release time in each stock exchange release. We
  compared it with EDGAR acceptance:

| Release (as printed) | UTC | 6-K accepted (UTC) | Lag | Accession |
|---|---|---|---|---|
| 22 October 2026 at 08:00 EEST (Q3 interim report) | 05:00 | 11:51 | 6 h 51 min | 0001104659-26-117972 |
| 9 November 2026 at 18:00 EET | 16:00 | 18:15 | 2 h 15 min | 0001104659-26-124366 |
| 13 November 2026 at 17:00 EET | 15:00 | 17:05 | 2 h 05 min | 0001104659-26-126794 |
| 1 December 2026 at 8:00 EET | 06:00 | 11:00 | 5 h 01 min | 0001104659-26-132970 |
| 8 December 2026 at 17:00 EET | 15:00 | 17:26 | 2 h 27 min | 0001104659-26-135481 |
| 21 December 2026 at 12:00 EET | 10:00 | 12:47 | 2 h 48 min | 0001104659-26-139382 |

  Releases made before the US opens wait for EDGAR's working hours.
- **UMC** bundles MOPS announcements. In 14 6-Ks (5 October to 16
  December 2026), 22 of 35 announcements were filed on EDGAR the same
  day, and 13 were later:
  - 1 day (1); 2 days (4); 4, 5 and 6 days (1 each); 7 days (3); 8 days
    (1); 15 days (1);
  - the slowest were a news clarification (6 days, `0001193125-26-419602`),
    facility acquisitions (7–8 days, `0001193125-26-487665`) and insider
    trading (15 days, `0001193125-26-429369`);
  - monthly revenue was same-day.
  UMC's 6-K is therefore not a timely mirror for events.
- **ChipMOS** filed the same calendar day as its MOPS filing, at about
  18:00–19:10 Taipei, and states the MOPS date in the 6-K
  (`0001193125-26-511229`: "our filing at Market Observation Post System
  (MOPS) … on December 29, 2026", accepted 11:05 UTC that day).
- **ASE's** six sampled monthly-revenue 6-Ks:
  - five were accepted on their release's dateline day, at 10:03–11:07
    UTC (18:03–19:07 Taipei);
  - the July one was later in the day, at 13:26 UTC (21:26 Taipei,
    `0000950103-26-010427`);
  - the September-revenue release is dated "october 12, 2026" but was
    accepted on 13 October at 10:04 UTC (`0000950103-26-015458`), one day
    after its dateline.
- **US-hours filers** file after the US close, on the release day:
  - Arm's results 6-Ks were accepted at 20:02–21:02 UTC (16:02 ET), before
    the results call it announces for "17:00 Eastern Time"
    (`0001973239-26-000141`, `-000113`, `-000062`);
  - Silicon Motion's Q3 results 6-K was accepted at 22:30 UTC on 28
    October (`0001193125-26-436478`). Its earlier notice said results
    would come "after the market closes on October 28, 2026"
    (`0001193125-26-417926`).
- **ASML's** results 6-Ks were accepted at 10:01–10:05 UTC (12:01 CEST on
  14 October 2026). The exhibit does not state its release time, so the
  lag is unknown.

## 8. Build plan (small PRs, each dormant until reviewed)

- **Order.** Each PR ships off by default, behind a flag of the existing
  shape.
- **Verification.** Fixtures first, from this research's stored documents
  (the accession numbers above). Then one live observation.
- **Live reads.** No PR adds live calls in tests. Live reads go through
  the production `EdgarClient` and its throttle.

| PR | Delivers | Flag | Verify |
|---|---|---|---|
| **F1** | 6-K document map. Read `-index.htm`; pick the content documents (EX-99* in Seq order, else the 6-K body after the signature); split multi-announcement documents (UMC, Nokia, STMicro); mark oversized statement exhibits. Pure parser plus a fetch step in the Radar scan, storing the map only | `EDGE_EDGAR_6K_DOCUMENT_MAP_ENABLED` (off) | Fixtures from 16 filers' stored indexes and documents; every sampled 6-K maps to at least one content block or an explicit "no content" |
| **F2** | Content classifier, shadow mode. Classes and categories of section 3.1 from each announcement's title and opening text, with a lexicon built from the real titles above. The filename gate stays as is. Store the class; publish nothing | `EDGE_EDGAR_6K_CLASSIFIER_SHADOW_ENABLED` (off) | Backtest over every 2026 6-K of the 14 companies in 5.1 (about 450 filings): a table per class, reviewed before F3. The 15 currently admitted must be explained one by one |
| **F3** | Headlines. The title-span extractor with per-filer layouts (4.1), reusing `is_grounded_in()` and the 160-character cap. The TSMC revenue template (4.2), with the NT$ unit-scale rule in `is_structured_headline_filed()` and its three in-filing checks | — (pure code) | TSMC November 2025 and 2026 fixtures give the template; a tampered table value, a mismatched NT$ thousand section or another month's table gives the fallback |
| **F4** | Stories. 6-K categories and tiers in `FILING_CATEGORY_TIERS`; the EDGAR story adapter admits 6-K announcements and 20-F; High needs an excerpt from the content block (the existing figures/excerpt invariant). Then the operator resolves TSM and ASML (6.2) | `EDGE_EDGAR_FPI_STORIES_ENABLED` (off) | Shadow run over the F2 store: counts per tier; the High list reviewed by hand; an empty excerpt never above Background |
| **F5** | Merges. The event key of 6.4; attach later sources (TWSE row, 6-K, news) to one card; unit-aware figure match; review flag on mismatch. Depends on Taiwan T7 for the TWSE side; the news side works without it | — | Fixtures: November 2026 TSMC 6-K + TWSE row + CNBC story → one card, three sources; a 1% mismatch → two cards and a flag; UMC's bundled 6-K → one card per announcement |
| **F6** | Registry. The seven untracked companies of 5.1 (UMC, ASE, STMicro, Nova, Camtek, ChipMOS, Silicon Motion), after their "why" lines are reviewed; `same_company_as` for UMC and ASE on the Taiwan entries | — (data) | Each CIK checked by a test against a stored submissions fixture, not the network |
| **F7** | Publish. Turn F4 on for TSMC and ASML first, then the rest, and watch one month of cards before widening | F4's flag, per company list | Browser smoke test; a failed read shows "unavailable"; the Coverage status matches the Signals output |

## 9. Still unknown

- **MOPS release times** for TSMC, UMC, ASE and ChipMOS. We bounded
  TSMC's from news timestamps only. Measuring them needs either a
  TWSE-agreed route (taiwan-coverage §3.4) or the company sites, which
  this environment cannot reach.
- **ASML's and STMicro's release times.** Not printed in their 6-Ks.
- **Whether TWSE's revenue table is rebuilt daily.** If it is, the week's
  gap in 7.1 may be shorter for some companies (taiwan-coverage §10).
- **40-F in practice.** No 40-F filing was read. No current candidate
  files one.
- **The worker's handling of rejected 6-Ks.** 2.3 shows no trace of them
  in production. We did not check whether the scan's lookback window or
  the filing-event write path also plays a part.
- **The full 2026 6-K population.** We sampled 5–14 per filer (133). The
  class proportions in 3.1 are from that sample, not from all 2026 6-Ks
  (541 across the 16 sampled filers). PR F2's backtest measures them.
- **Title layouts.** Per-filer layouts were seen on at most 14 filings
  each. An agent or template change at a filer breaks its layout. F3 must
  fall back, not guess.
- **The tier lines for monthly revenue.** The −20%/+50% YoY lines are the
  Taiwan placeholders. They need six months of rows.
- **Decisions in 3.2** (chairman changes, TSMC's revenue tier, per-
  announcement tiers) and the unit-scale rule in 4.2 need the product
  owner's answer.

## 10. Sources

**SEC rules and access**
- Form 6-K instructions: https://www.sec.gov/files/form6-k.pdf
- Form 20-F instructions: https://www.sec.gov/files/form20-f.pdf
- Form 40-F instructions: https://www.sec.gov/files/form40-f.pdf
- Fair access and user agents: https://www.sec.gov/os/accessing-edgar-data
- Ticker to CIK map: https://www.sec.gov/files/company_tickers.json

**Submissions records** (`https://data.sec.gov/submissions/CIK…json`)
- TSMC 0001046179, ASML 0000937966, UMC 0001033767, ASE 0001122411
- Arm 0001973239, Sony 0000313838, STMicro 0000932787, Nokia 0000924613
- Ericsson 0000717826, Tower 0000928876, Nova 0001109345, Camtek 0001109138
- Himax 0001342338, Silicon Motion 0001329394, ChipMOS 0001123134
- Nebius 0001513845, GlobalFoundries 0001709048, Celestica 0001030894
- NXP 0001413447, Logitech 0001032975, TE Connectivity 0001385157
- Flex 0000866374, Seagate 0001137789, Credo 0001807794, Mobileye 0001910139
- Fabrinet 0001408710, Infineon 0001107457, Advantest 0001158838
- ABB 0001091587, Philips 0000313216, SAP 0001000184, LG Display 0001290109
- Cameco 0001009001, Thomson Reuters 0001075124

**Filing indexes and documents read.** The 133 sampled 6-Ks are the most
recent 14 (TSMC, UMC), 12 (ASE), 10 (ASML, Arm, STMicro), 8 (Sony, Tower,
ChipMOS), 6 (Nokia, Ericsson, Nova, Camtek) and 5 (Himax, Silicon Motion,
Nebius) 6-K or 6-K/A filings in each filer's submissions record as of
2027-01-02. Those cited individually above:
- TSMC:
  - 0001046179-26-000884, -000878, -000876, -000870, -000807
  - 0001046179-26-000805, -000801, -000800, -000797, -000796
  - 0001046179-26-000728, -000726, -000680, -000660
  - 0001046179-25-000137; 20-F 0001628280-26-025362
- ASML: 0001628280-26-065813, -048235, -026703, -025147, -016671, -011377
- UMC:
  - 0001193125-26-498401, -495184, -492561, -487665, -464702
  - 0001193125-26-456932, -448404, -444403, -435003, -434992
  - 0001193125-26-429369, -419602, -414888, -413417
- ASE: 0000950103-26-019019, -017186, -016324, -016323, -015458, -013682,
  -012092, -011351, -010427; 0001193125-26-329634
- Arm: 0001973239-26-000161, -000155, -000142, -000141, -000135, -000128,
  -000117, -000114, -000113, -000062
- Sony: 0001104659-26-136797, -134157, -126552, -125990, -123129,
  -122964, -122935; 0001193125-26-454312
- STMicro: 0000947871-26-001112, -001106, -001103, -001078, -001067,
  -001042, -001024, -001014, -001013; 0000932787-26-000096
- Nokia: 0001104659-26-139382, -135481, -132970, -126794, -124366, -117972
- Ericsson: 0001628280-26-081208, -080548, -078749, -078748, -077617,
  -076147
- Tower: 0001178913-26-005440, -005369, -004972, -004949, -004761,
  -004755, -004752
- Nova: 0001178913-26-005794, -005111, -005034, -004951, -004775, -004385
- Camtek: 0001178913-26-005000, -004769, -004767, -003681, -003316
- Himax: 0001171843-26-007146, -005436, -005288, -004416, -004076
- Silicon Motion: 0001193125-26-473064, -436478, -424083, -417926, -397926
- ChipMOS: 0001193125-26-513910, -511229, -511228, -511227, -507315,
  -492565, -473004, -454337
- Nebius: 0001104659-26-126238, -126008, -117978, -112824, -105749
- GlobalFoundries: 0001709048-26-000259

**Repository**
- `src/data_access/edgar/client.py`, `edgar_rules.py` (`evaluate_six_k`),
  `scan_service.py`
- `src/data_access/daily_news/edgar_filing_candidate_adapter.py`,
  `filing_signal_tiers.py`, `filing_event_headline.py`
- `src/logic/customer_coverage.py`, `src/config/taiwan_issuers.py`,
  `src/config/tracked_companies.py`
- `tests/fixtures/taiwan/openapi_responses_20270102.json`
- `design/EDGAR_FOREIGN_PRIVATE_ISSUER_20F_6K_ADMISSION_DESIGN.md`,
  `design/research/taiwan-coverage.md`, `design/DECISIONS.md`
  (2026-12-15, 2026-12-23)

**Production (read-only, 2027-01-02).** Tables `instrument_lane_coverage`,
`resolved_identifiers`, `filing_events` with `candidates`, and
`editorial_stories`.

# Taiwan coverage: research (no code)

Research only, 2027-01-02. This document adds no code, registry entry,
flag or schema. It asks whether Taiwan can be covered on the same rules as
Korea (OpenDART) and Japan (EDINET):
- every item comes from an official source and is quote-verified;
- headlines are deletion-only spans or structured-field templates
  (`CLAUDE.md`, `design/EVIDENCE_RULES.md` R2);
- we fail closed;
- we use no paid data. TDnet was skipped for Japan on that ground
  (`design/DECISIONS.md`, "EDINET (Japan) pilot — planning Gate 0").

**How it was checked.** Requests were made from this cloud session on
2027-01-02, about 00:40–00:55 UTC (08:40–08:55 Taipei):
- the user agent was a generic `research-client/1.0`;
- there was one request per page, with pauses between them;
- robots.txt was read first on every host.

Where a host refused us, we stopped at the refusal and did not try another
URL on it. Chinese is quoted as published. The English glosses next to it
are ours unless an official English text is cited.

## 0. Answers in brief

1. **A free, licensed route exists, but it is a daily batch, not a live
   feed.**
   - TWSE and TPEx each publish an OpenAPI. It includes "daily material
     information" (每日重大訊息), "monthly revenue" (每月營業收入彙總表) and
     "company basic data" (基本資料).
   - The same datasets are listed on the government open-data portal
     under the Open Government Data License v1.0. That licence allows
     commercial reuse, with attribution.
   - The material-information endpoints hold **only the latest day**. No
     history is served and there is no date parameter.
   - Both tables are rebuilt once a day: TWSE's at about 05:24 Taipei and
     TPEx's at about 23:30 Taipei. Items therefore reach us overnight, not
     as filed.
2. **MOPS itself, the live system, is not a route we can use on its
   own.**
   - Its pages are a single-page app over an undocumented internal API.
   - TWSE's terms forbid automated download "非依臺灣證券交易所同意之方式"
     (other than by a method TWSE has agreed to).
   - They also require written consent to reuse site content, except
     data TWSE has licensed to the open-data portal.
3. **English versions exist but are off-limits to us.**
   - TWSE's current rule requires listed companies to file material
     information "in Chinese and English" (Article 6).
   - The English versions live on eMOPS, whose robots.txt disallows every
     crawler except bingbot. We stopped there.
   - English therefore needs TWSE's permission. Until then we show
     Chinese plus a labelled machine translation.
4. **Structured headlines are feasible.**
   - The monthly-revenue table is fully structured.
   - Material information arrives as numbered field templates. The
     asset-acquisition template (第20款) has 31 numbered fields: amount in
     NT$ thousand, counterparty, related party or not, and more.
   - Free-text items can only get deletion-only spans of their subject
     line (主旨).
5. **Monthly revenue** should be its own event type:
   - default **Background**, **Early** only on a large year-on-year move,
     **never High** on its own;
   - one card per company-month, merged with the company's own
     self-settled revenue announcement and, for TSMC, with its 6-K.
6. **Three hosts refused us:** eMOPS (robots), dsp.twse.com.tw (firewall
   page) and cgc.twse.com.tw (security block page). We stopped on each.
   Section 10 lists what is still unknown as a result.
7. **Who to ask.** TWSE's open-data contact is opendata@twse.com.tw, listed
   on the TWSE datasets; TPEx's contact is listed on its datasets. The
   written questions are in section 3.4. This mirrors the Advantest
   consent (`design/DECISIONS.md`, 2026-12-23).

## 1. What this environment could reach

| Host | robots.txt | Result | What we did |
|---|---|---|---|
| `openapi.twse.com.tw` | 404 (none) | 200 JSON | Read the Swagger spec and three endpoints |
| `www.tpex.org.tw` (`/openapi/`) | redirects to a 404 page (none) | 200 JSON | Read the Swagger spec and three endpoints; one TLS error on the first try, then fine |
| `data.gov.tw` | `Allow: /` | 200 | Read the licence and five dataset records |
| `www.twse.com.tw` | `Disallow: /epaper/`, `/FTSE/`, else `Allow: /` | 200 | Read the terms of use |
| `mops.twse.com.tw` | 404 (none) | 200 app shell | Read the front page and the script bundle's route list; **no data API called** (see 3.2) |
| `emops.twse.com.tw` | `User-Agent: *` / `Disallow: /` (only bingbot allowed) | — | **Stopped.** Read robots.txt only |
| `twse-regulation.twse.com.tw` | 404 (none) | 200 | Read the material-information rule (English and Chinese) |
| `law.moj.gov.tw` | not read | 200 | Read the Securities and Exchange Act, Article 36 |
| `dsp.twse.com.tw` | not read | 200 with an HTML error page: "This page can't be displayed. Contact support…" | **Stopped.** One request (the January 2026 material-information Q&A PDF) |
| `cgc.twse.com.tw` | robots.txt itself returned "FOR SECURITY REASONS, THIS PAGE CAN NOT BE ACCESSED" | — | **Stopped.** One header-only request followed before the block text was read; nothing after |
| `mopsfin.twse.com.tw` | not tried | — | Not on the allowlist; it is the CSV mirror the open-data records point to |

Sources: https://openapi.twse.com.tw/robots.txt, https://www.tpex.org.tw/robots.txt,
https://data.gov.tw/robots.txt, https://www.twse.com.tw/robots.txt,
https://mops.twse.com.tw/robots.txt, https://emops.twse.com.tw/robots.txt,
https://twse-regulation.twse.com.tw/robots.txt,
https://dsp.twse.com.tw/public/static/downloads/listedCompany/「重大訊息發布應注意事項參考問答集」11501_20260113142657.pdf,
https://cgc.twse.com.tw/robots.txt.

## 2. Official sources

### 2.1 TWSE OpenAPI (listed companies, 上市)

- **What.** 143 GET endpoints, grouped under seven tags: corporate
  governance (公司治理), trading, financial statements, indices, warrants,
  other, and brokers. The spec's description links the TWSE terms and the
  open-data licence. Source: https://openapi.twse.com.tw/v1/swagger.json.
  These three matter:

| Endpoint | Content | Observed 2027-01-02 |
|---|---|---|
| `/v1/opendata/t187ap04_L` | 上市公司每日重大訊息 (listed companies' daily material information). Fields: 出表日期, 發言日期, 發言時間, 公司代號, 公司名稱, `主旨 ` (with a trailing space in the key), 符合條款, 事實發生日, 說明 | 4 items, all 發言日期 1160101 (2027-01-01, a holiday); table date 1160102 |
| `/v1/opendata/t187ap05_L` | 上市公司每月營業收入彙總表 (monthly revenue). Fields: 出表日期, 資料年月, 公司代號, 公司名稱, 產業別, current / last month / same month last year, MoM %, YoY %, cumulative current / last year, cumulative YoY %, 備註 | 1,090 rows, all for 資料年月 11511 (November 2026), table date 1151217 |
| `/v1/opendata/t187ap03_L` | 上市公司基本資料 (company basic data). Includes 公司代號, 公司名稱, 公司簡稱, 外國企業註冊地國, 產業別, 上市日期, 實收資本額, **英文簡稱** (English short name), 網址 | 1,101 companies |

Sources: https://openapi.twse.com.tw/v1/opendata/t187ap04_L,
https://openapi.twse.com.tw/v1/opendata/t187ap05_L,
https://openapi.twse.com.tw/v1/opendata/t187ap03_L.

- **Format.** JSON arrays of flat string fields. Every value is a string,
  numbers included.
- **Speed.**
  - The HTTP `Last-Modified` header of all three was Fri, 01 Jan 2027
    21:24 GMT (05:24 on 2 January, Taipei). That is a daily batch.
  - The material-information table held the previous calendar day's
    items only.
  - The revenue table's 出表日期 is 17 December for November data, though
    revenue is due by the 10th (Article 36, §5). We can't yet tell whether
    the table is rebuilt daily as late filers arrive or only lags.
  - This has to be measured daily before any tier depends on timing
    (PR T1, section 9).
- **History.** None is served. The endpoints take no parameters. A
  history has to be accumulated by us from the day we start.
- **Rate limits.**
  - None published, in the spec or in the open-data records.
  - The responses carried no rate-limit headers (`Cache-Control: private,
    no-store`, `X-Cache: HIT`).
  - We did not probe for a limit. A daily batch needs one or two polls a
    day.

### 2.2 TPEx OpenAPI (OTC-listed companies, 上櫃)

- **What.** 225 endpoints, server `https://www.tpex.org.tw/openapi/v1`. The
  description links TPEx's terms. Source:
  https://www.tpex.org.tw/openapi/swagger.json. It also covers the emerging
  board (興櫃), which we exclude.

| Endpoint | Content | Observed |
|---|---|---|
| `/mopsfin_t187ap04_O` | 上櫃公司每日重大訊息. Keys **differ from TWSE's**: `Date`, 發言日期, 發言時間, `SecuritiesCompanyCode`, `CompanyName`, 主旨, 符合條款, 事實發生日, 說明 | 75 items, all 發言日期 1151231; `Date` 1160101 |
| `/mopsfin_t187ap05_O` | 上櫃公司每月營業收入彙總表 (same field names as TWSE) | 900 rows, 資料年月 11511, table date 1151217 |
| `/mopsfin_t187ap03_O` | 上櫃股票基本資料. English keys; the English short name is `Symbol` | 906 companies |
| `/mopsfin_t187ap05_OB` | 發行公司營收創新高一覽表(上櫃) (TPEx companies at a revenue record high) | not fetched |

Sources: https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap04_O,
https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O,
https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O.

- **Speed.** `Last-Modified` was Fri, 01 Jan 2027 15:30–15:34 GMT (23:30
  Taipei): a daily batch, a few hours before TWSE's.
- **History and rate limits.** As for TWSE: none served, none published.

### 2.3 The government open-data portal (data.gov.tw)

The portal's dataset records point at the OpenAPIs above and at CSV copies
on `mopsfin.twse.com.tw`. Read through its dataset API
(`https://data.gov.tw/api/v2/rest/dataset/<id>`):

| Dataset | Title | Publisher contact | Update | Licence code | CSV |
|---|---|---|---|---|---|
| [18415](https://data.gov.tw/dataset/18415) | 上市公司每日重大訊息 | opendata@twse.com.tw | daily | 1 | `mopsfin.twse.com.tw/opendata/t187ap04_L.csv` |
| [18418](https://data.gov.tw/dataset/18418) | 上櫃公司每日重大訊息 | TPEx (listed on the record) | daily | 1 | `…/t187ap04_O.csv` |
| [18419](https://data.gov.tw/dataset/18419) | 上市公司基本資料 | opendata@twse.com.tw | monthly | 1 | `…/t187ap03_L.csv` |
| [18420](https://data.gov.tw/dataset/18420) | 上市公司每月營業收入彙總表 | opendata@twse.com.tw | "yearly" in the record | 1 | `…/t187ap05_L.csv` |
| [56510](https://data.gov.tw/dataset/56510) | 上櫃公司每月營業收入彙總表 | TPEx (listed on the record) | monthly | 1 | `…/t187ap05_O.csv` |

- **Licence.** Every record says "授權說明網址: http://data.gov.tw/license",
  and the English record pages name the licence as "Open Government Data
  License, version 1.0". Source: https://data.gov.tw/en/datasets/18415.
- **Provider.** Dataset 18415 names the Financial Supervisory Commission's
  Securities and Futures Bureau as the data provider organisation and TWSE
  as the contact. Source: https://data.gov.tw/api/v2/rest/dataset/18415.
- **Update field.** Dataset 18420's "yearly" update field does not match
  the monthly data. This is noted as a catalogue inconsistency, not relied
  on.

### 2.4 MOPS (公開資訊觀測站, mops.twse.com.tw)

- **What it is.** The system companies file into, and the live source.
- **How it is built.** `https://mops.twse.com.tw/` redirects to `/mops`,
  a single-page app (`/mops/assets/index.js`) that calls an internal
  `/mops/api/…` endpoint through a web worker.
- **What it offers.** Its route table lists, among about 300 pages:
  - 即時重大訊息 (real-time material information, `t05sr01_1`);
  - 當日重大訊息 (today's, `t05st02`);
  - 歷史重大訊息 (history, `t05st01`);
  - 重大訊息主旨全文檢索 (subject full-text search, `t51sb10_q1`);
  - the monthly-revenue and financial-report pages.
  Source: https://mops.twse.com.tw/mops/assets/index.js.
- **Documentation.** No public API document exists for it, and it is not
  on the open-data portal.
- **What we did.** We read only the script bundle, to learn what the
  system offers. **We called no MOPS data endpoint.** The reason is the
  terms (3.2), not any block.

### 2.5 eMOPS (emops.twse.com.tw), the English MOPS

- **robots.txt**, in full:
  ```
  User-Agent: *
  Disallow: /

  User-Agent: bingbot
  Allow: /
  ```
  Source: https://emops.twse.com.tw/robots.txt.
- **What we did.** We stopped there and fetched nothing else.
- **Unknown as a result.** What eMOPS publishes, in what format, how fast,
  and how an English item links to its Chinese original (see section 4).

### 2.6 The rule and the law behind the data

- **The rule.** 臺灣證券交易所股份有限公司對有價證券上市公司重大訊息之查證暨公開處理程序
  ("Procedures for Verification and Disclosure of Material Information of
  Companies with Listed Securities"):
  - Chinese text last amended 民國 115 年 09 月 30 日 (2026-09-30).
  - The English page says "2026.09.30 (Articles 4 amended, English
    version coming soon)" and "Current English version amended on
    2025.04.08".
  - Sources: https://twse-regulation.twse.com.tw/TW/law/DAT0201.aspx?FLCODE=FL007111,
    https://twse-regulation.twse.com.tw/EN/law/DAT0201.aspx?FLCODE=FL007111.
- **Article 4 ¶1** lists 51 numbered subparagraphs (款). The 符合條款 field
  on each item carries one of these numbers (section 6).
- **Article 6: filing deadlines.** Material information must be input "two
  hours before the beginning of trading hours on the trading day following
  the date of occurrence of the event", or simultaneously with an earlier
  press release. Within an hour for a trading halt (subparagraph 40).
  Within two hours of discovering market-moving media reports.
- **Article 6: date of occurrence.** The "date of occurrence" is the
  earliest of agreement, signing, payment, order, title transfer or board
  resolution.
- **Article 6: time and language.** "The filing time limits … shall be
  based on Taiwan time, and the filings or explanations shall be input in
  Chinese and English" (official English translation, same page).
- **Article 3: updates.** Where a later event materially changes a
  published item, the company must update or supplement it "pursuant to
  the same provisions that governed reporting of the original". Chinese:
  "應依原申報條款即時更新或補充說明相關內容".
- **Securities and Exchange Act, Article 36 ¶1:**
  - the annual report within three months of year end;
  - the Q1–Q3 reports within 45 days of quarter end;
  - "三、於每月十日以前，公告並申報上月份營運情形" (by the 10th of each
    month, publish and file the previous month's operating results);
  - ¶3: events with a material effect on shareholders' equity or prices
    within two days.
  - Source: https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=G0400001&flno=36.
- **Not found.** The TPEx counterpart rule (對有價證券上櫃公司重大訊息之查證暨公開處理程序).
  Searches surfaced only TPEx announcements about single amendments, for
  example https://www.tpex.org.tw/storage/eb_data/11004/11000570441.html.
  See section 10.

## 3. Terms, licences, robots

### 3.1 The open-data licence (OGDL v1.0)

- **The grant (§2.1, official English text):** "The Data Providing
  Organization grants User a perpetual, worldwide, non-exclusive,
  irrevocable, royalty-free copyright license to reproduce, distribute,
  publicly transmit … compile, adapt to the Open Data provided for any
  purpose, including but not limited to making all kinds of Derivative
  Works either as products or services."
- **No other permission needed (§2.3):** "Any additional written offer or
  other formality for copyright license from the Data Providing
  Organization is not required, if User makes use of Open Data in
  compliance with the License."
- **Attribution is mandatory (§3.2):** "If User fails to comply with the
  attribution requirement, the rights granted under this License shall be
  deemed to have been void ab initio."
  - The required statement has the form: 提供機關／單位 [年份]
    [開放資料釋出名稱與版本號] "此開放資料依政府資料開放授權條款 (Open
    Government Data License) 進行公眾釋出…"
  - It links https://data.gov.tw/license.
- **Compatibility (§4.2):** the licence is compatible with CC BY 4.0.
- **Limits.**
  - §2.4: no patent or trademark rights, so no logos.
  - §1.3: "Open Data" is data the provider "owns its copyright in whole or
    has full authority to provide it to third parties in sublicensing
    way".
- Source: https://data.gov.tw/license.

### 3.2 TWSE website terms (covers www.twse.com.tw, the OpenAPI and MOPS)

- **Automated downloads:**
  > 非依臺灣證券交易所同意之方式或經臺灣證券交易所同意者，禁止透過包括但不限於自動化裝置、指令碼、自動程式、蜘蛛程式、爬蟲程式或擷取程式等方式下載本網站之軟體或資料。

  Our gloss: unless by a method TWSE has agreed to, or with TWSE's
  consent, downloading the site's software or data by automated devices,
  scripts, bots, spiders, crawlers or scrapers is prohibited.

- **Reuse of content:**
  > 任何人除非事前取得台灣證券交易所或其他權利人之書面同意，不得逕自使用、修改、重製、公開播送、改作、散布、發行、公開發表…，但臺灣證券交易所已授權「政府資料開放平臺」提供公眾使用之本網站資料，不在此限。您如要引用或轉載本網站內容，請以適當方式清楚註明資料來源，並確保資料完整性，不得任意增刪。

  Our gloss: no use, modification, reproduction, distribution or
  publication without prior written consent, **except site data TWSE has
  licensed to the open-data platform**. Anyone quoting or reposting site
  content must cite the source clearly, keep the data complete, and not
  add to it or cut it arbitrarily.

Source: https://www.twse.com.tw/zh/terms/use.html (the older
`/zh/page/terms/use.html` link in the Swagger spec redirects there).

### 3.3 TPEx website terms

- **Automated downloads (§5):** the same clause, with 櫃檯買賣中心 in place
  of TWSE.
- **Reuse (§7):** the same, with 販售 (sale) added to the prohibited acts,
  and the same exception: "但櫃檯買賣中心已授權「政府資料開放平臺」(http://data.gov.tw) 提供公眾使用之本網站資料，不在此限".
- **Also §7:** the same citation and integrity sentence.
- Source: https://www.tpex.org.tw/zh-tw/gtsm_disclaimer.html?l=zh-tw
  (linked from the TPEx Swagger spec as `/web/inc/gtsm_disclaimer.php`).

### 3.4 What that means for a paid product, and what is unclear

- **The OpenAPI datasets.** These are the data the exchanges have licensed
  to the open-data platform: material information, monthly revenue and
  company basics (2.3). Our reading:
  - Republishing titles (主旨), dates and short excerpts with a link, in
    a paid product, is allowed under OGDL §2.1, with the attribution
    statement on every page that shows them.
  - The exchanges' consent requirement does not apply, by their own
    exception.
- **Unclear 1: automated fetching of the OpenAPI.** The download clause
  forbids automated fetching except "by a method TWSE has agreed to". We
  read a published OpenAPI whose description says "歡迎各位介接使用"
  ("you are welcome to integrate with it") as such a method. The terms
  don't say so in terms.
- **Unclear 2: whose copyright the 說明 text is.** The 說明 (description)
  is written by each company, not by the exchange. OGDL §1.3 covers data
  the provider owns or may sublicense. We have not seen TWSE state that
  its grant covers company-authored text.
- **Unclear 3: deletion-only spans.** The citation sentence asks quoters
  not to cut content arbitrarily (不得任意增刪), and our headline rule
  takes deletion-only spans of the 主旨. OGDL §2.1 explicitly allows
  adaptation, so the licence seems to govern. We should still ask.
- **Unclear 4: linking.** Whether a link to the MOPS page for the item is
  acceptable, and which URL form. MOPS's app routes are fragment URLs
  (`/mops/#/web/t05st01`); we could not see a stable per-item URL without
  calling the app's API.
- **MOPS and eMOPS directly.** Not covered by the exception. Automated
  access needs TWSE's agreement, and eMOPS's robots.txt excludes us. **Do
  not use them without written consent.**
- **Who to ask:**
  - TWSE: opendata@twse.com.tw, the contact on datasets 18415, 18419 and
    18420.
  - TPEx: the contact named on datasets 18418 and 56510.
  - The message would be written in the Advantest pattern (ask in
    writing, record the answer in `design/DECISIONS.md`, ship dormant
    until then).
- **What to ask:**
  1. May we fetch the OpenAPI endpoints automatically, once or twice a
     day?
  2. Does the OGDL grant cover the company-written 主旨 and 說明?
  3. May we show subjects, dates and short excerpts, and subject spans
     with words removed, in a paid product with attribution and a link?
  4. Which MOPS URL should each item link to?
  5. May we read eMOPS's English versions, or are they available as open
     data?
  6. Is there a documented rate limit?
  7. Is there an official history (back file) under the same licence?
- **Paid data.** TWSE and TPEx both sell information products (TPEx's
  footer links "資訊購買"). Our stance is unchanged: we don't buy data.

## 4. English

- **Required for TWSE companies.**
  - Rule: Article 6 ¶4 of the current TWSE rule requires TWSE-listed
    companies to input material information "in Chinese and English"
    (official translation, 2.6).
  - Phase-in: a search snippet of TWSE's 2020 announcement describes four
    phases, with all TWSE-listed companies covered from 2024. We could not
    read that page (cgc.twse.com.tw blocked us), so the phase dates are
    **not verified**.
  - Source:
    https://twse-regulation.twse.com.tw/EN/law/DAT0201.aspx?FLCODE=FL007111.
- **TPEx companies: unknown.** We did not find the TPEx rule text
  (section 10).
- **Where the English lives.** eMOPS, which we may not crawl (2.5). The
  OpenAPI material-information tables carry **Chinese only**, with no
  English field. The company-basics tables carry only an English *short*
  name (TWSE `英文簡稱`, TPEx `Symbol`).
- **Linking English to Chinese.** How eMOPS ties an English item to its
  Chinese original is **unknown** (we could not look). A plausible key is
  stock code + 發言日期 + 發言時間 + 符合條款, but we have not verified
  it.
- **What we can show until TWSE says yes:**
  - the Chinese original, quote-verified;
  - plus, where we add one, a machine translation labelled with the
    existing wording: "Machine translation (DeepL) · not the filing's own
    words" (`src/logic/evidence_labels.py`).
  - Structured-field headlines need no translation, only reviewed English
    labels (section 6.3).
- **Dual-listed companies.** TSMC, for example, publish their own English
  (their 6-Ks and press releases). That is a separate official source
  (section 7).

## 5. Data details that could bite us

| Issue | What we saw | Handling |
|---|---|---|
| **ROC (民國) dates** | 出表日期 `1160102` (ROC 116 = 2027), 資料年月 `11511` (Nov 2026), 事實發生日 `1151231`. Inside 說明, the same dates appear as `115/12/31` and `116/01/01`. But company basics give 成立日期 `19870221` and 上市日期 `19940905` in **Gregorian** | A parser per field, never a guess. ROC year + 1911. A 7-digit date, 5-digit year-month or `yyy/mm/dd` is ROC; an 8-digit date is Gregorian. Anything else fails closed |
| **Taipei time** | 發言時間 `92125`, `124434`, `183904`: HHMMSS, Taipei time (UTC+8, no DST), with **the leading zero dropped** | Left-pad to six digits; store UTC with `+08:00` applied; show the filed local time. Article 6 says deadlines are "based on Taiwan time" |
| **Timestamps vs batch** | Items filed through the day surface in one overnight table | Store 發言日期/時間 as the event time and our fetch time separately. Never present fetch time as filing time |
| **Traditional Chinese labels** | 說明 is a numbered template: `1.事實發生日:`, `5.交易單位數量…及交易總金額:`, `6.交易相對人及其與公司之關係…:`. Labels can wrap across lines, as in `（交易相對人如屬自然人，且非公司之關\n係人者…）` | Parse by the template's number prefix, joining wrapped label lines. Map labels to reviewed English labels in a curated table, as `dart_field_table.FIELD_LABELS_EN` does |
| **Hard-wrapped text** | 主旨 contains `\r\n` mid-phrase (e.g. `受託人及代理還本付息機構\r\n異動`); 說明 wraps at a fixed width mid-sentence | Normalise whitespace before grounding checks, as for DART. Keep the raw text stored |
| **HTML entities and look-alike characters** | TPEx 主旨/說明 contain `&#20250;` (会, a Japanese form inside 株式会社) and `&#12175;`/`&#12198;`/`&#12070;` (Kangxi radicals ⾏ U+2F8F, ⾦ U+2FA6 and ⼦ U+2F26 standing in for 行, 金 and 子 in "公開發⾏公司資⾦貸與…⼦公司") | Unescape entities as EDINET/DART already do. Apply NFKC for *matching* only (the radicals fold to the ordinary characters); quote and store the original |
| **Units** | Revenue fields carry no unit. TSMC's "same month last year" 343,613,802 and "cumulative last year" 3,474,050,704 match TSMC's own NT$343.61 billion / NT$3,474.05 billion for November 2025, so the unit is **NT$ thousand**. 說明 amounts carry their unit in text (`新台幣1,523,602仟元`, `約新台幣11.53億元`) | Revenue unit pinned to thousand NT$, with a regression check against TSMC's published figure each month. 說明 amounts parsed with unit (仟元, 萬元, 億元) and the approximate flag (約), as `FiledFigure` does for DART |
| **Percentages** | YoY % is a 15-digit float (`63.52851303685409`) | The exchange's own computed field: round to 1 decimal place for headlines, show as filed in the field table. Not our calculation |
| **Field-name drift** | TWSE keys are Chinese and `主旨 ` has a trailing space; TPEx mixes English (`SecuritiesCompanyCode`, `CompanyName`, `Date`) with Chinese | One adapter per market, mapping to one internal shape, with a schema check that fails closed on a missing key |
| **Clause numbers differ by market** | TWSE's catch-all "other" is 第51款; TPEx's sample used 第53款 for name changes, par-value changes and "澄清媒體報導" (clarifying media reports). Numbers 2–40 matched TWSE's topics in the 75-item TPEx sample | Map 符合條款 **per market**. TPEx's map stays unverified until its rule text is read (section 10) |
| **Stock codes vs names** | The code is the stable key (no code appears on both markets' lists, 0 of 1,101 + 906). Chinese short names change: TPEx's sample has three 更名 (rename) notices. English short names are inconsistent (`tuc`, `king slide`, `WIN　　` with full-width padding, `N.P.C`). Foreign-incorporated issuers carry `-KY` and a 外國企業註冊地國 of `KY 開曼群島` (96 TWSE, 30 TPEx) | Key on (market, code). Display our reviewed English name from the registry, never the raw short name. Record renames as aliases |
| **Moves between markets** | A company can move from TPEx to TWSE and keep its code | Registry entry keyed on code with a market history, so filings before and after the move stay one company |
| **Supplements and corrections** | 3 of 75 TPEx items were supplements: `…公告簽訂建廠工程案(補充)`, `(補充9/23)代重要子公司…`, `公告補充本公司114年度股東會年報部分內容`. None said 更正 (correction). Template field 30 is "前已就同一件事件發布重大訊息日期" (date of the earlier filing on the same event) | Treat `(補充…)`/`更正` in 主旨, and field 30, as amendment markers. Link to the original by (code, 事實發生日, field 30). Tier like a DART 정정: Watchlist unless a material term changed (`filing_signal_tiers.tier_for_amendment`) |
| **Cumulative disclosures** | The 第20款 equipment item from Chipbond (頎邦, 6147) had 事實發生日 `115/6/2~115/12/31`: a **date range**. It is a running total of purchases from one supplier (NT$1,523,602 thousand), disclosed once it crossed the reporting line, not a single new order | Parse a range as a range. Never headline it as a new contract. Tier it as accumulated capex (section 6) |
| **Filing on behalf of a subsidiary** | `代子公司…公告` / `代重要子公司…公告` (filing for a subsidiary or major subsidiary). The rule says a listed parent files for subsidiaries that are *not* listed (Article 7) | Attribute to the named subsidiary only through a reviewed alias. Otherwise the card belongs to the filer, labelled "Subsidiary" (`SUBSIDIARY_CARD_LABEL`, Watchlist cap as for DART) |
| **Duplicates across TWSE and TPEx** | No code is on both markets. Group events can still be filed twice, by a TWSE parent and its separately listed subsidiary (either market), each under its own code | Same-event grouping across codes only through a reviewed parent–subsidiary pair. Never merge on text similarity alone |
| **Holidays** | TWSE's table on 2 January held four items filed on 1 January (a market holiday) | Don't assume "no trading day, no filings". TWSE publishes a holiday calendar (`/v1/holidaySchedule/holidaySchedule`) |

Sources: the endpoints in 2.1 and 2.2;
https://pr.tsmc.com/english/news/3275 (TSMC's November 2025 revenue report).

## 6. Event types and tiers

### 6.1 Clause map (TWSE Article 4 ¶1 numbering)

- **Categories** are our existing ones
  (`src/data_access/daily_news/filing_signal_tiers.py`).
- **Early** is our Watchlist tier.
- **"Headline"** says which kind of headline can be built:
  - **S** is a structured-field template from the 說明 template or the
    revenue table;
  - **D** is a deletion-only span of 主旨;
  - **—** means the fallback only.
- **Templates:** only the 第20款 template has been seen in full. The others
  are marked "template to confirm" until we have fixture items.

| 款 | Event (from the rule) | Our category | Tier proposal | Headline |
|---|---|---|---|---|
| 2 | Litigation, administrative disposition, injunction with material effect | `risk_disclosure` | Early; High only with a stated amount at or above a threshold to be set by backtest | D |
| 3 | Serious output cut, work stoppage, plant/equipment leased out, assets pledged | `risk_disclosure` | High (needs its excerpt) | D |
| 6 | Change of chairman, general manager, directors, independent directors | governance | High for 董事長 (chairman) or 總經理/執行長 (general manager/CEO) of the filer itself. Background for directors, representatives and subsidiaries (`代子公司`) | S (name, role, effective date: template to confirm) |
| 8 | Spokesperson, key officers, principal financial officer, accounting head, governance officer | governance | High for 財務主管 (principal financial officer) of the filer itself; Background otherwise | S (template to confirm) |
| 10 | Important MOU, strategic alliance, important contract, new product, mass production | `supply_or_sales_contract` with an amount; otherwise the new product/partnership rules | High when a contract states an amount at or above a floor set by backtest (like `SUPPLY_CONTRACT_HIGH_FLOOR_WON`); MOU/alliance Early; product milestones Early | D; S once the template is confirmed |
| 11 | Capital reduction, M&A, share exchange, new shares, bonds, ESOPs, restricted shares | `acquisition_or_disposition` / `financing` | High for M&A with a non-group counterparty; Early for bonds and cash raises; Background for ESOPs and restricted employee shares. The one restricted-share item in the sample, AMAX-KY's (6933), was filed under 第51款, not 第11款, so routing cannot rely on the 款 number alone | D |
| 12 | Investor conference (法說會) | `results_date_notice` | Background | D |
| 13 | Financial forecast published, corrected or withdrawn | `results_forecast` | Early | D |
| 14 | Dividend resolution or change | cash dividend | Early; High on a material change vs the previous rate (as `tier_for_structured_facts`) | S (template to confirm) |
| 15 | Investment plan ≥ 20% of paid-in capital or NT$1 billion | `capex_or_facility_investment` | High (the rule's own materiality line) | S (template to confirm) |
| 17 / 18 | Shareholder meeting called / its important resolutions | — | Background | D |
| 19 | Internal-control fraud, search by authorities, chairman/GM detained or wanted | `risk_disclosure` | High | D |
| 20 | Acquisition or disposal of assets above the reporting lines | split on template field 1 (標的物之名稱及性質): | | S (31-field template seen) |
| | · machinery and equipment | `capex_or_facility_investment` | Early. It is often cumulative (5, "Cumulative disclosures"); High only if a single purchase reaches the 第15款 line | S |
| | · land, buildings, plant | `capex_or_facility_investment` | High at or above NT$1 billion from a non-related party; Early below | S |
| | · right-of-use assets from a related party; funds; securities | — | Background | S |
| | · equity in another company | `equity_or_jv_investment` | as the DART equity rule: Early inside the group, else High | S |
| 21–23 | Non-compete waivers; endorsements and guarantees; loans to others | — | Background | D |
| 24 | Acquisition or disposal of privately placed securities | `financing` | Early | D |
| 25 | Business with a ≥10% customer or supplier suspended | `risk_disclosure` | High | D |
| 26 | Disaster, protest, strike, pollution, **cyber-security event** with material loss or orders | `risk_disclosure` | High (needs its excerpt) | D |
| 30 | Late filing, restatement, qualified audit opinion | `risk_disclosure` | High | D |
| 31 | Financial reports presented to or adopted by the board; annual self-assessed results | `earnings` | High (like DART provisional results) | S (template to confirm) |
| 35 | Share buyback events | `share_buyback_status` | New programme: Early; completion or progress: Background | S (template to confirm) |
| 40 | Trading halted or resumed pending material information | — | Early; the item that follows carries the event | D |
| 51 (TWSE) / 53 (TPEx, observed) | Any other material decision or circumstance | decided by subject | Background by default. Includes self-settled monthly revenue (自結營收, section 6.2), renames, par-value changes and "澄清媒體報導" (clarifying media reports). A clarification is the company's answer to a report and must never be headlined as the reported fact | D |

- **Source.** The clause numbers and texts come from Article 4 ¶1, at
  https://twse-regulation.twse.com.tw/TW/law/DAT0201.aspx?FLCODE=FL007111
  (Chinese, numbered) and its English page.
- **Thresholds.** Where a figure is needed (NT$1 billion, 20% of paid-in
  capital), we use the rule's own line, as the DART derivatives rule uses
  KRX's.
- **Paid-in capital** is a field of the company-basics table (實收資本額).

### 6.2 Monthly revenue: a Taiwan-specific event

- **The source.** `t187ap05_L` / `mopsfin_t187ap05_O` are fully
  structured. Every number in the headline is a field of that company's own
  row.
- **Headline template (structured, S):**
  > TSMC: November 2026 revenue NT$561.9bn, +63.5% year on year

  | Part of the headline | Comes from |
  |---|---|
  | Company name | Our reviewed registry English name, not `英文簡稱` |
  | Month | 資料年月 `11511`, converted from ROC |
  | NT$561.9bn | 營業收入-當月營收 `561906541` (NT$ thousand), shown in billions and rounded |
  | +63.5% | 營業收入-去年同月增減(%) `63.52851303685409`, rounded |

  Showing a thousand-NT$ field in billions is a unit change, not a new
  number. It is the same step the DART results field note takes for 억원
  amounts. **The structured-headline checker needs an explicit rule for
  it**: a whitelisted scale factor per unit, checked at return. The field
  note would show the filed row as filed, with "(NT$ thousand, as filed)"
  and "Eeva's calculation: NT$561.9bn". This is a decision for review, not
  assumed.
- **Excerpt.** The row's 備註 is the company's own explanation, e.g.
  TSMC's "因先進製程產品需求增加所致", and can be the card's verbatim
  excerpt, labelled as the company's note. When 備註 is `-` there is no
  excerpt, and the card shows the field table only (the checked
  field-table excerpt rule from PR 192).
- **Tier.** Monthly revenue is routine and arrives for about 2,000
  companies a month, so:
  - **Background** by default.
  - **Early (Watchlist)** when YoY is at or below −20% or at or above
    +50%, or when TPEx's official record-high list (`mopsfin_t187ap05_OB`)
    names the company.
  - **Never High** from revenue alone. High stays for events.

  The −20%/+50% lines are placeholders to be set by backtest once we have
  at least six months of accumulated rows (PR T4). In November 2026,
  Quanta (+91.9%) and TSMC (+63.5%) would be Early and Hon Hai (+49.3%)
  would not.
- **One card per company-month.** Merge into it:
  - the company's own self-settled revenue item, if any. The 第51款
    example is Ichia (毅嘉, 2402), "公告本公司自行結算115年12月合併營收約新台幣11.53億元。",
    filed 1 January, ahead of the monthly table;
  - TSMC's monthly-revenue 6-K (section 7);
  - a news story about the same month (the existing same-story dedup).
- **Corrections.** If a later day's table changes a company-month's figures,
  store a revision and show "Corrected", not a second card. We don't yet
  know whether the OpenAPI shows such corrections (section 10).

### 6.3 What needs reviewed English labels

- **The labels.** Structured headlines and field tables need a curated
  label table: the 說明 template labels, revenue field names and 款
  titles. This is like `dart_field_table.FIELD_LABELS_EN`: reviewed once,
  never generated.
- **The official English.** The rule's official English translation (2.6)
  is the source for 款 titles.
- **Counterparty names** (e.g. 迪思科高科技股份有限公司 in the Chipbond
  item) need a Taiwan counterparty glossary with official sources, like
  `korean_counterparty_glossary`. Until a name is in it, the headline
  shows the Chinese name, or the fallback.

## 7. TSMC and other dual-listed companies

- **What we already have.**
  - TSMC is tracked today through SEC EDGAR, as NYSE `TSM`, CIK
    0001046179 (`src/config/tracked_companies.py`).
  - Its monthly-revenue 6-K filename (`tsm-revenue…htm`) is on the 6-K
    allow-list (`src/data_access/edgar/edgar_rules.py`;
    `design/EDGAR_FOREIGN_PRIVATE_ISSUER_20F_6K_ADMISSION_DESIGN.md`).
  - Production holds **no** 6-K or 20-F filing stories yet (read-only
    query, 2027-01-02: 50 EDGAR, 91 DART and 20 EDINET filing stories,
    none from a 6-K or 20-F).
  - The only TSMC revenue item in production is a CNBC news story, "TSMC's
    November sales jump as AI chip demand stays strong" (2026-12-10,
    Watchlist).
- **The same event, twice.**
  - TSMC's November 2025 revenue is NT$343.61 billion in its press release
    and 343,614 (NT$ million) in its 6-K (search result, not fetched by
    us). The TWSE table holds the same figure as 343,613,802 (NT$
    thousand).
  - So the same event arrives three times: the TWSE table (first, in
    Chinese, in thousands), the 6-K (English, in millions) and news.
  - Sources: https://pr.tsmc.com/english/news/3275,
    https://www.sec.gov/Archives/edgar/data/1046179/000104617925000137/tsm-revenue20251210.htm.
- **Other dual-listed companies on the list.** UMC (2303, ADR `UMC`) and
  ASE Technology Holding (3711, ADR `ASX`) also have US ADRs. Their CIKs
  were **not** checked in this session: our EDGAR client needs a contact
  email in its user agent, and we did not make SEC calls for this
  research. Many others (Hon Hai, for example) have no SEC filings.
- **How to avoid double counting:**
  1. **One company, two identities.** The registry entry for TSMC gains a
     Taiwan identity (market TWSE, code 2330) next to its CIK. It stays
     one company, not a second one.
  2. **One event key.** The key is (company, event type, period or fact
     date): monthly revenue uses the company-month; a 6-K mirroring a
     material-information item uses 事實發生日 and the event type.
  3. **Primary source.** The Taiwan filing is primary: it is the
     original, and usually first. The 6-K attaches as a second official
     source on the same card, with its own link and its own English
     excerpt (the company's words, no translation label needed).
  4. **Matching figures across units.** Compare after converting both to
     the same unit, with a tolerance of one unit of the coarser figure
     (here NT$1 million). A mismatch beyond that keeps them as separate
     cards and flags the pair for review. Never silently pick one.
  5. **Phasing.** Until the Taiwan lane is live, the 6-K is TSMC's only
     filing source. When both are live, the merge runs before tiering, so
     one card gets one tier.

## 8. Proposed first company list (not added to the registry)

- **Identity.** Each code, market, Chinese legal name and English short
  name was checked on 2027-01-02 against the exchanges' own company-basics
  data:
  - TWSE `t187ap03_L` (https://openapi.twse.com.tw/v1/opendata/t187ap03_L);
  - TPEx `mopsfin_t187ap03_O` (https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O).
- **English names.** "English short name" is the official field, as filed,
  padding trimmed. **Full English legal names are not in either dataset**
  and were not verified: eMOPS is excluded, and we did not call MOPS's
  company-profile page.
- **"Why" column.** This is our own rationale, not checked against the
  companies' filings. Check it against each company's annual report
  before it becomes a registry note.

| # | Code | Market | Chinese name (official) | English short name (official) | Layer | Why (our rationale, unverified) |
|---|---|---|---|---|---|---|
| 1 | 2330 | TWSE | 台灣積體電路製造股份有限公司 | TSMC | Foundry | Leading-edge logic and advanced packaging for most AI accelerators; already tracked via EDGAR |
| 2 | 2303 | TWSE | 聯華電子股份有限公司 | UMC | Foundry | Mature-node and specialty foundry; US ADR |
| 3 | 5347 | TPEx | 世界先進積體電路股份有限公司 | VIS | Foundry | Specialty/mature-node foundry (power and driver ICs) |
| 4 | 3105 | TPEx | 穩懋半導體股份有限公司 | WIN | Foundry | Compound-semiconductor (GaAs) foundry; registry stub `3105.TW` has the **wrong market** |
| 5 | 6488 | TPEx | 環球晶圓股份有限公司 | GWC | Wafers | Silicon wafers |
| 6 | 6830 | TWSE | 汎銓科技股份有限公司 | MSS | Materials analysis | Failure and materials analysis lab; existing registry stub `6830.TW` (market correct) |
| 7 | 3711 | TWSE | 日月光投資控股股份有限公司 | ASEH | Packaging & test | Largest outsourced assembly and test group; US ADR |
| 8 | 2449 | TWSE | 京元電子股份有限公司 | KYEC | Packaging & test | Wafer and final test services |
| 9 | 6239 | TWSE | 力成科技股份有限公司 | PTI | Packaging & test | Memory and logic packaging and test |
| 10 | 6515 | TWSE | 穎崴科技股份有限公司 | WinWay | Test interface | Test sockets for high-performance chips |
| 11 | 6223 | TPEx | 旺矽科技股份有限公司 | MPI | Test interface | Probe cards and test equipment |
| 12 | 2317 | TWSE | 鴻海精密工業股份有限公司 | HON HAI | Servers / ODM | AI server racks and components |
| 13 | 2382 | TWSE | 廣達電腦股份有限公司 | QCI | Servers / ODM | AI and cloud servers |
| 14 | 3231 | TWSE | 緯創資通股份有限公司 | Wistron | Servers / ODM | AI server boards and systems |
| 15 | 6669 | TWSE | 緯穎科技服務股份有限公司 | Wiwynn | Servers / ODM | Hyperscale cloud servers and racks |
| 16 | 2356 | TWSE | 英業達股份有限公司 | INVENTEC | Servers / ODM | Servers and server boards |
| 17 | 2376 | TWSE | 技嘉科技股份有限公司 | GIGABYTE | Servers | AI server systems |
| 18 | 3706 | TWSE | 神達控股股份有限公司 | MHC | Servers | Server brand and ODM |
| 19 | 2308 | TWSE | 台達電子工業股份有限公司 | DELTA | Power & thermal | Data-centre power supplies and cooling |
| 20 | 2301 | TWSE | 光寶科技股份有限公司 | LTC | Power | Server power supplies |
| 21 | 3017 | TWSE | 奇鋐科技股份有限公司 | AVC | Thermal | Cold plates and liquid cooling |
| 22 | 3324 | TPEx | 雙鴻科技股份有限公司 | AURAS | Thermal | Thermal modules and liquid cooling |
| 23 | 3037 | TWSE | 欣興電子股份有限公司 | UNIMICRON | Substrates / PCB | ABF IC substrates and PCBs; existing registry stub `3037.TW` (market correct) |
| 24 | 8046 | TWSE | 南亞電路板股份有限公司 | N.P.C | Substrates | ABF substrates |
| 25 | 3189 | TWSE | 景碩科技股份有限公司 | KINSUS | Substrates | IC substrates |
| 26 | 2368 | TWSE | 金像電子(股)公司 | GCE | PCB | High-layer-count server PCBs |
| 27 | 2383 | TWSE | 台光電子材料股份有限公司 | EMC | Materials | Copper-clad laminate for high-speed boards |
| 28 | 6274 | TPEx | 台燿科技股份有限公司 | tuc | Materials | High-speed copper-clad laminate |
| 29 | 2345 | TWSE | 智邦科技股份有限公司 | ACCTON | Networking | Data-centre switches |
| 30 | 4979 | TPEx | 華星光通科技股份有限公司 | LuxNet | Optics | Optical transceiver components |
| 31 | 3081 | TPEx | 聯亞光電工業股份有限公司 | LandMark | Optics | InP epitaxial wafers for lasers |
| 32 | 3363 | TPEx | 上詮光纖通信股份有限公司 | FOCI | Optics | Fibre-optic components; registry stub `3363.TW` has the **wrong market** |
| 33 | 6451 | TWSE | 訊芯科技控股股份有限公司 | ShunSin | Optics / SiP | System-in-package and optical module assembly; existing registry stub `6451.TW` (market correct) |
| 34 | 2454 | TWSE | 聯發科技股份有限公司 | MediaTek | IC design | SoCs and custom ASIC work |
| 35 | 3661 | TWSE | 世芯電子股份有限公司 | Alchip | IC design | Custom AI ASIC design services (Cayman-incorporated, `-KY`) |
| 36 | 3443 | TWSE | 創意電子股份有限公司 | GUC | IC design | ASIC design services |
| 37 | 5274 | TPEx | 信驊科技股份有限公司 | ASPEED | IC design | Server baseboard management controllers |
| 38 | 3035 | TWSE | 智原科技股份有限公司 | Faraday | IC design | ASIC and IP services |
| 39 | 3533 | TWSE | 嘉澤端子工業股份有限公司 | LOTES | Connectors | CPU sockets and connectors |
| 40 | 2059 | TWSE | 川湖科技股份有限公司 | king slide | Mechanical | Server rail kits |

- **Split.** 30 TWSE and 10 TPEx. So TPEx is needed from day one, not
  later.
- **Registry corrections, when the registry work happens:**
  - The five existing Taiwan stubs in `src/config/issuer_registry.py` say
    "Taiwan Stock Exchange (inferred from ticker suffix — unverified)".
  - The official data now settles them: 3037, 6451 and 6830 are TWSE.
  - **3105 (WIN) and 3363 (FOCI) are TPEx**, so their Yahoo-style suffix
    would be `.TWO`, not `.TW`.
- **Considered and left out for now:** 6770 PSMC (TWSE), 6510 CHPT (TPEx),
  3529 eMemory (TPEx), 2379 Realtek (TWSE), 5483 SAS (TPEx), 2421 SUNON
  (TWSE), 4958 ZDT (TWSE), 3583 Scientech (TWSE). All were verified in the
  same datasets.

## 9. Build plan (small PRs, each dormant until reviewed)

- **Order.** T0 comes first and is not code. Each later PR ships off by
  default, behind a flag of the existing shape.
- **Verification.** Each PR is verified with fixtures first and one live
  observation second, as the EDINET gates were.

| PR | Delivers | Flag | Verify |
|---|---|---|---|
| **T0** (no code) | Written questions to TWSE (opendata@twse.com.tw) and TPEx (3.4). Record the answers in `design/DECISIONS.md` | — | Written replies received. If TWSE says the OpenAPI is not an agreed method, stop |
| **T1** | Read-only OpenAPI client for the six endpoints (TWSE and TPEx: material info, revenue, company basics). Fixture-complete, zero live calls in tests. A schema check per market that fails closed on a missing or renamed key. A dry-run script printing counts and timings | `EDGE_TWSE_TPEX_OPENAPI_ENABLED` (off) | Fixtures from the 2027-01-02 payloads. One live run per endpoint; record `Last-Modified` daily for two weeks to pin the batch times |
| **T2** | Pure parsers: ROC and Gregorian dates, HHMMSS padding, units (仟元/萬元/億元/約), NFKC-for-matching, the 說明 numbered-template parser, amendment markers (`補充`/`更正`, field 30). No persistence | — (pure code) | Unit tests on the real sample texts (Chipbond 6147, Ichia 2402, AMAX-KY 6933, the TPEx Kangxi-radical item) |
| **T3** | Taiwan identities in the registry: (market, code) with market history; our reviewed English names; the 40 companies of section 8 after their "why" lines are checked; the two stub corrections | — (data) | Each entry checked against that day's company-basics rows by a test that reads a stored fixture, not the network |
| **T4** | Shadow ingestion: store every tracked company's items and revenue rows, with revisions, and publish nothing. Accumulate history from day one | `EDGE_TWSE_FILING_CANDIDATE_SHADOW_ENABLED` (off), like the DART and EDINET shadow flags | Admin-only counts: items per day per 款; revenue rows per month; revisions seen. Confirms whether the OpenAPI shows revenue corrections |
| **T5** | Classification and tiers (section 6.1) per market, with the TPEx clause map confirmed from TPEx's rule. Backtest script over the shadow store | — | Backtest table per 款 and tier, reviewed before T6. Six months of revenue rows before the 6.2 thresholds are fixed |
| **T6** | Headlines and field tables: the revenue template and the 第20款 template, with reviewed English labels and a Taiwan counterparty glossary; the structured-headline checker's unit-scale rule (6.2); deletion-only 主旨 spans; the fallback | — | `is_structured_headline_filed()`/`is_grounded_in()` tests on real rows; a tampered value and another company's row give the fallback |
| **T7** | Dedup and merges: revenue company-month cards; self-settled revenue items; TSMC's 6-K (section 7); parent and listed subsidiary pairs | — | Fixture: TSMC November 2025 from the TWSE row + 6-K gives one card with two sources; a mismatched figure gives two cards and a review flag |
| **T8** | Publish behind the flag: filing stories on Feed, Company and Coverage, with OGDL attribution on every Taiwan card and page; links to the agreed MOPS URL (T0); a labelled machine translation where shown; health-check ping | `EDGE_TWSE_PUBLISH_ENABLED` (off), `EDGE_HEALTHCHECK_URL_TWSE` | Browser smoke test; the attribution text present; a failed read shows "unavailable", never an empty success |
| **T9** (only if TWSE agrees) | English originals from eMOPS, or from whatever official English route TWSE names; link each English item to its Chinese original | separate flag | The linking key checked on fixtures; English shown as the company's words, not a translation |

## 10. Still unknown

- **eMOPS.** Its content, format, speed, history and how English items link
  to Chinese: we stopped at robots.txt.
- **TPEx rules.**
  - We have not located the text of TPEx's material-information rule.
  - Its clause map (whether 53 is always the catch-all, and whether 2–40
    always match TWSE) rests on one day's 75 items.
  - Whether TPEx companies must file English is also open.
- **The English phase-in.**
  - TWSE's English material-information phase-in dates (the 2020
    announcement): cgc.twse.com.tw blocked us. We rely only on Article 6's
    current text.
  - TWSE's material-information Q&A (January 2026): dsp.twse.com.tw
    refused.
- **OpenAPI speed and corrections.**
  - Whether the revenue table is rebuilt daily as late filers arrive.
  - Why November's table carries a 17 December date.
  - Whether corrected revenue replaces the old row.
- **Rate limits.** None published; not probed.
- **History.** Whether an official back file exists under OGDL.
  data.gov.tw has a "歷史資料專區" (historical data section) that we did
  not explore.
- **Whether revenue is consolidated.** For TSMC the figure matches its
  consolidated revenue. For other companies the table doesn't say.
- **Templates for other 款.** The 說明 templates for 第6, 8, 10, 14, 15,
  31 and 35款 were not in this sample.
- **UMC's and ASE's SEC CIKs**, and whether their 6-K filenames would pass
  our allow-list.
- **The four questions in 3.4:** whether automated OpenAPI access is an
  agreed method, whether the OGDL grant covers company-written text,
  whether spans with words removed are acceptable, and the right MOPS link
  form.

## 11. Sources

Read directly in this session (2027-01-02):
- https://openapi.twse.com.tw/ · https://openapi.twse.com.tw/v1/swagger.json ·
  https://openapi.twse.com.tw/v1/opendata/t187ap04_L · https://openapi.twse.com.tw/v1/opendata/t187ap05_L ·
  https://openapi.twse.com.tw/v1/opendata/t187ap03_L
- https://www.tpex.org.tw/openapi/ · https://www.tpex.org.tw/openapi/swagger.json ·
  https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap04_O · https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O ·
  https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O
- https://www.twse.com.tw/zh/terms/use.html · https://www.tpex.org.tw/zh-tw/gtsm_disclaimer.html?l=zh-tw
- https://data.gov.tw/license · https://data.gov.tw/api/v2/rest/dataset/18415 · …/18418 · …/18419 · …/18420 · …/56510
- https://mops.twse.com.tw/ · https://mops.twse.com.tw/mops/ · https://mops.twse.com.tw/mops/assets/index.js
- https://twse-regulation.twse.com.tw/EN/LawLst.aspx ·
  https://twse-regulation.twse.com.tw/EN/law/DAT0201.aspx?FLCODE=FL007111 ·
  https://twse-regulation.twse.com.tw/TW/law/DAT0201.aspx?FLCODE=FL007111
- https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode=G0400001&flno=36
- robots.txt files listed in section 1
- Production Postgres, read-only: `editorial_stories` counts and the TSMC
  stories cited in section 7

Through web search only (not fetched by us; used for pointers and one
cross-check):
- https://data.gov.tw/en/datasets/18415 (licence name on the English record)
- https://pr.tsmc.com/english/news/3275 and
  https://www.sec.gov/Archives/edgar/data/1046179/000104617925000137/tsm-revenue20251210.htm
  (TSMC's November 2025 revenue, used to pin the revenue unit)
- https://cgc.twse.com.tw/pressReleases/promoteNewsArticleEn/3908 (English
  phase-in; the host blocked us, so it is unverified)
- https://www.tpex.org.tw/storage/eb_data/11004/11000570441.html (a TPEx
  amendment notice naming 第4條第1項第26款)

Refused, stopped:
- https://emops.twse.com.tw/robots.txt (Disallow all)
- https://dsp.twse.com.tw/… (firewall error page)
- https://cgc.twse.com.tw/… (security block page)

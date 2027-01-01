# Evidence rules: how Eeva keeps text and numbers true to their sources

Status: standard, plus an audit of the code against it (2026-12-16, main at
44adcb4). Read-only audit; no code was changed. Gaps are listed for review,
not fixed.

Update, 2026-12-16 (branch `fix/evidence-labels`): G-C1, G-C2, G-H9 (feed
rows) and G-H10 are fixed, and R2 now names the two kinds of headline, with a
checker for each (G-M2, third bullet). Each fixed gap in §3 carries a
**Status** line saying what changed and what is left. The inventory in §2
still describes main at 44adcb4.

Update, 2026-12-16 (branch `fix/issuer-high-from-headline`): G-H4 is fixed for
the issuer lane. The editorial lane part is still open (see its Status line).

This document has three parts:

1. **The standard.** Every piece of text or number a reader sees has one
   origin. Each origin has one rule and one label.
2. **The inventory.** Every surface that reaches the UI today, with its
   origin, the rule that governs it, where the code enforces it and which
   test proves it.
3. **The gaps.** Every place the code does not meet the standard, ranked by
   severity, with file:line evidence and, where a read-only query could
   measure it, the production count.

Production counts are from read-only queries on the production database on
2026-12-16. Line numbers refer to main at 44adcb4.

---

## 1. The standard

### 1.1 Origins

Every string or number shown to a reader has exactly one of these origins.
A surface that mixes origins must label each part separately.

| Origin | What it is | Example today |
|---|---|---|
| **V. Verbatim** | The source's own words, unchanged except for whitespace and markup removal. | EDGAR card quote; issuer feed title; editorial excerpt |
| **D. Deletion-only** | A contiguous span of the source's own words with some words removed. Nothing added, nothing reordered. | EDGAR event headline |
| **S. Structured-field template** | Fixed wording written by us, filled with values copied from named fields of the source document. | DART field-table headline ("₩1.2tn supply contract with …"); "Revenue as filed: ₩…" |
| **C. Curated fixed label** | A word or phrase we wrote once, chosen by a rule, not about any one event. | Tier names, form names ("Quarterly Report — Form 10-Q"), "Market news" badge |
| **K. Computed value** | A count, date, time or status computed from stored rows. | "12 shown · past 7 days"; "Filings refreshed 14:02 EST" |
| **A. Analyst-written** | Prose a human operator wrote. | Research thesis text, evidence "Observed:" facts |
| **T. Translation** | Vendor machine translation (DeepL is the only provider in the code). | DART/EDINET excerpt and title translations |
| **M. Model-generated** | Text a language model wrote (Claude via the research agent is the only call site). | Research-agent claim headlines and statements |

### 1.2 Rules

**R1. Verbatim means verbatim.** Text labelled as the source's words (a
blockquote, "Fact · verbatim from … filing", "Excerpt · provided by …")
contains only origin V or D text from that source. No text of ours goes
inside it: no translation, no template sentence, no converted number. If the
span was cut, the cut is marked with "…".

**R2. A headline is one of two things, each with its checker.**
(a) **Deletion-only:** a contiguous span of the source's own text with parts
deleted, which passes `is_grounded_in()`. A deletion may not remove a
negation, a condition or a qualifier ("not", "subject to", "about").
(b) **Structured-field template:** fixed, reviewed English labels plus
numbers copied from the filing's own field table, which passes
`is_structured_headline_filed()` (`filing_event_headline.py`): every number
left once the names it carries are set aside (company, counterparty,
acquirer, the filing's Latin segment codes) is a rendering of a value parsed
from THAT filing. A number from any other filing, or computed, fails it.
Both checks run at the point of return. A headline that fails its check is
not shown; the fallback (the curated document-type headline) is. Held to R3
as well.

**R3. Every number traces to a source field.** A figure built from structured
fields shows the exact filed value somewhere on the same card. Any unit
conversion or rounding is visible ("₩6,367,124 million" or "₩6.37tn
(rounded)"). A qualifier in the source ("about", "up to") stays with the
number. A comparison with another filing links that filing.

**R4. Translations are always labelled, next to the text.** Origin T text
carries "Machine translation (DeepL)" or an equivalent label next to it, on
every surface: not only inside an expander, and not only for the title. The
original stays reachable from the same card. A translation never sits under a
verbatim label. If translation fails, show "Translation unavailable" and the
original.

**R5. Summaries are labelled as what they are.** "Summary" is reserved for
text that condenses the source. A verbatim span is an excerpt and is labelled
as one. Text we wrote (a fallback sentence, a template) is never attributed
to the publisher.

**R6. Model output does not reach readers unverified.** In this release,
origin M text is visible only to admins. Before any model text is published,
every displayed field (headline included) passes a verification step that
catches a deleted negation, an inverted role and an added figure. It is then
labelled as written by Eeva, never as a verified filing fact.

**R7. Analyst-written text is labelled and its quotations are checked.**
Origin A prose is labelled as Eeva analysis. Inside it, anything in quotation
marks or after "Observed:" is either a verbatim span of a cited document
(checked against that document's stored text) or labelled as a translation.
An English rendering of a non-English filing is never in quotation marks.
A derived figure (a ratio or growth rate) shows its inputs, and is either
verified against its filing in a test or marked "unverified".

**R8. A tier can only be raised by what the reader can see.** The text or
fields that raise an item's tier are shown on that item's card. Text the
reader cannot see may lower a tier, never raise it.

**R9. Fail closed.** If a read fails or a value can't be measured, the
surface says "unavailable". Never show 0, "none", an empty list, a default
value or a stale value in its place. Keep "we looked and found nothing"
separate from "the read failed". A missing timestamp is unavailable; it is
never replaced by the retrieval time.

**R10. Computed values say what they measure.** A count, window or freshness
stamp states its real window, its caps and its date. A count that is capped
says so. A clock time older than today carries its date.

**R11. Every claim links to its source.** The link opens the cited document,
or the nearest public page for it. It never points at an API host that refuses
browsers.

---

## 2. Inventory

Columns: **Origin** uses the letters from §1.1. **Status** is OK or the gap
ids from §3. "none" in the Test column means the audit found no test that
asserts the behaviour. File paths are under `src/` unless they start with
`tests/` or `scripts/`.

### 2.1 Filings: Signals feed rows (Feed, Today, Company timeline, Theme page, Cards view)

Filing rows are stored as `EditorialStory` records
(`data_access/daily_news/filing_signal_bridge.py:build_filing_signal_story:556`)
and rendered by `ui/components/feed_rows.py` and
`ui/components/editorial_coverage.py`.

| Surface | Origin | Rule | Enforced in | Test | Status |
|---|---|---|---|---|---|
| EDGAR event headline (extracted) | D (plus a registry company-name prefix and "…") | R2 | `data_access/daily_news/filing_event_headline.py:edgar_event_headline:358`, grounding check at :414 (`is_grounded_in:175`), name-loss guard `_introduces_a_name:241` | `tests/test_filing_event_headline.py::test_every_extracted_headline_is_a_subsequence_of_its_excerpt`, `::test_a_paraphrase_is_not_grounded_even_though_every_name_appears`, `::test_reordering_the_words_breaks_grounding`, `::test_trimming_that_would_drop_a_named_officer_falls_back_instead` | OK for paraphrase and reordering; G-M2 for negations and qualifiers |
| EDGAR fallback headline | S ("Company — fixed event label (Form 8-K Item 5.02)") | R3 | `filing_event_headline.py:fallback_headline:304` | `tests/test_filing_event_headline.py::test_a_missing_excerpt_still_produces_a_usable_card` | OK (template of established facts); not marked as a fallback (G-L) |
| DART field-table headline | S (fixed English + rounded ₩ figures + counterparty) | R2/R3 | `filing_signal_bridge.py:_structured_dart_headline:373`; `data_access/daily_news/dart_structured_fields.py:structured_headline:734`; figures invariant `filing_signal_tiers.py:tier_with_figures_invariant:162` | `tests/test_dart_structured_fields.py::test_the_headline_rounds_and_the_card_keeps_the_filed_figure`, `::test_a_korean_counterparty_is_shown_as_filed_and_never_romanised`; `tests/test_dart_figures_invariant.py::test_no_dart_card_without_figures_is_ever_high` | G-M2 (not deletion-only, no grounding check after parsing) |
| DART document-type headline (fallback) | registry company + C (+ "(correction)" for [기재정정], + the period digits of a periodic report) | R2 | `filing_event_headline.py:dart_fallback_headline`; never the raw Korean report title, checked on every DART headline by `headline_repeats_report_title` (`filing_signal_bridge.py:_dart_event_headline`); no label or no company: not published | `tests/test_dart_figures_invariant.py::test_every_category_that_reaches_the_feed_has_an_english_label`, `::test_the_stored_hanwha_amendment_now_names_the_company_and_the_change`, `::test_an_unlabelled_dart_category_is_not_published` | OK (2026-12-18) |
| EDINET event headline | S (registry English company + ordinance-clause label from 企業内容等の開示に関する内閣府令 Art. 19(2) + parsed fields; period or "as of" date) | R2/R3 | `filing_event_headline.py:edinet_event_headline`, filed-figure check `_is_edinet_headline_filed`; `data_access/daily_news/edinet_event_fields.py:parse_edinet_facts`; never Japanese text, no English company name: not published | `tests/test_edinet_event_fields.py::test_every_production_headline_starts_with_the_company_and_has_no_japanese`, `::test_a_figure_the_filing_does_not_hold_fails_the_check`, `::test_each_label_is_anchored_in_its_items_own_text` | OK (2026-12-18) |
| Headline rendering | as stored | Headlines rendered exactly | `feed_rows.py:245,409` | `tests/test_feed_compact_view.py::test_the_headline_is_rendered_exactly_as_stored` | OK |
| EDGAR quote | V (the excerpt after the headline sentence, cut at a sentence end) | R1 | `filing_signal_bridge.py:_card_excerpt:488`, `_remaining_after:433` | `tests/test_filing_signal_bridge.py::test_the_summary_does_not_repeat_the_sentence_used_as_the_headline`; `tests/test_feed_compact_view.py::test_a_filing_row_is_labelled_a_filing_and_quotes_the_filing_verbatim` | OK |
| DART/EDINET quote | **T + S**: DeepL excerpt (`filing_signal_bridge.py:531`) with "{label} as filed: ₩…" put in front (`:553`, `dart_structured_fields.py:exact_figure_note:832`) | R1, R3, R4 | none | `tests/test_filing_signal_bridge.py::test_an_untranslated_korean_excerpt_is_never_shown_to_an_english_reader` (asserts the DeepL text is shown) | **G-C1**, G-H2 |
| Quote label | C: "Fact · verbatim from {publisher} filing" (Compact), "Verbatim from the filing · {publisher}" (Cards), unlabelled `<blockquote>` (Company timeline) | R1, R4 | `feed_rows.py:build_entry:237`, `timeline_html:443`; `editorial_coverage.py:_excerpt_label:100` | EDGAR only: `tests/test_feed_compact_view.py::test_a_filing_row_is_labelled_a_filing_and_quotes_the_filing_verbatim` | **G-C1** |
| Tier chip | Rule table by document type; DART figures can raise or lower it | R8 | `filing_signal_tiers.py:tier_for_filing_category:258`, `tier_for_structured_facts:375`; `filing_signal_bridge.py:599-636` | `tests/test_filing_signal_bridge.py::test_an_unmapped_category_is_never_given_a_default_tier`; `tests/test_dart_headline_gaps.py::test_the_figures_invariant_only_ever_lowers` | OK, except G-M13 (dividend comparison) and G-L (EDGAR item numbers not shown) |
| Source column label ("Amendment", "Financing") | C | — | `filing_signal_bridge.py:card_label_for:302`; `feed_rows.py:_filing_label:185` | `tests/test_feed_compact_view.py::test_a_filing_label_from_the_bridge_reasons_joins_the_source_column` | OK |
| "Open original filing" link | Stored URL | R11 | `filing_signal_bridge.py:652` (`official_document_url or filing.source_url`); no `public_source_url` in `feed_rows.py` or `editorial_coverage.py` | none | **G-H9** for EDINET |
| Published date | Filing date | R9 | `filing_signal_bridge.py:653`; `feed_rows.py:382-391` | `tests/test_japan_news_pages_followup.py::test_pipeline_stores_the_bare_date_and_the_feed_row_shows_it` | OK; G-L for a missing day |

### 2.2 Filings: Radar Inbox card and Radar Signals page

| Surface | Origin | Rule | Enforced in | Test | Status |
|---|---|---|---|---|---|
| Issuer name, ticker, "Filed" date | V (source metadata) | R9 | `ui/components/radar_card.py:_identity_line:176`, `_parse_source_filed_date:153` | `tests/test_radar_card_public_contract.py::test_filed_date_uses_source_filed_date_not_capture_timestamp`, `::test_filed_date_renders_nothing_when_genuinely_absent` | OK |
| EDGAR title | C (form-type label) + form code | — | `logic/filing_display.py:_edgar_display_title:168` | `tests/test_filing_display.py::test_edgar_form_types_map_to_the_documented_readable_titles` | OK |
| DART/EDINET title | C phrase + native title or **T** title | R4 | `filing_display.py:display_title:194`; note "Title translation is machine-generated" `radar_card.py:150,416-423` | `tests/test_original_language_availability.py::test_a_translated_title_above_an_original_language_summary_scopes_its_caveat` | OK |
| EDGAR "Filing summary" | V (opening span) or "Summary unavailable." | R1, R9 | `filing_display.py:extractive_summary:587`, `is_readable_extracted_text:340`, `summary_is_substantive:1165`; `radar_card.py:449-461` | `tests/test_filing_display.py::test_extractive_summary_is_grounded_only_in_the_given_text`; `tests/test_filing_summary_quality.py::test_card_falls_back_honestly_when_extraction_failed` | OK |
| DART/EDINET English "Filing summary" | **T** (then field selection, `dart_summary.py:select_summary:383`) | R4 | `radar_card.py:553-589`; MT note only inside the expander (`:355-356`) | `tests/test_filing_summary_quality.py::test_acceptance_samsung_never_shows_the_allegation_as_a_company_statement` | **G-H10** |
| "View translated/original filing excerpt" | V or T, with MT note | R4 | `radar_card.py:_render_expandable_text:306` | `tests/test_radar_card_public_contract.py::test_dart_translated_excerpt_trims_when_capped_and_stays_verbatim_when_short` | OK |
| EDINET locator sentence "(Title translation: …)" | S + T | R4 | `filing_display.py:edinet_source_instruction:1394`, `edinet_translated_type_label:1356` | `tests/test_radar_card_public_contract.py::test_edinet_locator_line_is_filing_specific_and_degrades_gracefully_when_fields_are_absent` | G-L (label does not say "machine") |
| Radar card source link | Stored URL, EDINET rewritten to the public portal | R11 | `logic/source_link.py:public_source_url:30`; `radar_card.py:_public_source_url:191` | `tests/test_radar_card_public_contract.py::test_public_source_url_leaves_dart_unchanged_and_rewrites_edinet` | OK |
| Radar Signals title | **T** if present, else native (`logic/signal_promotion.py:_title:76`) | R4 | Full card labels it (`ui/components/cards.py:204-217`); priority row labels EDINET only (`cards.py:421`) | `tests/test_signals_page.py::test_signals_page_dart_bilingual_shows_english_first_korean_retained` | **G-H10** (priority row for DART, drawer title, compact row) |
| Radar Signals excerpt | V, or T with MT caption | R4 | `cards.py:241-274`; `ui/components/signal_drawer.py:68-96` | `tests/test_signal_promotion.py::test_candidate_to_signal_maps_issuer_source_url_and_excerpt_verbatim` | G-M10 (DeepL text not HTML-escaped); G-L (FACT chip above MT text) |
| Direction / Strength / Horizon / evidence count / "Contrary evidence" | **Fixed defaults** (`signal_promotion.py:173-178`) | R9 | none | `tests/test_signal_promotion.py::test_candidate_to_signal_uses_fixed_deterministic_defaults` (pins the defaults) | **G-M4** |
| Translation status line ("Translation pending.") | K (stored state) | R9 | `cards.py:275-283`; `signal_drawer.py:92-96` | `tests/test_signals_page.py::test_signals_page_edinet_pending_shows_native_only_honest_status` | G-M4 (pending means no provider is configured) |
| Analyst "Filing overview" | S + C, chipped Fact/Interpretation/Uncertainty | — | `ui/components/analyst_view.py:_source_facts_html:165` | `tests/test_analyst_view.py::test_source_facts_text_is_deterministic_and_grounded_only_in_structured_fields` | OK |
| Fact chip | C | Fact requires a source | `ui/components/evidence_chips.py:evidence_chip_html:33` | `tests/test_evidence_chips.py::test_fact_chip_without_source_fails_loudly` | OK (checks attribution only) |

### 2.3 Company releases and news (Daily News issuer lane, editorial lane)

| Surface | Origin | Rule | Enforced in | Test | Status |
|---|---|---|---|---|---|
| Issuer headline (RSS) | V; a trailing "(PDF: 66.5KB)" is deleted | R1 | `data_access/daily_news/rss_atom_client.py:_to_raw_entry:187`; `daily_news_pipeline.py:strip_attachment_size_suffix:184` | `tests/test_daily_news_japan_ir_sources.py::test_attachment_size_suffix_is_deleted_and_nothing_else` | OK (no `is_grounded_in` check; none needed for an unchanged title) |
| Issuer headline (Japanese IR list pages) | V; zero-width characters and size labels deleted | R1, R4 | `data_access/daily_news/issuer_news_page.py:_clean_title:234`; machine-translated page refused `:324`; Japanese-only items skipped `:373` | `tests/test_japan_news_pages.py::test_japanese_title_is_skipped_never_translated`, `::test_a_machine_translated_page_is_refused_whole`, `::test_one_bad_item_publishes_nothing_from_the_page` | OK |
| `original_title` (shown when `translation_unavailable`) | V | R4 | `summary_grounding.py:generate_summary:117`; `feed_rows.py:build_entry:215` | `tests/test_daily_news_pipeline.py::test_korean_entry_is_preserved_not_translated`; `tests/test_daily_news_page.py::test_translation_unavailable_story_shows_original_title_and_label` | OK; G-M8 (fires on one CJK character in the description) |
| "Translation unavailable — original text shown above." | C | R4 | `ui/pages/daily_news.py:_render_card:583` | as above | G-L (Cards view only) |
| `eeva_summary` "Summary · {publisher}" | V (cleaned span of the feed description, ≤400 characters) | R1, R5 | `summary_grounding.py:_strip_html:72`, `_extractive_excerpt:89`; labels `feed_rows.py:226`, `daily_news.py:587` | `tests/test_daily_news_summary_grounding.py::test_html_is_stripped_from_the_excerpt`, `::test_long_description_is_trimmed_to_a_sentence_boundary_within_bound`; `tests/test_feed_compact_view.py::test_an_issuer_summary_is_labelled_a_summary_never_a_quotation` | **G-H3** (entity bug), G-M5 (label, unmarked cut) |
| Fallback `eeva_summary` | **Ours**: fixed sentence (`summary_grounding.py:25`) | R5 | Suppressed for headline-only sources (`daily_news_pipeline.py:788`); `is_fallback_summary` never read by `src/ui` | `tests/test_daily_news_summary_grounding.py::test_missing_description_gives_no_summary_not_a_sentence_of_ours`; `tests/test_no_fallback_summary.py` | Fixed 2026-12-18 (G-H1): no summary, never shown |
| Issuer tier | Rules over headline + **full** description (`daily_news_pipeline.py:_classification_text:217`, call `:836`) | R8 | `headline_must_justify` cap, headline-only sources and ispace only; `materiality_classification.py:classify_issuer_story` | `tests/test_japan_news_pages_followup.py::test_excerpt_only_high_is_capped_at_early`; `tests/test_daily_news_pipeline.py::test_related_content_boilerplate_never_inflates_materiality_tier` | **G-H4** |
| Legacy tier computed at read time | Rules, current version | R8 | `daily_news_pipeline.py:effective_issuer_tier:234`; `daily_news.py:_effective_tier:401` | none | G-L |
| Tier label | C ("High Signal / Early / Background") | — | `ui/components/tier_labels.py:TIER_DISPLAY_LABELS`; `feed_rows.py:78-82` | `tests/test_tier_display_label.py::test_the_watchlist_tier_reads_as_early`, `::test_no_tier_badge_renders_the_stored_value_directly` | OK |
| Tier reasons | Internal codes, never shown (except the filing form label) | — | `feed_rows.py:_filing_label:185` | `tests/test_feed_compact_view.py::test_a_filing_label_from_the_bridge_reasons_joins_the_source_column` | OK (no reason text reaches readers) |
| Issuer date | K (feed date, JST/KST fixed, calendar dates kept as dates) | R9 | `rss_atom_client.py:_parse_published_at:83`; future clamp `:117-119`; `models/published_date.py` | `tests/test_japan_news_pages_followup.py::test_dec_16_shows_dec_16_on_the_card_and_never_moves`, `::test_ibiden_jst_pubdate_is_read_as_utc_plus_nine`; `tests/test_daily_news_pipeline.py::test_missing_timestamp_suppressed_and_counted_separately_from_invalid` | **G-H5** (future becomes "now") |
| Publisher label | C (registry `company_name`) | — | `daily_news_pipeline.py:799` | none | OK |
| Title translation on click ("Title translation: …") | **T** | R4 | `daily_news.py:_do_translate_headline:524`, render `:596-602` | `tests/test_daily_news_page.py::test_french_item_translate_click_shows_clearly_labeled_title_translation` | G-L (no "machine"); dormant: all issuer sources are English |
| Localized-duplicate translation | T, never shown (hides a duplicate) | R4 | `daily_news_pipeline.py:_translate_and_compare:340`; read path cache-only | `tests/test_daily_news_pipeline.py::test_select_canonical_stories_never_calls_the_translation_provider`, `::test_translation_failure_keeps_both_items_never_compares_raw_untranslated_text` | OK |
| Image / alt | Stored, never rendered | — | — | — | OK (not shown) |
| Editorial headline | V | R1 | `data_access/daily_news/editorial_pipeline.py:663`; `editorial_coverage.py:174` | none for news (the as-stored test uses a filing) | OK |
| Editorial excerpt "Excerpt · provided by {publisher}" | V (same algorithm as issuer summaries; no fallback) | R1 | `editorial_pipeline.py:_strip_html:210`, `_extractive_excerpt:263`; labels `editorial_coverage.py:_excerpt_label:100`, `feed_rows.py:241` | `tests/test_editorial_pipeline.py::test_missing_description_omits_excerpt_entirely_no_fallback`; `tests/test_editorial_coverage_component.py::test_excerpt_attribution_label_appears_immediately_above_the_excerpt` | G-H3, G-M5 |
| Editorial badge / attribution | C | — | `editorial_coverage.py:_badge_label:90`, `_attribution_label:96` | `tests/test_editorial_coverage_component.py::test_all_three_badges_render_distinctly_in_one_mixed_feed` | G-M9 (PR Newswire shown as "Editorial") |
| Editorial tier | Rules over headline + full description, headline ceiling, tracked-company cap | R8 | `editorial_pipeline.py:490,498`; `materiality_classification.py:_apply_headline_ceiling:1862`, `cap_without_tracked_company:1945` | `tests/test_signals_headline_ceiling.py::test_an_excerpt_cannot_carry_a_contentless_headline_to_high_signal` | G-H4, G-M9 |

### 2.4 Research theses, research cases, agent output

| Surface | Origin | Rule | Enforced in | Test | Status |
|---|---|---|---|---|---|
| Thesis title, working thesis, key question, "Why it may matter", "What to watch next" | **A** (`scripts/create_theme.py:111-154`, workspace form) or template for worker-created themes (`logic/theme_candidate_detection.py:297-315`) | R7 | Published-only reads; non-blank check `create_theme.validate_theme_content:502` | `tests/test_themes_research_page.py::test_non_published_themes_never_render_in_index`, `::test_what_eeva_tested_renders_when_present` | **G-C2** (unlabelled; derived figures) |
| Evidence ledger "Observed: {fact}" / "Relevance:" | **A**: hand-written paraphrase or translation, quoted passages, computed ratios (`scripts/create_theme.py:177,208,220,282,304,338`); workspace free text (`ui/pages/theme_workspace.py:641`) | R1, R4, R7 | Non-blank only (`logic/theme_evidence_promotion.py:74`) | `tests/test_themes_research_page.py::test_evidence_ledger_shows_all_required_fields` (render only) | **G-C2** |
| Evidence source link | Portal root + fragment | R11 | `source_link.public_source_url:46` | `tests/test_themes_research_page.py::test_edinet_api_source_url_renders_the_public_portal_root_not_the_raw_api` | G-M15 (link never reaches the page cited) |
| Thesis card counts, direction bar | K | R9 | `themes_research.py:236-242` | `tests/test_redesign_v2_pages.py::test_theses_card_renders_all_four_directions_from_real_counts_including_contradicts` | Fixed 2026-12-18 (G-H6): read failure says unavailable |
| Live evidence links | V (`report_nm`, publisher headlines) | R1 | `logic/theme_evidence.py:recent_filing_evidence:74`, `recent_daily_news_evidence:99` | `tests/test_theme_evidence.py::test_recent_daily_news_evidence_excludes_a_non_published_news_story` | G-M6 (read failure looks empty) |
| Research Cases title / "Summary" (radar leads) | S (`"{corp_name} — {report_nm}"`) | — | `logic/research_lead_factory.py:160-165` | `tests/test_research_lead_factory.py::test_proof3_case_fields_match_exact_specified_mapping` | OK (G-L: "Summary" is a form title) |
| Research Cases title / "Summary" (agent cases) | **M** (`claim.headline`) | R6 | `mcp_agent/tools/save_private_research_packet.py:57`, written at `:76` | none | **G-H11** |
| Research Cases "Translated excerpt (machine translation)" | T, labelled | R4 | `ui/pages/research_cases.py:265-270` | none asserts the label | OK |
| Research Cases "Directly supported" | Link structure only | R7 | `logic/research_case_validation.py:13-16` | `tests/test_research_case_validation.py::test_empty_evidence_ids_fails` | G-M15 (heading overstates) |
| Agent claim verification (row 11) | Check over M | R6 | `logic/quote_verification.py:verify_proposal:166` (statement only), `verify_claim:135` | `tests/test_quote_verification.py::test_a_figure_the_document_never_states_is_fatal`, `::test_row11_refuses_an_unverified_claim_and_says_why`, `::test_an_invented_counterparty_is_refused` | **G-M1** |
| Agent mode / write guard | — | R6 | `logic/agent_mode.py:resolve_mode` (`RELEASE_MAX_MODE = "shadow"`, :45); `assert_write_allowed` | `tests/test_agent_modes.py::test_publish_is_unreachable_in_this_release_however_it_is_configured`, `::test_a_shadow_evaluation_leaves_every_non_agent_table_byte_identical` | OK for publish; G-H11 for shadow |
| Verified Updates page | M, labelled "VERIFIED FILING FACT" | R6 | Flag `EDGE_VERIFIED_UPDATES_PAGE_ENABLED`, off by default; writer has no caller | `tests/test_verified_updates_page.py::test_page_is_closed_by_default_and_renders_nothing_from_the_store`; `tests/test_agent_runtime_safety.py::test_the_moved_writes_exist_but_nothing_in_the_release_calls_them` | G-M11 (dormant) |
| Agent Review page | M, admin-only, escaped | R6 | `ui/pages/agent_review.py:129` | `tests/test_agent_review_page.py::test_a_non_admin_is_denied_and_builds_no_repository` | OK; G-M14 (nothing fills its tables) |

### 2.5 Page-level numbers, statuses and fixed copy

| Surface | Origin | Rule | Enforced in | Test | Status |
|---|---|---|---|---|---|
| Nav labels | C | — | `ui/ui.py:44-87` | `tests/test_shell_v2.py::test_sidebar_renders_one_flat_six_item_nav_with_no_group_labels` | OK |
| Nav count badges | K | R9 | `ui/ui.py:_nav_badge_counts:285`; failure returns 0 (`daily_news.py:397`, `ui.py:280`) | `tests/test_shell_v2.py::test_count_badges_render_only_when_backed_by_a_real_positive_count` | G-M6 |
| Sidebar "Live data · Filings refreshed HH:MM", Today "Updated HH:MM" | K (newest provider's last success) | R10 | `ui/ui.py:_latest_filings_refresh_label:307`; `dashboard.py:_eyebrow_text:88` | `tests/test_shell_v2.py::test_refresh_block_is_omitted_without_durable_scan_data_and_shown_with_it` | **G-H8** |
| Today subtitle "N high-signal events … in the last 7 days" | K | R9, R10 | `dashboard.py:_render_header:97` (`None` → unavailable) | none for the unavailable branch | **G-H7** (window and cap) |
| Today Themes card counts | K | R9 | `dashboard.py:_theme_counts:129` | `tests/test_company_theme_today_pages.py::test_today_counts_high_and_early_items_per_theme`; `tests/test_fail_closed_pages.py` | Fixed 2026-12-18 (G-H6) |
| Today Active thesis card | K + A | R9 | `dashboard.py:_published_theme_stats:155` | `tests/test_dashboard_data_integrity.py::test_theme_health_shows_real_published_theme_with_evidence_and_company_counts`, `::test_thesis_card_says_unavailable_when_theme_repository_construction_fails` | Fixed 2026-12-18 (G-H6) |
| Today Coverage health | K | R9 | `ui/components/coverage_health.py:lane_health:61` | `tests/test_company_theme_today_pages.py::test_today_coverage_health_says_unavailable_on_json_rather_than_guessing` | G-M7 |
| Feed count line, tier pills "High · N" | K | R10 | `daily_news.py:render:814,860` | `tests/test_redesign_v2_pages.py::test_signals_count_line_reflects_the_real_high_signal_count` | **G-H7** |
| Feed ingestion status | K, fails closed | R9 | `logic/daily_news_freshness.py:classify_ingestion:240`; `ui/components/daily_news_status.py:current_ingestion_status:158` | `tests/test_daily_news_ingestion_status.py::test_a_read_that_could_not_be_performed_never_asserts_that_no_run_exists`, `::test_the_two_not_knowing_states_are_distinct` | OK |
| Radar freshness line | K, fails closed | R9 | `logic/radar_freshness.py:compute_radar_freshness:177` | `tests/test_radar_freshness.py::test_state_e_durable_backend_configured_but_unreachable`, `::test_state_c_all_enabled_sources_stale` | OK |
| Company page Recent filings | K | R9 | `ui/pages/company.py:_recent_filings_html` | `tests/test_fail_closed_pages.py` | Fixed 2026-12-18 (G-H6) |
| Company page Source status | K | R9 | `company.py:_source_status_html:211` | `tests/test_company_theme_today_pages.py::test_company_page_states_unavailable_scan_status_rather_than_guessing` | OK; G-L (future timestamp reads "just now") |
| Theme page subtitle "N High and Early items in the last 7 days" | K | R9, R10 | `ui/pages/theme.py:150-157` | `tests/test_company_theme_today_pages.py::test_theme_page_lists_its_tracked_companies_with_links` | G-H6 fixed 2026-12-18; G-H7 open |
| Recent theme activity "14d · N items" | K | R9, R10 | `ui/components/recent_theme_activity.py:render:311`; `logic/recent_theme_activity.py:121` | `tests/test_recent_theme_activity.py::test_only_items_within_the_window_qualify` | G-M6 |
| Regional Brief, Recently Updated, thesis Live evidence | K + V | R9 | `dashboard.py:316-330,419-430` | `tests/test_dashboard_source_reads.py::test_a_failing_source_degrades_to_an_empty_pair_without_affecting_others` (codifies the gap) | G-M6 |
| Recently Updated row title | V, or **T** after a click | R4 | `ui/components/recently_updated.py:689` | `tests/test_recently_updated_translation.py::test_no_translation_call_on_initial_page_load` | **G-H10** |
| Recently Updated source label | C ("Signals") | — | `recently_updated.py:440,531` | none | G-M16 |
| Coverage tiles and registry columns | K over the static registry; "Eligible" hard-coded | R10 | `logic/issuer_coverage.py:get_coverage_summary:34`; `ui/pages/coverage.py:65` | `tests/test_coverage_page.py::test_coverage_page_summary_metrics_match_registry_counts` | G-L (labelled static) |
| Coverage measured panel | K, falls back to static schedule copy | R9 | `coverage.py:_render_coverage_freshness_panel:241` | none for the measured path | G-M7 |
| Companies / Themes index counts | K over the static registry | — | `ui/pages/companies.py:render:108`; `ui/pages/theme_index.py:render:87` | `tests/test_companies_and_theme_index_pages.py::test_theme_index_shows_every_theme_with_its_real_company_count` | OK |
| Methodology "polls N company feeds and M market-news sources" | K over registries | R10 | `ui/pages/methodology.py:27-74` | none asserts the numbers | G-L |
| Date formatting helpers | K | R9 | `logic/formatting.py:21-105` (invalid input returned unchanged) | `tests/test_formatting.py::test_fmt_date_invalid_returns_original` | G-L |
| Prices, returns | none rendered (`fmt_pct`, `theme_card`, charts are dead code) | — | — | `tests/test_recent_theme_activity.py::test_recent_theme_activity_files_compute_no_price_or_return_values` | OK |

### 2.6 Where generative and translation providers are called

| Provider | Call site | What it produces | Reaches readers? |
|---|---|---|---|
| DeepL | `data_access/translation/deepl_provider.py:DeepLProvider.translate:41`, only via `translation_service.translate_cached_with_outcome:164` | DART/EDINET title and excerpt translations at scan time (`dart/radar_pipeline.py:256,263`; `edinet/edinet_pipeline.py:358,365`); on-click title translations (`recently_updated.py:_do_translate:636`; `daily_news.py:_do_translate_headline:524`); dedup comparisons | Yes: Signals feed quotes, Radar card, Radar Signals, Recently Updated, Research Cases |
| Claude (research agent) | `mcp_agent/agent_session.py:default_generator:320` (model not pinned) | Claim headlines, statements | Only through the research-case write in shadow mode (G-H11). Publish mode is unreachable in this release. |

No other model or translation client exists in the code. Japanese IR pages
served through a site's own machine-translation layer are refused
(`issuer_news_page.py:72-85,324`).

---

## 3. Gaps, ranked by severity

Severity:

- **Critical**: live now on a reader-facing page, and text that is not the
  source's own words is presented as the source's own words or as an observed
  fact. A wrong fact would be read as the source's.
- **High**: live now, and either attributes our text to a source, shows a
  value that may be wrong or stale as if it were current, or raises a tier on
  evidence the reader can't see. Also a reachable write of model text to a
  reader-visible table.
- **Medium**: live but narrower or partly mitigated, or dormant behind a flag
  that is off and would be High if switched on.
- **Low**: wording, edge cases, internal pages, latent paths with no current
  data.

### Critical

**G-C1. Machine translation and template text are labelled "Fact · verbatim from … filing".**
- For DART and EDINET filings, the card quote is the DeepL translation:
  `filing_signal_bridge.py:531` `text = excerpt if is_english else excerpt_translated`.
- Our own sentence is put in front of it: `:553` `return f"{exact_note} {summary}"`,
  with `exact_note` = `"{label} as filed: ₩…"` (`dart_structured_fields.py:843`).
- The label ignores language: `feed_rows.py:237` `quote_label = f"Fact · verbatim from {item.publisher} filing"`;
  Cards view `editorial_coverage.py:102` "Verbatim from the filing · {publisher}";
  Company timeline renders it in an unlabelled `<blockquote>` (`feed_rows.py:443-444`).
- No machine-translation label appears anywhere on these rows. The only test
  of the label uses an EDGAR filing.
- Production: 33 OpenDART and 8 EDINET feed rows carry an excerpt shown this way.
- Breaks R1, R3, R4. A DeepL error (a dropped "not", a unit misread) is shown
  as a verbatim fact from the filing.
- **Status (2026-12-16, fixed):** the bridge stores the translation as the
  excerpt with `excerpt_origin = "machine_translation"` and the field note
  apart in `field_note` (schema V34). Every renderer labels a DART/EDINET
  quote "Machine translation (DeepL) · not the filing's own words", links the
  original filing (EDINET: portal plus document ID), and shows the note on
  its own line under "From the filing's field table". The label fails
  closed: only an EDGAR row is ever verbatim, whatever is stored
  (`logic/evidence_labels.py:filing_excerpt_origin`). The 41 live rows are
  repaired by `scripts/repair_translated_filing_quotes.py` (dry run first).
  Pinned by `tests/test_evidence_labels.py`. Since 2027-01-02 a DART field note is, where the
  table reads back, a checked excerpt of the filing's own field table
  (`dart_field_table`): each row is the Korean label and the value exactly
  as filed, with a reviewed English label, and every row is re-read in that
  filing's text before it is shown (no row, no excerpt). It is evidence for
  a High story (`filing_evidence:field_table`); the translation is not
  needed for that. Pinned by `tests/test_dart_field_table.py`. Left open: G-M3 (DeepL output is
  still not checked) and G-H2 (the note's converted figure).

**G-C2. Published thesis evidence ("Observed:") is unverified hand-written paraphrase, translation and derived figures.**
- `themes_research.py:489` renders `<strong>Observed:</strong> {item.fact}`.
- The shipped content (`scripts/create_theme.py`) includes an English rendering
  of a Japanese MD&A passage inside quotation marks with no translation label
  (`:205-210`), and computed ratios presented as observations ("~59% planned
  increase", "= 97% of FCF", `:177,220,282,304,338`). Thesis prose has more
  (`:149` "+59% YoY"; company notes `:396,404`).
- The workspace "Fact (what did the filing say)" box is free text
  (`theme_workspace.py:641`) and is never compared with the candidate's
  excerpt (`theme_evidence_promotion.py:74` checks non-blank only).
- No quote check exists anywhere on the thesis path. Thesis prose carries no
  "Eeva analysis" label.
- Production: 1 published thesis with 18 evidence items.
- Breaks R1, R4, R7.
- **Status (2026-12-16, fixed for the published thesis):** each fact is
  labelled "Analyst note · Eeva's reading of the filing, not a quotation" on
  the thesis page and the workspace. The six English renderings lose their
  quotation marks and say "in Eeva's English rendering (not a quotation)";
  the seven computed figures and one comparison say "Eeva's calculation,
  unverified" / "Eeva's comparison, unverified". Shin-Etsu's "largest buyback
  relative to its segment's forward capex plan" is removed: the thesis's own
  figures contradict it (Kioxia ¥800bn against a ¥450bn plan, 1.78x; Shin-Etsu
  ¥250bn against ¥176bn, 1.42x). The arithmetic whose inputs are written
  beside it is checked in `tests/test_theme_evidence_wording.py`, as is the
  absence of "₩" anywhere in this all-Japanese thesis; the inputs themselves
  were read by hand and stay unverified. Production is repaired by
  `scripts/repair_theme_evidence_wording.py`, whose dry run also counts any
  "₩" in the thesis (none on 2026-12-16) and corrects it to "¥". Left open:
  the workspace still accepts free text with no quote check, and three
  buyback-pace percentages do not show their inputs (R7).

### High

**G-H1. Our fallback sentence is shown as the publisher's summary.**
- `summary_grounding.py:25` `FALLBACK_SENTENCE = "The company published this update through its official Investor Relations channel."`
- Rendered under `"Summary · {publisher}"` (`feed_rows.py:226`, `daily_news.py:587`).
  No code in `src/ui` reads `is_fallback_summary`.
- The sentence is false for newsroom feeds that are not IR channels
  (NVIDIA, Samsung, Meta, SK Hynix, Cisco, Lam, Arm, Microchip, L3Harris and
  Firefly newsrooms).
- Production: 279 of 833 published issuer stories (34%) carry it. The largest
  publishers are MaxLinear 24, Marvell 23, AMD 20, Intel 18, Oracle 15,
  Synopsys 15, Bloom 15; Samsung 8, Meta 8 and SK Hynix 5 are newsrooms.
- Breaks R5.
- **Status (2026-12-18, fixed):** `generate_summary` returns no summary when
  a release has no description (`eeva_summary` None, `is_fallback` True); the
  sentence is gone from the code except as
  `evidence_labels.LEGACY_FALLBACK_SUMMARY`, used only to recognise old rows.
  The Feed, the Signals page and the cross-lane grouping read the summary
  through `evidence_labels.publisher_summary_text`, which drops fallback rows
  and the legacy sentence, so no "Summary · {publisher}" label stands over our
  text. Stored rows are cleared by `scripts/repair_fallback_summaries.py`.
  Tests: `tests/test_no_fallback_summary.py`,
  `tests/test_daily_news_page.py::test_a_stored_legacy_fallback_sentence_is_never_shown_as_the_publishers_summary`.

**G-H2. "As filed" figures that were converted, or lost their qualifier.**
- `exact_figure_note` (`dart_structured_fields.py:843`) prints
  `"{label} as filed: {exact_won(amount_won)}."`. `amount_won` is scaled from
  백만원/억원/조원 (`dart_event_fields.py:243`), so a figure filed as
  "6,367,124" in millions of won shows as "₩6,367,124,000,000".
- The note ignores `facts.approximate`: a plan filed as "약 84.4조원" (about
  ₩84.4 trillion) has an "about" in the headline (`dart_event_fields.py:272`)
  but "Value as filed: ₩84,400,000,000,000." in the note. That is false
  precision, under a verbatim label (G-C1).
- Operating profit, plan segments and the amendment "from" value appear only
  rounded, with no exact figure on the card (`dart_structured_fields.py:808-816`;
  `dart_event_fields.py:275,510-514`).
- Breaks R3.
- **Status (2026-12-18, fixed):** every parser records each figure as filed
  (`FiledFigure`: the filing's own digits, its unit, its 약). The note prints
  that: "Revenue as filed: 1,952,532 (₩100 million units). Eeva's
  calculation: ₩195,253,200,000,000." A won-unit figure needs no
  calculation. 약 is "about" on both. Operating profit, forecast operating
  profit, plan segments and the amendment's earlier figure are in the note
  too. A figure no parser recorded as filed is left out. The label wording
  is `evidence_labels.COMPUTED_FIGURE_LABEL`. Stored notes are rewritten by
  `scripts/repair_filing_field_notes.py`. Tests:
  `tests/test_field_note_as_filed.py`.

**G-H3. HTML cleanup can delete real text and produce a false sentence.**
- `summary_grounding.py:72-74` and `editorial_pipeline.py:210-212` decode
  entities first, then strip tags. A literal `&lt;` / `&gt;` in the text
  becomes `<`/`>` and everything between them is deleted.
- Reproduced: "Gross margin was &lt;5% versus 9% a year ago; operating costs
  rose &gt; 10% year over year." becomes **"Gross margin was 10% year over year."**
- The same function feeds tiering (`_classification_text`), so the
  corrupted text can also change the tier.
- Production: 14 published issuer stories contain escaped angle brackets.
  None produced a false sentence; in one (SK Hynix) a "<SK hynix's
  Position>" heading was deleted. Editorial stories were not measured
  (their raw descriptions aren't stored).
- No test covers a literal `<` or `>`.
- Breaks R1.

**G-H4. Tiers are raised by text the reader never sees.**
- Issuer lane: the tier comes from `_classification_text(item_excerpt)`, the
  whole description (`daily_news_pipeline.py:217-231`, `:836-841`). The card
  shows at most the first 400 characters (`MAX_SUMMARY_CHARS`), and only in the
  expanded Compact row or the Cards view. The Today High list and the Company
  timeline show no release excerpt at all (`feed_rows.py:443`, `:456`).
- `headline_must_justify` covers only headline-only sources and ispace. The US
  and Korean pilot feeds and five excerpt-allowed Japanese feeds are not
  covered.
- Reproduced by the audit: a 450-character-deep "$2B / +40% capacity" sentence
  tiers "NVIDIA Shares Developer Program Update" High while the shown summary
  does not contain it.
- Editorial lane: same pattern (`editorial_pipeline.py:490,498`); the headline
  ceiling did not stop an excerpt-only High in the audit's probe.
- When `translation_unavailable` is set, no description is shown, but it is
  still classified (see also G-M8).
- Breaks R8.
- **Status (2026-12-16, branch `fix/issuer-high-from-headline`): fixed for the
  issuer lane.**
  - `classify_issuer_story` now caps an excerpt-only High at Early for every
    source. The per-source opt-in (`tier_from_headline`, the
    `headline_must_justify` argument) is gone, so no registry entry can turn
    it off. The excerpt's reasons are kept behind `excerpt_only_capped:`.
  - Awards and honours ("Honoree", "Award(s)", "Awarded", "wins … honor")
    are Background unless the headline names money, a contract or order,
    public funding or a public customer awarding work, or a quantified
    business event. Event appearances (keynote, plenary, panel, fireside
    chat, "presents … vision", a named conference) are Background unless
    the headline carries a quantified business event. Both run on the
    headline before any gate, so no excerpt figure can lift them.
  - Real events that are only in the headline still reach High on the
    headline alone: quarterly results in the issuer's own words, "USD 1
    Billion", a priced or proposed stock offering, a money award, a
    capital project with its amount, a unit quantity ("2 Million
    Additional GPUs", "1 GW").
  - Scheduling notices ("Schedules … Earnings Release", "to Webcast …
    Conference Call", "to Report … Results on <date>") are Background
    results-date notices, before any gate.
  - Stored rows: `scripts/repair_issuer_story_tiers.py` (dry run first).
  - Still open: the editorial lane (`editorial_pipeline.py:490,498`) and the
    `translation_unavailable` point.

**G-H5. A future feed timestamp becomes the retrieval time, shown as the publication time.**
- `rss_atom_client.py:117-119`: `if parsed > now + _FUTURE_TOLERANCE: return now.isoformat()`.
- Shown as the published time on cards (`daily_news.py:563`,
  `editorial_coverage.py:162`) with no "estimated" marker. Applies to both
  lanes (TheElec, an enabled editorial source, sends naive Korea-time
  timestamps).
- `tests/test_daily_news_rss_atom_client.py::test_thelec_style_naive_korea_time_never_displays_as_a_future_date` locks this in.
- Breaks R9.

**G-H6. A failed read is shown as 0 or "none".**
- Company page: `company.py:152` `(entries or [])` turns a failed timeline read
  into "No filings in the last 7 days." beside a timeline that says
  "temporarily unavailable".
- Theme page: `theme.py:150` `visible = 0 if activity is None` gives "0 High and
  Early items in the last 7 days".
- Today Themes card: `dashboard.py:131-132` returns empty counts, so every theme
  shows 0.
- Today thesis card: `dashboard.py:161-162` returns `[]`, so the card reads "No
  published research thesis yet."; a per-thesis failure (`:167-168`) shows "0
  supports · 0 mixed · …".
- Theses index: `themes_research.py:240-241` shows "0 items", Companies 0 and an
  empty bar.
- `tests/test_dashboard_data_integrity.py::test_theme_health_absent_when_theme_repository_construction_fails`
  passes while the card makes the "no thesis yet" claim.
- Breaks R9.
- **Status (2026-12-18, fixed for the five places above):** Company "Recent
  filings", the Theme subtitle, the Today Themes card, the Today thesis card
  (list and per-thesis reads) and the Theses index cards say "unavailable"
  on a failed read; an empty read keeps its own "no …" wording. The
  dashboard test now asserts "Theses are temporarily unavailable." Tests:
  `tests/test_fail_closed_pages.py`. The nav badges, Regional Brief and
  Recently Updated (G-M6) are not part of this fix.

**G-H7. "Last 7 days" counts are really 72 hours and capped, and filings fall under the cap.**
- Filing rows are `EditorialStory` records, so they go through the editorial
  lane: 72-hour window, 5 per source, 20 in total
  (`editorial_pipeline.py:103-105`, `select_visible_editorial_stories:719-748`).
- The pages still say 7 days: `dashboard.py:106`, `:150` ("High + Early ·
  7d"); `daily_news.py:814,860`; `company.py:144,157,251-252`;
  `theme.py:157,180`. The Feed nav badge uses the same capped count.
- On a day with 12 High 8-Ks, at most 5 appear and Today reports "5
  high-signal events … in the last 7 days". A 4-day-old filing is dropped.
- Several tests assert the 7-day copy (`tests/test_daily_news_page.py`,
  `tests/test_company_theme_today_pages.py::test_today_counts_high_and_early_items_per_theme`).
- Breaks R10.

**G-H8. The refresh stamp has no date and no staleness check, under a "Live data" dot.**
- `ui.py:323-327` takes the newest provider's `last_successful_at` and prints
  only the clock time; `:337` renders the live dot. Today reuses it
  (`dashboard.py:91-93`).
- It bypasses `compute_radar_freshness`, which already handles stale and
  partial states correctly.
- If the worker stopped three days ago at 14:02, Today reads "Updated 14:02
  EST" with a live dot.
- Breaks R9, R10.

**G-H9. EDINET feed rows link to the API host, which refuses browsers.**
- EDINET candidates have `official_document_url=None`
  (`edinet_filing_candidate_adapter.py:76`), so the row link falls back to
  `filing.source_url`, the `api.edinet-fsa.go.jp` document endpoint
  (`filing_signal_bridge.py:652`). `feed_rows.py` and `editorial_coverage.py`
  never call `public_source_url`.
- Production: all 11 EDINET feed rows link to `api.edinet-fsa.go.jp`. The Radar
  card and Radar Signals page rewrite the same link correctly.
- Breaks R11.
- **Status (2026-12-16, fixed):** `feed_rows.build_entry` and the Cards view
  pass the link through `public_source_url`, and an EDINET row names its
  document ID beside the portal link, since EDINET has no public per-document
  URL.

**G-H10. Machine translations are shown without a label next to them.**
- Radar Inbox English "Filing summary" for DART/EDINET is DeepL text by default
  (`radar_card.py:553-557`). The nearby note covers the title only (`:150`,
  `:422`), and nothing shows when only the excerpt was translated. The full
  machine-translation note is inside the expander (`:355-356`).
- Today priority rows show DeepL titles for DART with no label; only EDINET is
  labelled (`cards.py:421`, comment "EDGAR/DART are unchanged").
- Recently Updated swaps the title for the DeepL text in place
  (`recently_updated.py:689`); the only cue is a button that now reads
  "Original". The test asserts the original is absent after translating.
- The Radar Signals drawer title (`signal_drawer.py:27`) is unlabelled.
- Breaks R4.
- **Status (2026-12-16, fixed):** the Radar "Filing summary", the Radar
  Signals card, priority row (DART, EDINET, any source), compact row and
  drawer, Recently Updated, the Daily News title line, Research Cases and the
  EDINET type label all carry the label next to the text, with the original
  beside it (`logic/evidence_labels.py`, `ui/components/translation_notes.py`).
  A news translation says "not the source's own words"; a filing's says "not
  the filing's own words".

**G-H11. Shadow mode writes model-written headlines into Research Cases, with no quote check.**
- `save_private_research_packet.py:57` sets `trigger_summary=first.headline, title=first.headline`,
  and `:76` inserts the bundle into `research_cases`, which is not an agent
  table. The MCP server never checks the mode or the kill switch.
- The Research Cases page (flag `EDGE_RESEARCH_CASES_ENABLED`, beta testers,
  not admin-only) shows it as the case title and "Summary"; only the field
  "Source type: autonomous_agent" hints at it.
- The headline is never quote-checked (G-M1), and the write happens before
  any publication decision. This contradicts the worker docstring "Nothing
  here can write outside the agent tables" (`scripts/research_agent_worker.py:20`).
  The shadow no-write tests persist through `agent_persistence` directly and
  never run this tool.
- Production: 0 agent cases today (all 235 research cases are radar leads).
- Breaks R6.

### Medium

**G-M1. The quote verifier is containment, not verbatim, and never checks the headline.**
- `quote_verification.py:149-155` treats the claim as a bag of words. The audit
  reproduced `verified=True` for a claim with the negation removed ("expect
  revenue … to exceed $10 million" against "We do not expect …") and for a
  swapped customer.
- `verify_proposal` (`:186-190`) checks `claim.statement` only; `headline` and
  `what_this_does_not_establish` are never checked.
- The module says it cannot catch reused words with a new meaning (`:28-31`).
  Publish mode is unreachable in this release, so this matters for G-H11 and
  for any future publish.

**G-M2. Headline rules have holes that `is_grounded_in` does not catch.**
- `is_grounded_in` ignores dropped negations and currency symbols: `is_grounded_in('the company did approve the merger', 'The company did not approve the merger')` and `is_grounded_in('$5 million', '€5 million')` are both True.
- Parentheticals are removed with no ellipsis, and trailing-clause trims only
  check for lost names (`filing_event_headline.py:100,241-261,396-406`), so a
  "(subject to stockholder approval)" can disappear.
- DART field-table headlines are templates, not deletion-only, and no check
  after parsing confirms each headline number appears in the excerpt. This is
  a decided feature (DECISIONS.md, "DART figures invariant…", 2026-12-16), but
  CLAUDE.md still states that all headlines are deletion-only. The rule text
  and the code disagree.
- **Status (2026-12-16, third bullet fixed):** R2 and CLAUDE.md name both
  kinds. `is_structured_headline_filed()` checks every structured headline at
  the point of return and fails closed to the document-type headline; it
  accepts all 122 template headlines built from the real DART excerpts in the
  test fixtures (`tests/test_structured_headline_check.py`). The dividend
  "up from ₩X" clause took ₩X from the previous filing, so it is no longer
  printed; the comparison still sets the tier. No live headline carried it.
  The first two bullets (negations, parentheticals under rule (a)) are open.

**G-M3. Nothing checks DeepL output.** `deepl_provider.py:59` returns the text
and `translation_service.py:183-190` stores it unchanged. Numbers, units and
negations are not compared with the original. This feeds G-C1 and G-H10.

**G-M4. Fixed defaults shown as assessed values on Radar Signals.**
`signal_promotion.py:173-178` sets Direction EMERGING, Horizon MULTI_WEEK,
evidence_count 1 and "Not yet reviewed." for every signal. Strength defaults to
Moderate when confidence is missing. These render as bare metrics
(`cards.py:287-289`) and drive Today's priority order
(`dashboard.py:231-238`). Separately, "Translation pending." is shown when no
provider is configured and no translation will arrive
(`cards.py:280-281`; `filing_display.py:1129-1131`).

**G-M5. Extractive text is labelled "Summary" and its cuts are not marked.**
`summary_grounding.py:104` and `editorial_pipeline.py:289` fall back to
`cleaned[:400].rsplit(" ", 1)[0]`, cutting mid-sentence with no ellipsis, and
sentence-boundary cuts aren't marked either. The issuer text is the
publisher's own words, labelled "Summary" (R5 says it is an excerpt).

**G-M6. A failed read looks empty in the lower Today sections, Live evidence and counts.**
- `dashboard.py:316-317,328-329,419-430` turn exceptions into empty lists,
  which render as "No recent tracked-issuer disclosures available.", "No
  recent updates available." and "No recent evidence yet."
- Theme activity skips a failed source and undercounts silently
  (`recent_theme_activity.py:148-149,193-194`); its total sums the 4 rows shown
  out of 5 themes (`logic/recent_theme_activity.py:121`, component `:324`).
- NOT_MATERIAL suppression fails open: `filing_visibility.py:51-54` returns
  an empty exclusion set on failure, so suppressed filings reappear.
- Nav badges return 0 on failure (`daily_news.py:397-398`, `ui.py:280-282`).
- `tests/test_dashboard_source_reads.py::test_a_failing_source_degrades_to_an_empty_pair_without_affecting_others`
  and `::test_an_unreachable_store_still_yields_an_empty_exclusion_set`
  codify this.

**G-M7. Coverage: a failed read shows fixed schedule claims, and unmeasured lanes vanish.**
`coverage.py:252-256` falls back to "scheduled hourly / every 30 minutes"
copy on any failure or empty result; the real intervals are
environment-overridable on the workers. `coverage_health.py:63` drops lanes
with no rows, while Today says "Gaps are shown, never hidden"
(`dashboard.py:211`). The staleness threshold uses the web service's interval
setting, not the worker's.

**G-M8. One CJK character in a description marks an English release "translation unavailable".**
`summary_grounding.py:117` checks the description too. "Murata Manufacturing
(村田製作所) announced a 20% capacity increase." gives no summary and the
caption "Translation unavailable — original text shown above." under an
English headline, while the hidden description still sets the tier.

**G-M9. Wire releases and regulators are tiered under the wrong rules.**
PR Newswire is registered as `INDEPENDENT_NEWS` (`source_registry.py:2036`,
despite its own note) and shown as "Editorial", so the
credible-reporting gate applies to paid releases. The manual
reclassification script classifies every editorial story as independent news
(`editorial_reclassification.py:196-198`), including SEC, FTC, Fed and JPX.

**G-M10. DeepL text is inserted into HTML without escaping.**
`cards.py:245` and `signal_drawer.py:75` render `signal.excerpt_translated` with
`unsafe_allow_html=True`; `cards.py:349` (dead code) does the same with the
title. Exploitability not verified.

**G-M11. The dormant Verified Updates page would publish model text as "VERIFIED FILING FACT".**
Not admin-gated, records are not re-validated on load
(`verified_update_store.py:53-62`), model headlines go into raw markdown
(`verified_updates.py:32`) and `source_url` gets no scheme check (`:35`). Flag
off by default; writer has no caller.

**G-M12. Thesis publishing paths without an evidence gate.**
Theme auto-publish (flag `EDGE_THEME_AUTO_PUBLISH_ENABLED`, off) counts
curator-tagged directions and checks forbidden phrases only
(`theme_auto_publish.py:112-178`), then publishes template prose. The CLI
`--set-visibility` path (`scripts/create_theme.py:611-634`) skips the
workspace's two-item, two-company threshold.

**G-M13. A dividend comparison is drawn from another filing that the card doesn't link.**
"up/down from ₩X" comes from the last dividend filing read for the same
company, whatever its type (`dart_structured_fields.py:1100-1115`), with the
date falling back to the filing date (`filing_signal_bridge.py:212`). The
change can raise the tier to High (`filing_signal_tiers.py:438-442`).

**G-M14. The agent's review trail is not durable.**
`agent_persistence.persist_evaluation` (`:112`) has no caller; decisions live
in a local JSON packet store with raw `AUTO_PUBLISHED`. The admin Agent Review
page reads tables nothing fills, so there is no admin view of what G-H11 wrote.

**G-M15. Thesis and case labels overstate what was checked.**
"Directly supported" (`research_cases.py:227`) means only that an assertion
links to evidence ids (`research_case_validation.py:13-16`). Thesis EDINET
links go to the portal root with a fragment that does nothing
(`create_theme.py:156`), so a reader can't open the page cited.

**G-M16. Recently Updated hides who published a row.**
Issuer and editorial rows both show "Signals" as the source
(`recently_updated.py:440,531`), and rows with the same headline across lanes
are merged keeping one URL (`:829-855`).

**G-M17. Unread dots are demo-seeded.** `unread.py:24-31` marks the two newest
signals unread in every new session "so the unread pattern has something to
demonstrate". The boot read behind it (`app.py:469`) is unguarded.

### Low

- **G-L1** EDGAR fallback headlines are not marked as fallbacks (`filing_event_headline.py:304`).
- **G-L2** "Title translation:" labels (`daily_news.py:600`; EDINET locator `filing_display.py:1368`) don't say "machine". Signal drawer puts a FACT chip directly above MT text (`signal_drawer.py:73`); a caption follows.
- **G-L3** Compact view (the default) shows no language marker and no "Translation unavailable" caption (`feed_rows.py:212-230`).
- **G-L4** Date helpers return the raw input on a parse failure (`formatting.py:30,40,72`); a missing day renders "Published " with no date (`feed_rows.py:short_date:304`, `:385`).
- **G-L5** JSON-backend store read failures look like empty stores (`editorial_story_store.py:62-65`, `daily_news_store.py:81-84`, `theme_store.py:108-116`).
- **G-L6** Legacy untiered stories are tiered at read time under rules that omit `headline_must_justify` (`daily_news_pipeline.py:249-252`), shown with the same badge as a stored tier.
  **Status (2026-12-16):** the missing cap is fixed with G-H4. The cap is inside `classify_issuer_story`, so the read-time path applies it too. The shared badge is still open.
- **G-L7** A future `last_success_at` reads "just now" on Coverage and the Company page (`coverage_health.py:99-101`).
- **G-L8** Hard-coded or drifting copy: "Taiwan and China are not connected yet" (`dashboard.py:211`) vs the registry's gaps; Methodology feed counts omit env-enabled gated sources; About still names Dashboard, Filings and Signals and refers to price figures that no page renders (`about.py:213-225`).
- **G-L9** NOT_MATERIAL always shows "routine ownership update" (`radar_status.py:40`), even when a different gate set it (operator page).
- **G-L10** EDGAR High tiers can come from item numbers that the card quote cuts off (`_remaining_after`).
- **G-L11** `rounded_won(999_960_000_000)` gives "₩1000.0bn" (`dart_structured_fields.py:691-694`).
- **G-L12** The date beside a Radar Signals source is the review time, not the filing date (`signal_promotion.py:165-167`).
- **G-L13** KOSDAQ "contract value" is the total including the conditional portion, without saying so (`dart_structured_fields.py:177-187`).
- **G-L14** Research-agent model is not pinned or recorded (`agent_session.py:278,302`); exception text goes into agent audit records (`agent_session.py:363,367`; `server.py:150`), against the CLAUDE.md rule; the kill switch does not stop sessions.
- **G-L15** Translation cache key omits source language, target language and provider, and the file is written non-atomically by both the dashboard and the workers (`translation_service.py:82-83,101-103`).
- **G-L16** Today makes a live Federal Register fetch on render (`policy_developments.py:35`); a failure silently hides the section.
- **G-L17** Research Cases "Summary" for radar leads is the form title `report_nm` (`research_lead_factory.py:160`).

---

## 4. What already holds

These are enforced in code and tested, and should be kept as they are:

- EDGAR extracted headlines pass `is_grounded_in` or fall back; reordering and
  paraphrase are rejected.
- Headlines are rendered exactly as stored.
- No Japanese or Korean news text is machine-translated on ingestion; pages
  served through a site translation layer are refused whole.
- The Radar card's EDGAR summary is an opening span or "Summary unavailable."
- DART cards are High only with figures in the headline, and an unlabelled
  DART category is not published.
- Feed ingestion status and Radar freshness keep "unknown", "unavailable",
  "stale" and "quiet" apart.
- Tier reason codes never reach readers.
- Publish mode for the research agent is unreachable in this release.
- No price, return or model-generated number is rendered on any page.

## 5. How this audit was done

Five read-only passes (filing cards; news; theses and evidence; model and
translation call sites; page-level numbers), each reading the code and the
tests and running small in-memory probes. Every Critical and High gap above was
checked by reading the cited lines on main at 44adcb4. Production counts are
from read-only queries on 2026-12-16. No code, data or configuration was
changed.

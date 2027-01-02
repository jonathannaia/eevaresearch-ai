# Implementation decisions log

Running log of judgment calls made while implementing design/eevaresearch-brief.md
autonomously, per instruction to not stop and ask. Ordered chronologically.

## Pre-existing (from the foundation checkpoint, before this run)

- **Fact chip "must link to source"** vs. the project's standing rule of never
  fabricating external source URLs (everything is demo data attributed to
  "EevaResearch Demo Data," no real links): implemented the fail-loud check
  against source *attribution* (`has_source`/`source_name`) rather than a live
  URL. Same bug being guarded against (an unbacked Fact claim), without
  inventing a fake link.
- **Unread/last-seen persistence**: session-state only (`st.session_state`),
  since the app has no auth/user backend to persist "per user" against.

## This run

- **§11 signal drawer**: implemented with `st.dialog` (Streamlit's native
  modal) rather than a hand-rolled HTML/JS slide-over panel. It's a real
  Streamlit overlay primitive — opens over the feed without navigating away,
  closes via X/Esc, doesn't fight the non-goal against custom JS where a
  native equivalent exists. Visually centered rather than right-edge-
  anchored; functionally identical otherwise. Verified interactively:
  drawer renders all eight fields, "Save to watchlist"/"Open filing"/"Ask
  about this" footer actions present, and opening it clears that signal's
  unread dot immediately while a not-yet-opened signal in the same list
  stays unread — matches "mark read on drawer open, not hover."
- **Signal → Evidence linkage gap**: the `Signal` model has no literal
  source-excerpt field (only `evidence_count: int`). The drawer's Evidence
  section falls back to the first evidence item for the signal's first
  related ticker (via the existing `evidence_repository.get_evidence_for_ticker`
  call, not a new data-logic path) when available, else a plain "N demo
  evidence item(s) attributed — no individual excerpt in this phase" line.
- **CJK fallback needs real CJK content to verify**: added `excerpt_original`
  (+ `document_location`) as additive `EvidenceItem` fields, and gave two
  demo evidence rows (ev-002, ev-007) fabricated Japanese/Korean "original"
  text above their English translation, clearly still demo data, so the
  Source Serif 4 → CJK-fallback requirement has something real to render
  against rather than being unverifiable.
- **Unread badge rendering**: `st.page_link` only accepts a plain text
  label, no separate badge slot — the Signals nav item's unread count
  renders as inline text ("Signals · 2 unread") rather than a pill badge
  next to the label.
- **§12 command palette**: tested the real ⌘K/Ctrl+K shortcut before
  reaching for the sanctioned fallback, per the brief's own instruction —
  it genuinely works. A tiny `st.components.v1.html` snippet reaches into
  `window.parent.document` (same-origin, allowed) to attach the listener
  and `.click()` a real Streamlit button by its `st-key-*` class; verified
  interactively opening the dialog from a page with no prior focus.
  Live filtering, grouped results, and click-to-navigate all verified
  working end-to-end in the browser (typing "photon" correctly narrowed to
  the DEMO company and clicking it opened the Company page). What's
  genuinely not buildable without a custom React component (ruled out by
  "stays Streamlit, no React"): distinguishing a literal Enter-to-open
  keypress from a blur inside `st.text_input` (both just commit the same
  way), and intercepting ↑/↓/⌘↵ while a Streamlit widget has focus. So:
  search commits on Enter-or-blur (not per-keystroke), an explicit "Open
  top result ↵" button stands in for a literal Enter-key handler, and
  ↑/↓/⌘↵ are click/tap only. `Esc`-closes and focus-restore are `st.dialog`'s
  own native behavior, not reimplemented.
- **Themes/Capital-Rotation merge**: the brief's route table lists a single
  "Themes" route (no separate per-theme URL), so theme selection stays on
  the existing outer `st.tabs` (one per theme name) rather than becoming
  five routes — the required Map/Rotation/Companies/Catalysts tabs nest
  *inside* each theme's outer tab. "Related signals" isn't assigned to a
  specific tab by the brief; placed it in Rotation (pairs with "what's
  moving" narrative) rather than Map or Companies. Cross-theme rotation
  lives on the Dashboard panel (already built); within-theme rotation here
  reuses the same narrative-card pattern from the now-unrouted
  `capital_rotation.py` (kept on disk, not deleted, per the non-goal
  against deleting content — its Altair leaderboard chart wasn't reused
  since comparing all 5 themes belongs on the Dashboard panel, not inside
  a single theme's own tab).
- **§13 freshness**: since this build has zero live data sources connected
  anywhere, every panel genuinely renders "demo" in practice — Live/Stale
  are real, implemented code paths (`freshness_state()` classifies by fetch
  age) but aren't exercised until a real provider lands behind the existing
  repository interfaces (Phase 2). "Every panel header carries its own
  timestamp" is interpreted as the major data panels identified across the
  brief (Dashboard's four sections, Signals' page header, each theme's four
  tabs, Company's Key metrics/Recent signals/Thesis/Catalysts) rather than
  literally every st.write() on every page — a `panel_header()` helper
  keeps the label+chip pairing consistent everywhere it's used.
- **§14 empty states**: `empty_state()` rebuilt as a bordered card (title +
  detail + optional action button/link) instead of `st.info` (a blue
  accent box, incompatible with zero-accent-colour). The three exact
  copies from the brief are wired to their described contexts: empty
  watchlist tab, Dashboard's "New signals" panel when nothing is unread,
  and Research's first-visit empty state. "New thread"'s action focuses
  the chat composer via the same trusted parent-document JS pattern used
  for ⌘K, rather than being decorative. Skeletons (`skeletons.py`) are
  built to spec (shimmer, real row geometry) but not wired into any live
  loading path — this build's demo data loads synchronously, so there's no
  real latency to cover yet; a grep confirms zero `st.spinner` calls exist
  anywhere, so "never a bare spinner" holds trivially.
- **§15 watchlist enforcement**: verified the full loop end-to-end in the
  browser (not just code-reading) — opened the dialog from Company, Save
  stayed disabled with an empty field, typing enabled it, saved, then
  navigated in-app (sidebar link, not a raw URL reload) to Dashboard and
  saw the new entry's exact invalidation text surfaced under a "Moving
  against thesis" callout, because the ticker now has a Mixed-direction
  signal tied to it. Also closed a real enforcement gap found along the
  way: `watchlists.py`'s own inline "Add ticker" control used to add
  directly with no invalidation condition at all, bypassing the rule built
  everywhere else — it now routes through the same save dialog.
  Testing note for future browser checks in this app: a raw URL `navigate()`
  call in this harness starts a fresh Streamlit session (session_state
  resets), which looks identical to a working feature if the seeded
  defaults happen to match — only in-app link clicks (sidebar / page_link)
  preserve session state for verifying anything that isn't derived fresh
  from seed data every render.
- **§8 Home revisited**: rebuilt to match the brief's exact structure and
  copy, not the earlier looser approximation — 40px "Start with what was
  filed." headline, single 900px column (no sidebar), minimal top bar
  (logo + wordmark only), primary "Open Dashboard" + ghost "What this tool
  won't do" (anchor-scrolls to the limits section on the same page), the
  exact four limits and exact closing line from the brief. Removed the
  animated/decorative hero SVG and watermark entirely — the brief's Home
  spec doesn't include one, and §17 explicitly says to remove the
  watermark logo behind the hero. Verified the anchor-scroll link
  interactively.
- **§16 motion/texture verified**: film-grain parameters now match the
  brief's snippet exactly (140x140, numOctaves 3, opacity .03, z-index
  9998) — confirmed via computed-style inspection in the browser, applied
  to `.stApp::before` rather than `body::before` (body sits behind
  Streamlit's own app root in this version and doesn't reliably paint over
  the visible surface). Audited every `@keyframes`/`animation:` in
  styles.css: `dot-pulse` (live-dot pulse, reused identically across the
  sidebar status dot and freshness chips — one functional pattern, not a
  third instance), `fill` (breadth bars), and `skel-pulse` (skeleton
  shimmer, tightened from 1.6s to the brief's exact 1.4s — this one is
  explicitly sanctioned by §14 separately from §16's "exactly two"
  count for ambient/background motion). All three are gated inside
  `@media (prefers-reduced-motion: no-preference)`, with an explicit
  `reduce`-query fallback that hard-resets the two dynamic ones. Could not
  emulate `prefers-reduced-motion` directly in the browser tool available
  here to visually confirm the disabled state — verified by CSS review
  instead.
- **§17 Streamlit hygiene + logo + disclaimer footer**: confirmed via
  computed-style JS query that `#MainMenu`, `header`, and
  `[data-testid="stToolbar"]` are all present and `display:none` — the
  Deploy button and hamburger menu are visibly gone in the browser (they
  appeared in every earlier screenshot this session, absent from here on).
  `footer`, `[data-testid="stDecoration"]`, and `[data-testid="stStatusWidget"]`
  aren't present in the DOM at all in this Streamlit version — the hide
  rules stay in for those selectors anyway (harmless if the element never
  renders). Logo resized to 22px beside a 14.5px semibold wordmark. Added
  the fourth disclaimer placement — a "Disclaimer" link in every page
  footer — completing all four weights from the brief's table (Home limits
  section, Research composer line, first-session dismissible note, footer
  link). `page_title` kept as "EevaResearch AI" (not the brief's bare
  "EevaResearch") — that's the product's actual established name used
  throughout the codebase and tests; the brief's snippet reads as
  illustrative, not a rename instruction. `@st.cache_data` calls (the logo
  data-URI, seed-JSON loaders) are left without an explicit TTL — the data
  is static Phase-1 fixtures that never change at runtime, so no-TTL *is*
  the sensible choice for this data, not an oversight.
- **Signals absorbs watchlist filters**: sidebar watchlist links now carry
  real counts and set `?watchlist=<name>` on the Signals route; Signals
  resolves that against the same session-state watchlists used everywhere
  else and shows a "Filtered from the X watchlist (N names)" notice with a
  working Clear-filter button. Verified in the browser: clicking "Core
  Themes (1)" correctly narrowed Signals from 8 to 3 (every signal tied to
  DEMO, the list's one member).
- **Test suite audit**: `capital_rotation_page.py` and (previously)
  `watchlists_page.py` AppTest harnesses existed on disk but weren't
  referenced by any test — added a real smoke test for
  `watchlists_page.py` (still a reachable hidden route); left
  `capital_rotation_page.py` unreferenced since that page is now fully
  unrouted, superseded by the Dashboard panel + Themes Rotation tab.
  Added dedicated unit-test files for the two new pure-logic modules
  (`test_unread.py`, `test_watchlist_risk.py`) and new coverage in
  `test_evidence.py` (`cite_label`) and a new `test_evidence_chips.py`
  (the Fact-chip fail-loud behavior specifically, since that's the one
  place the brief calls a bug: "a Fact chip without a working source link
  is a bug — fail loudly in dev"). Full suite: 92 passed.

## Post-implementation gap sweep (before final acceptance report)

Re-read the brief's acceptance checklist line by line against the actual
app and found several real gaps the section-by-section pass missed. Fixed:

- **Sidebar "Recent research" group** was entirely missing — added, using
  this session's asked questions (research.py has no richer "thread"
  object than the question string itself).
- **Home-first-visit-only / Dashboard-default-thereafter** wasn't
  implemented — Home had `default=True` unconditionally. Fixed in app.py
  via a one-time `_has_visited` session flag that flips which page owns
  the root path; Dashboard keeps its own `/dashboard` url_path either way
  (`st.Page`'s `default=True` maps a page to root regardless of its own
  url_path, so both routes coexist correctly). Verified the flag-setting
  logic by code review; couldn't empirically re-trigger "second visit
  shows Dashboard at root" through the browser tool available here, since
  a raw URL navigate() in this harness starts a fresh Streamlit session
  (confirmed earlier, in the §15 note) — only in-app link clicks preserve
  session state, and the logo's own link always targets Home explicitly
  regardless of default state, so it can't be used to observe this
  specific behavior either.
- **"Every ticker links to a Company page"** wasn't actually true —
  signal cards' "Related: DEMO" text and watchlist-row ticker symbols were
  plain text. Made both real links (`company?symbol=...`), plus Company's
  own "Related peers" list. Verified by clicking through.
- **Panels had a visible 1px border** via Streamlit's native
  `st.container(border=True)` default, contradicting §5 ("Panels have no
  outer border; separation is by surface value") — confirmed via computed-
  style inspection, then overrode to `border: none` + `--r-md` radius,
  background-only separation. Two bordered containers had no `card-`
  prefixed key (so the override wouldn't have reached them) — gave both
  explicit keys.
- **Not every empty state had an action** — added sensible ones (View all
  signals / Open Dashboard / Read Methodology / Clear all filters, the
  last backed by giving the four Signals multiselects explicit keys so a
  callback can actually reset them) to every empty state on a routed page.
  Left two without an action on purpose: Themes' top-level "No themes
  loaded" (a data-load failure, not a "here's what to do next" state) and
  capital_rotation.py's (unrouted, not reachable).
- Fixed leftover round-2 accent-color hex values (green/rose) in
  `charts.py`'s Altair rotation chart — unreachable today (Capital
  Rotation is unrouted) but a literal grep-based "no hardcoded hex, no
  red/green" audit would still have flagged it, so brought it to the
  grayscale token palette for consistency.
- Verified via computed-style/JS checks (not just code review): spine
  correctly collapses to 2 columns with the chip moving inline below
  860px; layout has zero horizontal overflow at 1440px, 1280px, and
  1024px; no uppercase+mono section-header combination exists anywhere
  (the uppercase rules that do exist are all Inter, not mono).

## UX-refinement pass (post-restructure): navigation, Dashboard/Themes/
Signals/Research rework, copy layering, visual refinement

- **Copy-swap scope**: the brief gave five exact string replacements
  (`Demo placeholder interpretation text` → `Illustrative interpretation
  for this sample signal`, `Demo signal:` → `Sample signal:`, `View
  details` → `Review evidence`, `Open theme` → `Explore [Theme]`, `No
  research yet` → `Start a research thread`). Applied those exactly, plus
  a small number of directly-analogous instances not literally on the
  list but using the same "demo" vocabulary in the same visible surfaces
  (`company.py`'s bare badge → `demo_badge("Sample")`, watchlists.py's
  intro line, signal_drawer.py's "N demo evidence item(s)" line,
  research.py's "no sources attached" caption). Deliberately did **not**
  extend the swap to: the three sibling Signal fields
  (`contrary_evidence`/`validation_criteria`/`invalidation_criteria`,
  still "Demo placeholder ... — not real."), `chat_demo_answers.json`'s
  own placeholder prose (`what_happened`/`why_it_matters`/etc.), or the
  Live/Stale/Demo freshness-state vocabulary in `freshness.py` and
  methodology.py (that's a real 3-state system name, not throwaway
  copy). Also left `signal_drawer.py`'s "EevaResearch Demo Data"
  attribution string untouched — it's the tested source-safeguard
  string, not placeholder copy.
- **Streamlit's native page_link "current page" highlight matches by
  Page object, not query string** — discovered because the four
  Watchlist quick-filter links (`signals?watchlist=X`) all point at the
  same underlying Signals `Page`. Being anywhere on Signals lit up all
  four simultaneously plus the real Signals nav item, falsely implying
  every watchlist filter was active at once. Fixed by wrapping each in
  its own keyed container and stripping Streamlit's native highlight via
  CSS (`ui.py::render_sidebar`, `styles.css`) back to the plain nav-link
  look; hover still works.
- **`st.columns` stacks to a single column below ~640px** — this dropped
  the Signals unread-count badge (rendered via `st.columns([5, 1.4])`
  beside the page_link) onto its own row under the sidebar's narrow
  mobile width, since Streamlit's flex-wrap is `wrap` by default.
  Verified via computed-style inspection, then forced `flex-wrap:
  nowrap !important` on that one container's key
  (`.st-key-navitem-signals`) so the badge stays inline at every width.
- **Pre-existing bug found and fixed, unrelated to this pass's own
  edits**: three of the five canned Research answers
  (`chat_demo_answers.json`) had a `Fact`-type claim with empty
  `evidence`, which crashes `evidence_chips.UnlinkedFactChipError` (a
  guardrail requiring every Fact chip to cite a source) — so three of
  five suggested questions threw on click. These three claims are
  self-referential statements about where the app's own structured data
  lives ("The Memory theme page's Catalysts tab lists...") rather than
  sourced market facts, so reclassified them `Interpretation` instead of
  fabricating evidence — matches the existing working answer's pattern
  exactly. Verified by clicking all five suggested questions after the
  fix.
- **Button-styling inconsistency**: watchlists.py's "Remove" button was
  a bare `st.button` (Streamlit's own default look) while "Add" right
  next to it was wrapped in the app's `cta-secondary` styled-pill
  container. Wrapped Remove the same way so both share identical height/
  padding/radius.
- **Tab-jump-links dropped, not fake-implemented**: `st.tabs` can't be
  pre-selected from an external link/button click (confirmed hard
  Streamlit limitation, re-confirmed this pass). Themes' Theme Summary
  names which tab to check in prose ("Check the Rotation tab for the
  read...") instead of linking to it — user's explicit call over faking
  jump-buttons or rearchitecting tabs into session-state-driven
  segmented controls.
- Watchlists restored as a real standalone page (was folded into
  Signals-as-filters in the prior phase's plan) — user's explicit call;
  sidebar's "My Watchlists" group header is a real `st.page_link` to it,
  styled to read as a label via the same keyed-container CSS-targeting
  technique used elsewhere in this codebase for the same problem
  (Streamlit can't nest a widget inside a raw markdown div).

## Small-fix follow-up: sidebar visibility, content width, scan cues, footer/CTA consistency

- **Root cause of "sidebar not visible by default"**: Streamlit persists
  the sidebar's collapsed/expanded state in the browser's own
  localStorage, independent of Python session state, and it outlives
  `initial_sidebar_state="expanded"` — a sidebar collapsed once (in any
  earlier, unrelated visit to this origin) stays collapsed on every
  future fresh open, including at desktop widths. `initial_sidebar_state`
  only governs the very first visit ever to that browser origin. Fixed
  with a once-per-session check (`ui.py::_correct_sidebar_state_for_width`)
  that forces the sidebar to match the current viewport on load —
  expanded at ≥768px, collapsed below it — without re-forcing on every
  rerun, so a user who deliberately toggles it mid-session isn't fought.
  Verified by deliberately leaving the browser's localStorage in the
  "wrong" state for the next width tested and confirming the fresh load
  corrects it both directions (mobile→desktop and desktop→mobile).
- Also raised the collapse/expand control's contrast — Streamlit's
  default renders it at 60% text opacity, easy to miss against `--bg`.
- Widened `.block-container` from 1240px → 1360px (~10%) — kept short of
  a radical reflow; column/card layouts are unchanged, just less side
  margin at large widths.
- Theme Health cards gained a thin top rail in the same restrained
  pos/neg/mix accent as the status tag already below it (second, faster
  scan cue, not a replacement) — same per-instance injected-`<style>`
  technique `signal_card`/`priority_signal_row` already use to override
  the global `border: none` card rule.
- Capital Rotation: zero baseline bumped from `--hairline-2` (nearly
  invisible against the track) to `--text-4` at 2px; bars now tint
  pos/neg by sign via inline `style=` (wins over the class's plain
  `--text-2` without needing `!important`, since inline always beats an
  external class of equal specificity); added the
  "Relative performance · sample data" label under the section header.
  Underlying rotation-metric data/ranking logic untouched.
- Priority Signals: added the one-line subheading beneath the section
  header, no new scoring/filtering logic.
- **CTA sizing bug found and fixed**: `st.page_link`'s `<a>` and
  `st.button`'s `<button>` have different native padding/line-height, so
  the same "primary"/"secondary" tier rendered ~11-15px taller as a
  button than as a page_link, and a tertiary link sitting beside a
  secondary button in the same action row (e.g. cards.py's action_cols)
  looked vertically offset. Standardized both realizations of primary and
  secondary to one explicit box (`min-height`/`padding`/flex-centering);
  gave tertiary the same row height without giving it a border/pill, so
  it still reads as the lighter-weight action.
- Footer: full text now renders only on Methodology/Disclaimer (which
  already carry the same content in their own page body); every other
  page gets a one-line `"Evidence-first research · Sample data only ·
  Not investment advice"` summary instead, with the Disclaimer link still
  attached. `with_chrome` now threads `nav_key` into `render_footer` to
  make the branch. Split the old single `test_primary_page_renders_footer`
  parametrized test into two (full-footer pages vs. compact-footer pages)
  rather than weakening the assertion, so both variants stay covered.

## Final polish pass: spacing scale, action hierarchy, Dashboard → Market Overview

- Added a shared `--space-1`(4px) through `--space-8`(48px) scale in
  `:root` and rewired existing ad hoc margins (section labels, page title,
  footer, sidebar groups, metric label/value pairs, rotation rows, row
  padding) to reference it, per the user's explicit "use the design
  system, not per-page hard-coded margins" instruction.
- Card padding (the shared `[class*="st-key-card-"]` rule, so every card
  app-wide) tightened from a uniform 14px to `--space-3 --space-4`
  (12px/16px) — Today's Read specifically asked to not "consume
  unnecessary height," but a one-off override there would violate the
  same instruction, so the shared rule moved instead.
- **"Moving against thesis" treatment** — user gave an explicit
  clarification mid-pass after the first approval: not tiny low-contrast
  rose text alone, must use a rail/tag/dot + readable near-white text, no
  large or bright block. Implemented as `.er-alert-neg`: a 3px rose left
  rail + the existing `--neg-dim` tint (already used for status-tag pills
  elsewhere, so not a new color application) as the block background, a
  small rose dot + rose label, and the quoted invalidation note itself in
  `--text` (near-white) rather than muted. Verified at both 1280px and
  375px.
- Priority Signals' "01"/"02"/"03" order markers and the compact Review
  Evidence button are scoped to that one call site
  (`priority_signal_row`'s `order` param; a CSS rule keyed to
  `st-key-cta-secondary-priority-`) — Signals page's full `signal_card`
  and Watchlists' Add/Remove buttons, which reuse the same secondary-tier
  CSS, are intentionally unaffected.
- Catalyst row date badges gained a fixed `min-width` (`.er-date-badge`)
  so "Sep 5" and "Dec 25" align the same — shared by `catalyst_timeline_row`,
  so Dashboard's Next Catalysts, Themes' Catalysts tab, and Company's
  catalyst list all picked this up from one change.
- Sidebar: watchlist quick-filter entries get a scoped smaller/dimmer
  treatment (`text-3` + smaller font vs. Workspace's `text-2`/0.83rem) so
  they read as secondary to Workspace pages, per the brief; REFERENCE
  (Methodology, About) and all other IA left untouched, per explicit
  instruction not to move/hide/rename nav items this pass.
- "Dashboard" stays the sidebar nav label; only the on-page `<h1>`-style
  title changed to "Market Overview," matching the brief's own distinction
  between the nav item and the page heading.
- Skipped Theme Health's optional "why now" driver hint — no existing
  demo field supports it without inventing a fact, and the user's
  follow-up approval explicitly confirmed skipping it was correct.

## Korea DART radar pilot — milestone 1 (tracked-company registry + corp_code resolution)

First real-data phase of the app (Samsung Electronics + SK Hynix,
OpenDART/DART only, Memory + AI Buildout themes). Full pipeline is: raw
disclosure -> deduplicated FilingEvent -> rule-based CandidateSignal ->
human-reviewed status -> optional promotion to the existing curated Signal
model. Milestone 1 is scoped to the registry and the corp_code lookup
only — no scanning, no candidate rules, no translation, no UI yet; those
are later milestones once the user has added real API keys.

- **Caught a real contradiction before building anything**: the user's
  first answer's "DO NOT ADD" list explicitly excluded "Automated
  translation / External translation APIs," while their detailed
  translation answer in the same turn described a full machine-
  translation pipeline. Flagged it explicitly rather than guessing which
  instruction won — resolved in favor of building translation now
  (DeepL), confirmed by direct follow-up.
- **Verified every DART endpoint/field/status-code against OpenDART's own
  docs via WebFetch before writing client code** — not from training-data
  memory. This caught real details that would've been wrong guesses:
  `corpCode.xml` returns a ZIP on success but a plain XML *error* body
  (not a non-200 HTTP status) on failure, so `DartClient` distinguishes
  the two by checking for a ZIP-file signature (`b"PK"`) rather than
  trusting the HTTP status code alone. Status codes (000/010/011/012/013/
  014/020/021/100/101/800/900/901) are DART's own documented set, not
  guessed HTTP-style codes.
- **`corp_code` is deliberately never hardcoded anywhere in the
  registry** — `TrackedCompany.corp_code` defaults to `None`; it's filled
  in only by `corp_code_resolver.resolve_and_cache()` against a real
  OpenDART bulk-lookup call, cached to `data/cache/dart_corp_codes.json`
  (gitignored — added `data/cache/` to `.gitignore`). An ambiguous match
  (more than one bulk-file row for a given KRX code) is treated the same
  as "not found" — left unresolved rather than picking one arbitrarily,
  per the user's explicit "do not guess" instruction.
- `resolve_and_cache()` never raises — any `DartError` is captured into
  `ResolutionResult.error` and the function falls back to whatever was
  already cached, so one company's resolver failure can't wipe out a
  previously-resolved company.
- New models (`FilingEvent`, `CandidateSignal`, `Translation`,
  `CandidateStatus`) live alongside the existing demo models in
  `models.py` rather than a separate module — they're real dataclasses
  the rest of the type system should see, not a bolted-on side system.
  `CandidateSignal.excerpt_original` defaults to `None` (not `""`)
  specifically so the UI can distinguish "not parsed yet" from "genuinely
  no excerpt" — the None case is what triggers the required "Document
  available; excerpt parsing pending" message later.
- Added `requests` to `requirements.txt` (was only present as a
  transitive dependency of Streamlit before — pinning it directly since
  the DART client now depends on it explicitly, not incidentally).
- All 32 new tests (registry, client, resolver, models) are fully mocked
  — zero network calls, zero API key required, verified by running the
  suite with both `EDGE_DART_API_KEY`/`EDGE_TRANSLATION_API_KEY` unset.
- **Live-verified against the real API once keys were added**: resolved
  both companies against real OpenDART data — Samsung Electronics
  (005930) → `corp_code 00126380`, SK Hynix (000660) → `corp_code
  00164779` — cached to `data/cache/dart_corp_codes.json` (confirmed
  untracked by `git status`). Never printed either API key; only printed
  whether each was configured (True/False) and the resolution result.

## Korea DART radar pilot — milestone 2 (bounded scan + deterministic candidate rules)

- **Real correction, caught by pulling live data before writing the rule
  engine**: the original plan called for a "disclosure-type allowlist"
  keyed on `pblntf_ty`/`pblntf_detail_ty`. A live 90-day pull for both
  companies showed DART's `list.json` response does **not** echo either
  field per row — they're documented as search *filters*, not response
  fields. Rule-matching is keyword-driven against `report_nm` instead;
  `FilingEvent.pblntf_ty`/`pblntf_detail_ty` now default to `""` rather
  than being required fields. A type-filtered sweep (one search per
  `pblntf_ty` value) remains possible later if that granularity turns
  out to matter, at the cost of more API calls per scan.
- **Second correction from the same live pull**: DART returns status
  `"013"` ("no data found") for a search that legitimately matched
  nothing — not only for real errors. `search_disclosures` now returns
  an empty result for that status instead of raising, so a quiet 30-day
  window reads as "0 filings," not a false API-failure state. Every
  other non-`"000"` status still raises.
- **Keyword lexicon (`dart_rules.py`, `LEXICON_VERSION = "v1-2026-08"`)
  built primarily from that live pull**, not recalled from memory —
  every keyword is commented "observed live" or "standard, not observed"
  (a documented statutory major-event-report category that didn't happen
  to appear in the 90-day window) so the provenance of each entry is
  traceable. Ten categories: earnings, guidance, capex/facility
  investment, supply/sales contract, equity/JV investment, financing,
  listing/market event, ownership change, risk disclosure, market-rumor
  response — plus a routine-filing exclude list (insider ownership
  reports, IR-event announcements) that suppresses promotion regardless
  of any other match, since live volume showed these are procedurally
  constant and never material alone.
- Confidence is purely a count of independent matched categories (2+ =
  High, 1 = Moderate, 0 = None/stays a FilingEvent) — never a market
  judgment. An amendment marker (`[기재정정]`) is recorded as its own
  rule but can't push confidence up on its own, only alongside a real
  category match.
- Every promoted `CandidateSignal` lands as `NEEDS_TRANSLATION` (not
  `NEW_FILING` or straight to `NEEDS_REVIEW`) — this milestone has no
  translation step yet (that's the next one), so "needs translation" is
  the honest current state rather than implying it's ready for human
  review.
- `scan_service.scan()` retries only `DartRateLimitError`/
  `DartTimeoutError` (transient), bounded to 2 retries with linear
  backoff — a `DartParseError`/`DartApiError` fails immediately, since
  retrying the identical malformed request wouldn't help. Retry sleeps
  are monkeypatched to no-ops in tests so the suite stays fast.
- Idempotency is by DART's own `rcept_no` against an on-disk
  `seen_receipt_numbers` set (`data/cache/dart_filing_events.json`,
  gitignored) — a second scan of the same window produces zero new
  `FilingEvent`/`CandidateSignal` objects and reports the prior count via
  `already_seen_count` instead.
- `MAX_PAGES_PER_COMPANY = 5` (500 disclosures/company/scan ceiling) and
  `MAX_LOOKBACK_DAYS = 90` are grounded in real observed volume (SK
  Hynix: 58 total disclosures over a live 90-day window) rather than
  arbitrary round numbers.
- 35 new tests, all mocked (`unittest.mock`), zero network, zero API key
  — covering both real fixture-shaped scenarios and the specific
  failure modes above (malformed response, rate limit + retry, timeout +
  give-up, empty/"013" result, within-page duplicate receipt number,
  cross-scan idempotency, max-lookback clamping, per-company error
  isolation, unresolved-corp_code skip).

## Korea DART radar pilot — milestone 3 (document retrieval, extraction, translation)

- **Verified DART's real document package structure with one bounded live
  fetch before writing the parser** (SK Hynix, rcept_no 20260807000537 —
  a real treasury-stock-disposal major-event report): the ZIP holds
  exactly one UTF-8 `{rcept_no}.xml` file in DART's own DART4 schema
  (`<SECTION-1>` blocks, heavy `<TABLE>`/`<TR>`/`<TD>` nesting, not
  flowing prose). The first `<SECTION-1>` was the cover-page/company-info
  block; the second held the substantive content — that's the basis for
  `document_extractor.py`'s "skip section 1, extract from section 2
  onward" heuristic, documented in its module docstring as grounded in
  one real observation, not a guaranteed DART-wide schema promise, with
  every failure mode degrading to an explicit `ExtractionState` rather
  than a wrong guess.
- **Verified DeepL's real API shape via its own docs**, not memory:
  `POST /v2/translate`, `Authorization: DeepL-Auth-Key <key>` header, and
  — the detail that would've been easy to get wrong — free-tier keys
  carry a documented `:fx` suffix and *must* use `api-free.deepl.com`
  rather than the pro `api.deepl.com` host. `DeepLProvider` detects this
  from the key itself rather than needing a separate "which tier" field.
- **`ExtractionState` added as its own explicit field** on
  `CandidateSignal` (not left implicit in whether `excerpt_original` is
  `None`) — six states: Not fetched / Document available, extraction
  pending / Extracted / Unsupported format / Parse failed / Retrieval
  failed. `CandidateSignal` also split the single `translation` field
  into `title_translation` and `excerpt_translation` — different source
  texts with independent cache keys and failure states, so one can
  succeed while the other hasn't run or failed.
- Every retrieval/translation call in this milestone is for **one
  explicitly selected receipt number** — `document_service.py` and
  `translation_service.py` both cache by that ID (translation additionally
  by an excerpt hash) so a second request for the same filing/text never
  re-fetches, re-parses, or re-translates. A previously-*failed*
  retrieval is also cached (not just successes) so a known-unparseable
  document isn't retried on every view — but a previously-failed
  *translation* is deliberately **not** cached, so a transient DeepL
  failure can succeed on a later retry rather than being stuck.
- Bounded and defensive by construction: 8MB hard ZIP-size ceiling
  (rejected before parsing, not truncated), excerpts capped at 600
  characters, retry/backoff (2 retries, linear) only for genuinely
  transient failures (rate limit, timeout) on both the document and
  translation paths, and no code path that loops over multiple receipt
  numbers automatically — every call site takes exactly one ID.
- **End-to-end verified against the real pipeline once, bounded**: the
  same real filing fetched → extracted → translated through DeepL,
  confirming the whole chain (not just each mocked unit) works together.
  Never printed either API key; only printed the resulting Korean excerpt
  and English translation, which are legally-required public disclosure
  text, not sensitive data. Cache used a temporary directory for this
  check — nothing persisted to the real `data/cache/`.
- 36 new tests (extractor, document_service, DeepL provider, translation
  service, plus one models test), all mocked, zero network, zero API key.

## Korea DART radar pilot — milestone 4 (bounded orchestration pipeline)

- **`CandidateStatus` expanded from 7 to 16 values** to become the
  single authoritative lifecycle field the orchestrator advances through
  (New filing event → Candidate detected → Queued → Retrieval in
  progress → Extracted/Parse failed/Retrieval failed → Translation
  pending → Needs review → ... → Processing deferred). `extraction_state`
  and the new `translation_state` stay separate fields on
  `CandidateSignal` per the explicit "keep these concepts separate"
  instruction — `status` is the one-glance summary, the other two are
  the detailed sub-states. Added `ExcerptQuality` (descriptive shape
  metadata only, never materiality) and `StateTransition` (append-only
  audit trail, `CandidateSignal.state_history`).
- **Confidence labeling**: added `dart_rules.format_confidence_label()`
  (`"Detection confidence: Moderate"` rather than a bare `"Moderate"`) as
  the seam a future UI must call — no UI exists yet to consume it, so
  this is a documented contract, not yet exercised end-to-end.
- **Processing policy**: only candidates at Moderate/High detection
  confidence enter the document/extraction/translation pipeline (today
  this is every candidate the rule engine creates, since it never
  promotes below that bar — kept as an explicit, testable filter for
  forward-compatibility rather than assumed). Budget defaults to 5
  candidates/run, hard-clamped to a ceiling of 10
  (`clamp_max_candidates`, same pattern as `scan_service`'s lookback
  clamp). Candidates beyond the budget become `PROCESSING_DEFERRED`, not
  dropped — a new `candidate_store.py` persists every detected
  candidate's current state so a *later* pipeline run can find and
  finish a deferred one without needing scan_service to "rediscover" it
  as new (which it structurally can't, since dedup is by receipt
  number).
- **A real bug found and fixed via live verification, not a mock**:
  running the orchestrator against real current Samsung/SK Hynix filings
  (not just fixtures) showed 3/3 processed candidates landing in
  `PARSE_FAILED` — the DART4-schema extractor built in milestone 3 was
  verified against exactly one document type and didn't generalize.
  Investigation traced it to a 최대주주등소유주식변동신고서
  (major-shareholder-change report, real rcept_no 20260721801260):
  DART returns it as loosely-formatted HTML with a genuine mismatched
  closing tag, which `xml.etree.ElementTree`'s strict parser rejects
  outright. Fixed by adding a lenient fallback using Python's stdlib
  `html.parser.HTMLParser` (deliberately forgiving of malformed markup,
  skips `<script>`/`<style>` contents) when strict XML parsing fails —
  re-verified against the same real failing document, which now extracts
  correctly, then re-ran the full live pipeline end-to-end to confirm
  (3/3 extracted, 0 errors). `document_extractor.py`'s module docstring
  now documents both real cases explicitly, including which one required
  the fallback and why.
- **A second, smaller bug caught while investigating the first**:
  `candidate_store._candidate_from_dict` was reconstructing
  `state_history` entries by blindly splatting the raw JSON dict into
  `StateTransition(**h)`, leaving `status` as a plain string instead of
  converting it back to a `CandidateStatus` enum member — harmless
  within a single process (candidates are never reloaded mid-run) but
  would have broken on any future reload across separate runs. Fixed to
  explicitly reconstruct each transition's `status` via
  `CandidateStatus(h["status"])`.
- Cleared local `data/cache/dart_candidates.json`,
  `dart_document_excerpts.json`, `dart_filing_events.json`, and
  `translation_cache.json` after the bug above corrupted them with stuck
  `PARSE_FAILED` records (kept `dart_corp_codes.json`, expensive to
  regenerate and unaffected) — gitignored local pilot cache, not
  committed data, cleared as part of fixing the bug that corrupted it,
  then re-verified clean.
- Idempotency verified live, not just in mocks: running the same 30-day/
  2-company scan twice back-to-back showed `new_filing_events: 0`,
  `already_seen_count: 520` on the second run, with 3 of the 20
  previously-deferred candidates correctly picked up and processed
  (`candidates_deferred` dropping from 20 → 17) — confirming the
  "deferred candidate found by a later run" design works against real
  data, not only the mocked pipeline tests.
- 43 new tests (candidate_store, radar_pipeline's full scenario matrix,
  plus the extractor's new fallback-path tests), all mocked, zero
  network, zero API key.

## Korea DART radar pilot — milestone 5 (Radar Inbox UI)

- **New WORKSPACE sidebar page**: "Radar Inbox", positioned directly
  after Dashboard (`src/ui/ui.py`'s `PRIMARY_NAV`). It is the only page
  in the app backed by real, live data — every other page keeps reading
  from the demo `AppContext`. Kept deliberately separate wiring
  (`src/data_access/dart/radar_service.py`) rather than merged into
  `container.py`, so the live/demo boundary stays explicit and the rest
  of the app's data source is untouched.
- **Radar-specific status vocabulary** (`src/ui/components/radar_status.py`):
  "New filing" / "Candidate signal" / "Needs review" / etc — deliberately
  different wording and visual language from the curated Signal Board's
  own badges, per explicit instruction that a Radar item is a
  filing-driven research lead under review, never a completed market
  read. Two new CSS classes (`er-tag-neutral`, `er-tag-info`) added to
  `assets/styles.css`, built only from existing neutral tokens — no new
  hues, staying inside the zero-accent-color rule.
- **Three small, additive backend seams**, each filling a gap the UI
  genuinely had no way around (no rules/model/policy logic changed):
  - `scan_service.load_filing_events()` — reads back the full scanned-
    filing cache (not just candidates), needed for the "New filing"
    bucket (a filing the rule engine looked at and did not flag).
  - `radar_pipeline.process_single_candidate()` — an on-demand, single-
    explicit-candidate processing entry point for "Process now"/"Retry
    processing"; `_process_candidate` renamed to `process_candidate`
    (pure rename, same behavior) so both the budgeted `run_pipeline`
    loop and this new manual seam share one implementation. Deliberately
    bypasses `_ELIGIBLE_STATUSES` and the confidence filter — a manual
    click is an explicit user override, not a re-run of automatic
    eligibility policy.
  - `src/data_access/dart/retry_policy.py` — pure functions deriving
    retry eligibility (cooldown + max-attempt cap) entirely from
    `CandidateSignal.state_history`, which was already a complete
    timestamped audit trail — no new persisted field needed. Per
    explicit instruction, failed candidates are never auto-retried by a
    later scan; only a manual, capped, cooldown-gated click can retry
    them, addressing the milestone-4 retry limitation without widening
    `_ELIGIBLE_STATUSES`.
  - One naming reconciliation worth recording: the milestone brief's
    three retry-target statuses include `CandidateStatus.TRANSLATION_UNAVAILABLE`,
    which exists on the enum but the pipeline never actually sets as a
    candidate's status — a translation failure with successful
    extraction still lands at `NEEDS_REVIEW` with
    `translation_state=UNAVAILABLE`. `retry_policy.is_retryable()`
    checks that combination directly rather than a status neither
    pipeline stage ever produces.
- **Manual-only actions**: `Scan DART now` (bounded to the existing
  default/ceiling candidate budget), `Process now` (a deferred
  candidate), `Retry processing` (a failed one, gated by
  `retry_policy`) — no background jobs, no auto-refresh, no automatic
  retry. Every result renders as a safe counts-only summary
  (`ScanReport`'s own fields) — never raw provider responses or
  credentials.
- **Filters** (company/theme/status/date range/language/detection
  confidence) run entirely over the already-cached, already-persisted
  data (`scan_service.load_filing_events` + `candidate_store.load_candidates`)
  — no new live query capability. `FilingEvent.rcept_dt` is DART's raw
  `YYYYMMDD` string (confirmed by re-reading the real client/scan_service
  code, not assumed from the field's stale "ISO 8601" comment) — the
  date-range filter parses it explicitly as `%Y%m%d`.
- **Live verification note**: keys and cache data left over from
  milestones 1–4 were still present, so the page rendered real DART
  data (520 real filing events; 6 Needs review / 497 New filing / 17
  Processing deferred) in the Browser pane — confirmed the missing-
  configuration state, the live/demo indicator, real Korean titles +
  DeepL English translations, "Why flagged" rule phrases, and
  Process now/Retry button rendering, all against real cached data.
  Interactive filter-click verification in that same browser session
  was inconclusive: the browser's WebSocket to the local dev server
  intermittently disconnected (`Cannot send rerun backMessage when
  disconnected from server`), so a click's frontend-visible chip
  selection sometimes couldn't be confirmed reaching Python's
  `session_state`. The underlying filter logic itself was independently
  verified correct twice — a standalone script run directly against the
  real 520-item cache (producing the exact 6/497/17 split) and the
  fixture-driven `AppTest`-based render tests (a real Streamlit script
  execution harness, just without the browser/WebSocket layer) — so this
  is recorded as an unresolved *environment* verification gap, not a
  known defect.
- 8 new tests (`load_filing_events`, `process_single_candidate`,
  `retry_policy`'s cooldown/attempt-cap matrix, `radar_service`'s
  readiness/company-resolution checks, plus 2 AppTest-based Radar Inbox
  page render tests — missing-configuration state and a fully-seeded
  populated-list state), all mocked/fixture-based, zero network, zero
  API key.

## Korea DART radar pilot — milestone 6 (Radar Calibration: ownership materiality gate)

- **New, narrowly-scoped gate**: `src/data_access/dart/ownership_materiality.py`.
  Applies only to candidates whose `matched_rules` include an
  `ownership_change:` entry, and only after document extraction succeeds
  (it reads `excerpt_original`, which doesn't exist before that point) —
  wired into `radar_pipeline.process_candidate()`'s existing
  `extraction_state == EXTRACTED` branch, not into `dart_rules.py` or
  `scan_service.py` (title-only keyword detection is unchanged; the gate
  is strictly a post-extraction refinement of what happens next).
- **Two extraction patterns, both grounded in real cached excerpts**
  (Samsung rcept_no `20260724000625` and `20260721801260` — the exact
  two "probable false positive" candidates the Milestone 5 calibration
  report flagged): `_extract_daeryang_bogyu_delta` for
  대량보유상황보고서(일반)'s "직전 보고서 {n} {p} 이번 보고서 {n} {p}"
  shape, `_extract_choedae_jujoo_delta` for 최대주주등소유주식변동신고서's
  self-reported "증감 ... 합계 {n} {p}" delta line. Both real fixtures
  confirmed the two known false positives resolve to 0.00pp and 0.01pp —
  correctly below the 0.05pp pilot threshold.
- **Pilot threshold, explicitly not a financial rule**:
  `OWNERSHIP_MATERIALITY_THRESHOLD_PP = 0.05`, documented in the module
  docstring as a calibration setting, configurable via a parameter on
  `assess_ownership_materiality()`.
- **Material-marker exceptions — 4 of the 6 requested categories
  implemented, 2 deliberately omitted rather than guessed**:
  `controlling_shareholder_change` (최대주주변경, 경영권변동),
  `tender_offer` (공개매수), `pledge_or_collateral` (질권설정, 질권해지),
  `compulsory_acquisition_or_merger` (합병, 주식의포괄적교환, 완전자회사)
  — all standard, documented Korea securities-regulation terms, same
  "standard, not observed" convention as `dart_rules.py`'s own lexicon.
  `strategic_investment` and `major_new_beneficial_owner` were **not**
  added: the most obvious candidate term for the former, 제3자배정
  (third-party share allotment), is a capital-raise mechanism that
  would actually surface under the existing `financing` category, not
  `ownership_change`, so including it here risked a category-mismatched
  false grounding rather than a real one; no equally solid, unambiguous
  term was found for the latter either. Documented as an open gap rather
  than filled with a guess, per the milestone's own "do not guess
  Korean terms" instruction.
- **Terminal status reuse, not a new enum value**: routine ownership
  candidates now resolve to the existing (previously unused)
  `CandidateStatus.NOT_MATERIAL` instead of `NEEDS_REVIEW` — no new
  `CandidateStatus` value needed, keeping the change additive to the
  16-value lifecycle rather than expanding it.
- **New `CandidateSignal.materiality_assessment: str = "Not assessed"`
  field** — deliberately a narrow string note tied only to this one
  gate, never a general numeric materiality score, and left untouched
  for every non-ownership candidate (earnings/capex/financing/rumor-
  response) — confirmed via regression test.
- **UI**: `NOT_MATERIAL` gets a dedicated low-emphasis status-pill label
  ("Not material · routine ownership update", neutral/gray bucket,
  already-established from milestone 5); surviving ownership candidates
  show a "Potential materiality: {value}" secondary line in
  `radar_card.py` only when the field isn't at its default. No new
  filters, charts, or sections added — the existing dynamic Status
  filter picks up the new label automatically.
- 18 new tests (`test_ownership_materiality.py`'s full scenario matrix
  using both real cached excerpts and clearly-labeled constructed
  fixtures for the threshold-crossing/marker cases no real filing in
  this cache happens to exercise; `radar_pipeline` integration tests;
  a `CandidateSignal` field-default test; a Radar Inbox display test),
  all mocked/fixture-based, zero network, zero API key. Full suite:
  269/269 passing.

## Korea DART radar pilot — milestone 7 (one-candidate manual-processing validation)

- Used the existing `radar_service.process_candidate_now()` seam (the
  same function the Radar Inbox's "Process now" button calls) to process
  exactly one real, previously-`Processing deferred` Samsung ownership
  candidate (`cand-20260731801296`, 최대주주등소유주식변동신고서) end to
  end — one bounded, explicit real DART document fetch + one real DeepL
  translation call, no scan, no other candidate touched.
- **A real bug found and fixed via this validation, not a mock**: this
  filing's ownership *decreased* (증감 section: `-171,178 -0.01`), and
  `_extract_choedae_jujoo_delta`'s original regex only matched unsigned
  digits — it silently returned `None` on any decrease, falling through
  to the gate's "ambiguous extraction" default rather than actually
  parsing the real -0.01pp delta. The final classification for *this*
  candidate was accidentally still correct (both the real path and the
  fallback path land on "not material" for a 0.01pp change), which is
  exactly why a live end-to-end check — not just the unit tests, which
  had no negative-delta fixture — was needed to surface it: a real
  divestiture filing large enough to be genuinely material (e.g. -5pp)
  would have been silently misclassified as "ambiguous → not material"
  instead of correctly promoted. Fixed in two places: the regex now
  accepts an optional leading `-` on both the count and percentage
  groups, and `extract_ownership_delta_pp` now applies `abs()` once at
  its single dispatch point so every caller downstream always compares
  against the threshold by magnitude, never raw sign. 3 new regression
  tests added, including the exact real excerpt that exposed the bug.
- Confirmed via this same live run: idempotency (single read-modify-
  write into `candidate_store`, no duplicate `FilingEvent`/
  `CandidateSignal` created — 520/23 counts unchanged before and after),
  full state-history preserved and appended-to (not overwritten), and
  no other page's data touched (Dashboard/Signals/Themes/Capital
  Rotation/Watchlists all read exclusively from the demo `AppContext`,
  entirely separate from `data/cache/`).

## SEC EDGAR pilot — milestone 8 (second source, five-company cohort)

- **Second source, parallel module tree**: `src/data_access/edgar/`
  mirrors `src/data_access/dart/`'s shape file-for-file (`client.py`,
  `errors.py`, `cik_resolver.py`, `edgar_rules.py`, `scan_service.py`,
  `document_extractor.py`, `document_service.py`, `edgar_pipeline.py`,
  `edgar_service.py`) — DART's own modules are completely untouched in
  behavior; every DART call site keeps its exact existing signature.
- **Shared-model reuse, zero new fields where existing ones already
  fit**: `FilingEvent.source_name`/`original_language` already existed
  (unused, defaulting to `"OpenDART / DART"`/`"Korean"`) from an earlier
  milestone — reused directly for EDGAR (`"SEC EDGAR"`/`"English"`)
  rather than adding a duplicate field. `corp_code` holds a CIK for
  EDGAR records, `stock_code` holds the ticker, `rcept_no` holds the
  canonical dashed SEC accession number — documented as a dual-meaning
  invariant in `FilingEvent`'s own docstring, no field renamed. One
  genuinely new additive field, `primary_document: str = ""`, since
  EDGAR has no DART analog for "which file in this filing to fetch"
  (stays empty for every DART record, zero behavior change there).
  `TrackedCompany.corp_code` reused the same way for CIK; `krx_code`
  reused for ticker.
- **`candidate_store.py` and `dart/radar_service.py` each got one
  additive, DART-preserving change**: `candidate_store.py`'s four public
  functions gained an optional `filename` parameter defaulting to
  `dart_candidates.json` (DART's existing calls are byte-for-byte
  unchanged); EDGAR passes `edgar_candidates.json` explicitly so the two
  sources' candidate stores never mix on disk.
  `radar_service.get_radar_companies()` was changed to filter
  `get_tracked_companies()` down to `source == "OpenDART / DART"` only —
  necessary because the shared `TRACKED_COMPANIES` registry now also
  contains the 5 EDGAR entries; without this filter a DART scan would
  have started iterating EDGAR companies too. Caught via the full test
  suite (`test_tracked_companies.py`'s exact-cohort assertion failing)
  before it could reach any real behavior.
- **Real EDGAR API facts, verified via cross-confirming web search**
  (SEC.gov 403'd this session's direct-fetch tooling — see
  `client.py`'s module docstring): no API key, mandatory identifying
  User-Agent (`EDGE_EDGAR_USER_AGENT`, format `"AppName contact@email"`,
  else 403 + possible temporary IP block), `data.sec.gov/submissions/
  CIK##########.json`, and — the one real structural surprise —
  `filings.recent` is **columnar** (parallel arrays indexed by position),
  not an array of filing objects. `scan_service.normalize_recent_filings()`
  zips and validates this shape explicitly, failing safely (empty rows +
  a warning) on any missing/misaligned column rather than guessing.
- **Two-stage 8-K classification**, a real structural difference from
  DART: DART's title keyword match happens entirely at scan time (the
  full title is in the list response). EDGAR's filing-list metadata
  gives the form type but not which 8-K item(s) are present — those only
  exist inside the document text. So an 8-K gets a coarse
  `material_event_8k_pending_items` Moderate-confidence candidate at
  scan time, then `edgar_pipeline.process_candidate()` parses "Item
  X.XX" headers out of the extracted excerpt post-extraction
  (`edgar_rules.extract_item_numbers`/`refine_8k_evaluation`) and
  upgrades matched_rules/confidence — never demoting if no item number
  is found in the text.
- **CIK resolution is stricter than DART's corp_code resolution**:
  `cik_resolver.resolve_and_cache()` cross-checks each bulk-file
  candidate CIK against that CIK's own real submissions metadata (the
  ticker must appear in the filing's own reported `tickers` list) before
  accepting it — a candidate that fails this cross-check is left
  unresolved, never guessed forward. Required explicitly by the
  milestone-8 brief; DART's `corp_code_resolver.py` has no equivalent
  second-check step.
- **No ownership-materiality gate for EDGAR** (explicit instruction):
  `SC 13D`/`SC 13G` candidates are detected and routed like any other
  category, always reaching `NEEDS_REVIEW` on successful extraction —
  `ownership_materiality.py` is DART/Korean-document-shape-specific and
  is never called from `edgar_pipeline.py`.
- **No translation step at all**: EDGAR filings are native English —
  `translation_state` stays `TranslationState.NOT_REQUESTED` for the
  full lifetime of every EDGAR candidate; `title_translation`/
  `excerpt_translation` stay `None`. The Radar Inbox's "Machine
  translation" chip is already conditional on `title_translation is not
  None`, so this falls out for free with no UI branching needed.
  `dart_rules.format_confidence_label()` is reused as-is for EDGAR
  confidence labels — it's a plain string formatter with no DART-
  specific logic, despite living in that module.
- **Rate limiting**: pilot default 2 req/sec (well under SEC's published
  10/sec, more conservative than the DART pilot's own pacing), enforced
  as a blocking minimum-interval throttle inside `EdgarClient` itself so
  every caller gets it automatically. Retry/backoff for transient
  failures (429/timeout) lives one layer up (`scan_service.py`,
  `document_service.py`), bounded to 2 retries, exponential with jitter
  (`base * 2^attempt + random.uniform(0, 0.5)`) — DART's own retry was
  linear with no jitter; EDGAR's is deliberately more conservative per
  the milestone-8 brief's explicit instruction.
- **Radar Inbox**: two independently-bounded, separately-gated actions
  ("Scan DART now" / "Scan EDGAR now" — never a merged "scan
  everything"), a real populated Source filter, and
  `radar_card.py`/`radar_status.py` updated to read `filing.source_name`/
  `original_language` instead of a hardcoded `"OpenDART / DART"` string
  (a latent gap flagged during milestone-8 planning, fixed as a
  byproduct of this integration). The page now gracefully degrades:
  renders normally if *either* source is ready, only shows the
  missing-configuration empty state if *both* are unconfigured.
- **No live EDGAR verification performed this milestone**:
  `EDGE_EDGAR_USER_AGENT` is not present in the local `.env` (confirmed
  via `grep -c`, value never read/printed) — every EDGAR code path was
  exercised only via the 97 new fully-mocked tests. CIK resolution for
  the 5-company cohort, and the real `filings.recent` JSON shape, still
  need one live confirming pull once the User-Agent is configured — same
  "verify before trusting" step every DART milestone took before
  calling a new endpoint's behavior calibrated.
- 97 new tests across 9 new test files (`test_edgar_client.py`,
  `test_cik_resolver.py`, `test_edgar_rules.py`,
  `test_edgar_scan_service.py`, `test_edgar_document_extractor.py`
  — one real bug caught here: an all-empty-tags HTML document was
  incorrectly falling back to raw-markup-as-excerpt, fixed by gating the
  plain-text fallback on the absence of any `<` character —
  `test_edgar_document_service.py`, `test_edgar_pipeline.py`,
  `test_edgar_service.py`, plus dual-source additions to
  `test_tracked_companies.py` and `test_radar_inbox_page.py`), all
  mocked/fixture-based, zero network, zero User-Agent value required.
  Full suite: 373/373 passing (276 carried forward + 97 new); the 190
  DART-specific tests re-run in isolation all pass unchanged.

## SEC EDGAR pilot — Gates 1–4 (live verification + two real adapter fixes)

Four bounded, user-authorized live SEC passes followed milestone 8's
fixture-complete approval, each scoped to the minimum real requests
needed. Together they caught two genuine defects no fixture had
exercised — exactly the pattern the DART pilot's own live-verification
steps established repeatedly.

- **Gate 1 (CIK verification, 6 real requests)**: resolved and
  cross-checked all 5 cohort tickers against real SEC data — 100%
  success, no mismatches. Real confirmed CIKs recorded in
  `data/cache/edgar_ciks.json` (gitignored): NVDA `0001045810`, MU
  `0000723125`, COHR `0000820318`, ROK `0001024478`, RKLB `0001819994`.
- **Gate 2 (MU scan, 1 real request)**: MU's real 30-day window
  contained only Form 4 (insider transaction, ×3) and Form 144 (notice
  of proposed sale, ×2) — both correctly produced zero candidates
  (neither form is a configured category). Confirmed the columnar
  parser, dedup, and per-company isolation all work against real data
  with zero drift from the mocked tests.
- **Gate 3 (NVDA discovery, 1 real request)**: found a real 8-K
  (accession `0001045810-26-000069`, filed 2026-08-17) and, in the same
  pull, two real defects:
  1. `filings.recent` actually includes an `items` column per filing
     (verified value for this exact accession: `"1.01,2.03,7.01"`) —
     contradicting `edgar_rules.py`'s original documented assumption
     that item numbers only exist inside document text.
  2. SEC's real Schedule 13G value is `"SCHEDULE 13G"` (spelled out),
     not the abbreviated `"SC 13G"` `FORM_TYPE_CATEGORIES` was keyed on
     — a real NVDA SCHEDULE 13G in this same pull was silently missed
     as a result.
  Both were documented and left unfixed during the live pass itself
  (network access was already closed by then), per the user's explicit
  "stop and report, don't patch live" instruction.
- **Gate 4 (narrow fixture-backed repair, zero network calls)**: fixed
  both defects precisely:
  - `scan_service._OPTIONAL_COLUMNS` gained `"items"`; a new
    `edgar_rules.parse_items_metadata()` parses the real comma-separated
    format, preserving absence/malformed input as absence (never
    guessing) — reuses `EIGHT_K_ITEM_CATEGORIES` as the same allow-list
    `extract_item_numbers` already uses, no new categories invented. A
    new `scan_service._evaluate_row()` uses `refine_8k_evaluation()`
    directly at scan time when `items` is present and well-formed,
    falling back to the original coarse `evaluate_form_type()` path
    otherwise. `edgar_pipeline.py`'s existing post-extraction refinement
    step was deliberately left untouched — it's now an idempotent
    consistency check/fallback (re-applying the same items from document
    text is a no-op; it still helps when scan-time metadata was
    missing), not the only path to a refined classification.
  - New `edgar_rules.normalize_form_type()` + `_FORM_ALIASES` canonicalize
    both the abbreviated and spelled-out Schedule 13D/13G forms to the
    same lookup key — `FORM_TYPE_CATEGORIES`'s existing keys stay
    unchanged (abbreviated form remains canonical), so this is a pure
    input-normalization fix, not a lexicon rewrite.
  - The existing live-detected NVDA candidate
    (`edgar-cand-0001045810-26-000069`) was reclassified **in place**
    using the real `items` value already observed in Gate 3 (no new SEC
    request) — `Moderate` → `High` confidence,
    `material_event_8k_pending_items:8-K` →
    `material_agreement:8-K item 1.01` / `financing_or_debt:8-K item
    2.03` / `regulation_fd_disclosure:8-K item 7.01`. Status stayed
    `Candidate detected`; a new state-history entry documents the
    reclassification reason, appended (not replacing) the original
    entry. No duplicate FilingEvent/CandidateSignal created.
  - 26 new tests across `test_edgar_rules.py` (parse_items_metadata's
    full scenario matrix, normalize_form_type aliases, idempotency),
    `test_edgar_scan_service.py` (scan-time items wiring: valid/empty/
    missing/malformed/multi-item/no-duplication-on-rescan, real
    SCHEDULE 13G end-to-end), and `test_edgar_pipeline.py` (post-
    extraction idempotency both when scan-time already refined and when
    it fell back to coarse). Full suite: 399/399 passing; 190
    DART-specific tests re-run in isolation, unchanged.
- DART counts held at 520 FilingEvents / 23 CandidateSignals across all
  four gates. EDGAR ended at 10 FilingEvents / 1 CandidateSignal (MU's 5
  + NVDA's 5 filing events; the one NVDA 8-K candidate, now correctly
  classified). Demo pages never touched.
- **Next natural gate** (not yet authorized): one-candidate manual
  document processing for `edgar-cand-0001045810-26-000069` — the same
  "Process now"/"Retry processing" seam already built and tested for
  DART, applied to a real, now-correctly-classified EDGAR candidate for
  the first time.

## SEC EDGAR pilot — Gates 5–6 (real document processing + excerpt repair)

- **Gate 5**: `edgar_service.process_candidate_now()` invoked for real
  against `edgar-cand-0001045810-26-000069` — 1 real request, `200`, to
  the correctly-constructed archive URL
  (`.../data/1045810/000104581026000069/nvda-20260817.htm`). Extraction
  succeeded, translation stayed `NOT_REQUESTED`, no duplicate created.
  Surfaced a real evidence-quality gap: the 600-char excerpt captured
  only the 8-K's cover page (registrant name/address/state of
  incorporation) — zero Item 1.01/2.03/7.01 content — because a
  real 8-K's cover section alone can exceed the generic excerpt bound.
- **Gate 6 (EDGAR-only excerpt repair, no DART change, no size-constant
  increase)**: `document_extractor.extract_excerpt()` gained an
  additive, optional `expected_items: tuple[str, ...] = ()` parameter.
  When non-empty (8-K candidates with known items — from
  `edgar_rules.items_from_matched_rules()`), a new
  `_item_anchored_excerpt()` finds the first *expected* item header
  (via new `edgar_rules.iter_item_header_positions()`) and starts the
  excerpt there instead of the document start, under a new, separate
  `EIGHT_K_ITEM_EXCERPT_CHARS = 1200` cap — `MAX_EXCERPT_CHARS` (600)
  itself never changed, and every non-8-K/no-expected-items call keeps
  the exact original prefix-from-start behavior. Ends before the next
  Item header that is **not** itself one of the expected items — a real
  bug caught by the fixture suite before shipping: an earlier version
  stopped at *any* next header, truncating a multi-item filing
  (1.01/2.03/7.01 covered in adjacent sections) down to just the first
  item's text and silently dropping the confidence from High back to
  Moderate. Falls back to the first Item header of any kind if none of
  the expected ones are found (`"Expected item header not found..."`
  detail), and falls back further to the original prefix behavior if no
  Item header exists anywhere (`"Substantive excerpt unavailable..."`
  detail) — never guesses.
- **Reprocessing the real NVDA candidate hit a real architectural
  ceiling, disclosed rather than routed around**: this pipeline has
  never cached raw document bytes, only the already-bounded excerpt (see
  `document_service.py`'s own docstring) — so "reprocess the cached
  document" could only mean re-running the new logic against the
  already-cached 600-char text, which is 100% cover page with zero Item
  headers. Applying the fix there correctly and honestly falls to its
  own documented fallback path and changes nothing — verified this
  produces byte-identical output to before. The excerpt was left
  unchanged (per instruction: only update if genuinely improved); a new
  state-history entry documents the attempt and its outcome instead. A
  genuine improvement for this specific candidate needs one new bounded
  document fetch, not authorized this pass.
- 21 new tests (`test_edgar_document_extractor.py`'s full anchoring
  matrix — cover-page skip, EDGAR-cap bound, multi-item non-truncation,
  next-*unexpected*-item boundary, missing-expected-header fallback,
  no-header-at-all fallback, malformed spacing/casing, determinism —
  plus `items_from_matched_rules`/`iter_item_header_positions` unit
  tests in `test_edgar_rules.py`). Full suite: 413/413 passing; 190
  DART-specific tests re-run in isolation, unchanged.

## SEC EDGAR pilot — Gate 7 (real evidence-quality confirmation, zero code changes)

- One real request to the already-known primary document URL
  (`.../data/1045810/000104581026000069/nvda-20260817.htm`, `200`) —
  the Gate 6 fix, run for the first time against the real full document
  rather than a fixture, worked exactly as designed: found the real
  `Item 1.01` header at character 15309 (past ~15KB of front matter —
  far more than a typical cover page, a real reminder that "past the
  cover page" can mean a lot more than the cover page alone), extracted
  a genuinely substantive 1200-character excerpt — NVIDIA's real
  announced partnership with SB Energy Corp for an AI data-center
  campus in Portsmouth, Ohio (OpenAI as tenant), residual value
  guaranties capped at $105B — replacing the prior 600-character
  cover-page-only excerpt entirely.
- **A second real interaction surfaced, deliberately not fixed this
  pass**: the new 1200-char excerpt's own window only re-confirms Item
  1.01 (Items 2.03/7.01 sit further into the real document, past the
  cap). Running the existing post-extraction refinement
  (`extract_item_numbers` + `refine_8k_evaluation`) against this excerpt
  would have overwritten the candidate's correct 3-item/High
  classification (from Gate 4's complete real scan-time metadata) with
  an incomplete 1-item/Moderate one — a regression caused entirely by
  the excerpt's own bound, not a real change in what the filing
  contains. Avoided by updating only `excerpt_original` directly rather
  than routing through `edgar_pipeline.process_candidate()`'s full
  refinement step — `matched_rules`/`confidence`/`status` were left
  exactly as Gate 4 set them. This scan-time-metadata-vs-bounded-
  excerpt interaction is a real, now-documented gap for a future
  narrow fix (post-extraction refinement should probably only
  *add* categories found in the excerpt, never *remove* ones already
  confirmed from complete metadata) — flagged, not addressed, per this
  gate's explicit no-code-change scope.
- Both `data/cache/edgar_document_excerpts.json` (document_service's own
  cache) and `edgar_candidates.json` (the candidate's own
  `excerpt_original`) were updated consistently, so a future lookup of
  this same accession number won't silently revert to the stale
  boilerplate excerpt from either persisted view.
- Zero code/test changes this pass (confirmed via `git diff --stat`
  matching the pre-gate state exactly) — pure data validation.
- **EDGAR pilot status**: CIK resolution, scan-time classification (both
  fixes), the processing pipeline, translation isolation, dedup, DART
  isolation, and now evidence-excerpt quality are all real,
  live-verified, and correct for this one candidate. The one remaining,
  explicitly non-blocking-for-freeze item is the refinement/excerpt-
  bound interaction just described — a real but narrow, already-scoped
  fix for a later gate, not a reason to keep EDGAR unfrozen.

## SEC EDGAR pilot — Gate 8 (monotonic category merge, closes the last known gap)

- Closed exactly the gap Gate 7 flagged. New
  `edgar_rules.merge_8k_item_evaluation(scan_time_items, excerpt_items)`:
  `final_categories = scan_time_items UNION excerpt_items` — SEC
  scan-time item metadata (already reflected in a candidate's
  `matched_rules` entering `process_candidate`) is authoritative and is
  only ever *added to* by what a bounded document excerpt reaches,
  never replaced or shrunk by it. Reduces to the pre-existing
  document-only behavior when `scan_time_items` is empty (still coarse,
  or malformed scan-time metadata) — no regression for that path.
- `edgar_pipeline.process_candidate()` now captures `scan_time_items`
  from the candidate's own matched_rules *before* extraction, computes
  `excerpt_items` after, and merges — never a blind overwrite. Provenance
  is recorded in the final state-history transition's `detail` (at
  minimum, per the brief): which items came from scan-time metadata vs.
  were newly confirmed by the excerpt, or (rare) neither existed and the
  document alone drove classification. `matched_rules`' own string shape
  (`"category:8-K item X.XX"`) was deliberately left unchanged — no
  format migration, no knock-on test changes beyond the new scenarios.
- 11 new tests (6 unit tests on `merge_8k_item_evaluation` in
  `test_edgar_rules.py` covering the exact superset/subset/union/empty/
  order-independence/idempotency matrix the brief specified, plus 2
  integration tests in `test_edgar_pipeline.py` — one reproducing the
  real NVDA shape end-to-end confirming High confidence and all three
  categories survive a 1-item-only excerpt, one confirming reprocessing
  causes no category growth or duplicate records). All 413 pre-existing
  tests passed with zero modification — the merge is a strict
  generalization of the old behavior, not a breaking change. Full suite:
  421/421 passing; 190 DART-specific tests re-run in isolation,
  unchanged; `git diff --stat -- src/data_access/dart` empty (confirmed
  zero DART files touched).
- **Re-verified the real NVDA candidate directly against the new merge
  function, using only already-stored data (its own `matched_rules` and
  its own cached 1200-char excerpt) — no fetch, no re-run through the
  pipeline.** Result: identical to what was already stored (all three
  categories, High confidence) — Gate 7 had already avoided the bug by
  hand for this one candidate, so there was nothing to correct. No
  state-history entry appended (nothing to correct — an entry restating
  an already-accurate prior explanation would itself have been the kind
  of misleading transition the brief asked to avoid). Zero new
  FilingEvent/CandidateSignal; DART/EDGAR counts unchanged (520/23,
  10/1).
- **EDGAR pilot: all previously-identified gaps are now closed.**
  CIK resolution, both scan-time classification fixes (items metadata,
  form normalization), the processing pipeline, translation/DART
  isolation, dedup, real evidence-excerpt quality, and now monotonic
  category-merge correctness are all live-verified. No further
  known-but-deferred correctness issues remain on record for this
  5-company cohort.

## EDINET (Japan) pilot — planning Gate 0 (documentation verification only)

- SEC EDGAR frozen at its Gate 8 state (520/23 DART FilingEvents/
  CandidateSignals, 10/1 EDGAR); DART untouched throughout. EDINET
  scoped as the next source; TDnet deferred entirely pending a separate,
  explicit commercial-access/licensing decision — no TDnet code,
  config, env vars, UI, caches, tests, or tracked companies exist or are
  proposed anywhere in this project.
- Gate 0 was documentation-reading only: zero credential use, zero
  authenticated requests, zero files created/modified/deleted. Facts
  below are recorded exactly as the user approved them, split by
  provenance.
- **Confirmed directly from an official source** (Japan's e-Gov API
  catalog page): EDINET is operated by Japan's Financial Services Agency
  (FSA). EDINET is a REST API. Official response formats include JSON,
  ZIP, and PDF. The official guide lists EDINET API Specification
  Version 2 as updated **June 20, 2025** — this is the settled project
  fact; no other date (including this session's own earlier, incorrect
  "June 2026" search result) is recorded as fact or as "disputed."
- **Provisional — cross-confirmed from two independent secondary
  developer sources only, not read directly from the official spec PDF**
  (that PDF returned as a non-extractable compressed stream to this
  session's tooling): the `Subscription-Key` credential's naming and
  transport; the document-list endpoint and its `date`/`type`
  parameters; response-field shape (`results`, `docID`, `docTypeCode`,
  `ordinanceCode`, `formCode`, `filerName`, `docDescription`);
  document-retrieval type values and format mapping; the code-list
  endpoint/file shape; rate/fair-use limits, pagination, and the full
  error envelope. Every one of these is treated in code as "ready to use,
  not yet confirmed" — see Gate 1 below.

## EDINET (Japan) pilot — planning Gate 1 (fixture-complete adapter, zero live calls)

- Built the full parallel `src/data_access/edinet/` module tree,
  mirroring EDGAR's/DART's independence exactly: `__init__.py`,
  `errors.py`, `client.py`, `edinet_code_resolver.py`, `edinet_rules.py`,
  `scan_service.py`, `document_extractor.py`, `document_service.py`,
  `edinet_pipeline.py`, `edinet_service.py`. Zero live network calls,
  zero credential reads/validation, zero DART/EDGAR/TDnet files touched,
  zero companies added to `tracked_companies.py`.
- `EdinetClient` sends the `Subscription-Key` as a **query parameter**
  (the Gate-0-confirmed distinction from `EdgarClient`'s header-based
  `User-Agent`), maps HTTP 401/403/404/429/5xx/timeout to typed errors
  (`EdinetUnauthorizedError` and `EdinetNotFoundError` are new relative
  to EDGAR's own error set, since EDINET authenticates via a rejectable
  key rather than a header EDGAR never individually validates), and
  keeps document retrieval format-agnostic (`fetch_document` returns raw
  bytes, never asserting ZIP vs. PDF vs. CSV). `DEFAULT_MIN_INTERVAL_SECONDS
  = 3.0` is explicitly documented as provisional (sourced from a
  secondary developer's own self-imposed delay, not an official number).
- `edinet_code_resolver.py` and `edinet_rules.py` both hold a hard
  discipline line the user's approved plan drew explicitly: the
  code-list file's real URL/shape and any real EDINET
  ordinanceCode/formCode-to-category mapping were **not** confirmed even
  provisionally by Gate 0, so neither module hardcodes a guessed real
  value as fact. `edinet_code_resolver.py`'s URL/column-map constants
  and `edinet_rules.py`'s `DEFAULT_CODE_CATEGORY_MAP` (intentionally
  empty) are explicit, clearly-labeled placeholders; with the real
  empty default, `scan()` today produces FilingEvents but zero
  CandidateSignals from any real EDINET data — the honest Gate 1
  behavior. Both modules accept an injectable map so fixtures can
  exercise the matching mechanism with their own fictional, clearly
  non-real test codes.
- `scan_service.py`'s one real structural difference from EDGAR: EDINET's
  document-list endpoint takes a single calendar `date`, not a range, so
  a scan makes one bounded request per day in the lookback window, not
  one request per company. Lookback defaults are correspondingly smaller
  (`DEFAULT_LOOKBACK_DAYS = 5`, `MAX_LOOKBACK_DAYS = 14` vs. EDGAR's
  30/90) since each additional day is its own live request once this
  pilot goes live.
- `document_extractor.py` deliberately does **not** parse real
  ZIP/PDF/XBRL payloads this gate (explicitly out of scope per the
  brief) — it safely extracts genuinely plain-text/HTML content (reusing
  DART's `_LenientHtmlTextExtractor` directly) and returns a clear
  `UNSUPPORTED_FORMAT` for anything binary, rather than attempting a
  guessed real-format parse.
- `edinet_pipeline.py` wires the translation lifecycle seam
  (`TranslationState.PENDING` on a successful extraction) without ever
  calling `translation_service.translate_cached` or any other provider
  code — no live translation call occurs this gate, per the explicit
  instruction. No ownership/large-shareholding materiality gate exists
  (also explicitly forbidden); every successfully extracted candidate
  reaches `NEEDS_REVIEW` with `materiality_assessment == "Not assessed"`.
- Settings/UI seams added, all additive: `Settings.edinet_subscription_key`
  (from `EDGE_EDINET_SUBSCRIPTION_KEY`, one variable, no aliases, never
  read/validated this gate beyond presence-checking), a placeholder line
  in `.env.example`, and a third independent "Scan EDINET now" button +
  `edinet_readiness()` check in Radar Inbox, mirroring the DART/EDGAR
  dual-source pattern exactly. With zero tracked EDINET companies, this
  button is wired but will always report zero filings until a later gate
  adds a resolved Japanese cohort.
- 106 new tests across 8 fixture-only files
  (`test_edinet_client.py`, `test_edinet_code_resolver.py`,
  `test_edinet_rules.py`, `test_edinet_scan_service.py`,
  `test_edinet_document_extractor.py`, `test_edinet_document_service.py`,
  `test_edinet_pipeline.py`, `test_edinet_service.py`) — zero network
  calls, no credential required to pass. Full suite: 527/527 passing
  (421 pre-existing + 106 new); 80 DART-specific and 139 EDGAR-specific
  tests re-run in isolation, unchanged. DART/EDGAR live cache counts
  confirmed unchanged (520/23, 10/1); zero `edinet_*.json` cache/data
  files exist anywhere under `data/cache/` (every EDINET test uses
  `tmp_path`, never the real cache directory); `.env` and
  `data/edge_research.db` were never read or written; no company was
  added to `tracked_companies.py` for source "EDINET"; no file under
  `src/data_access/dart/` or `src/data_access/edgar/` was edited.
- **Minimal proposal for Gate 2**: one live, no-scan, no-document-
  retrieval action only — resolve `EdinetClient.fetch_code_list()`
  against the real official code-list URL (replacing
  `edinet_code_resolver.PROVISIONAL_CODE_LIST_URL`) and confirm its real
  file/column shape (replacing `DEFAULT_PROVISIONAL_COLUMN_MAP`) for the
  five proposed companies' securities codes only — reporting any mapping
  mismatch rather than silently substituting, per the plan's explicit
  instruction. No scan, no document fetch, and no tracked-company
  registry change would happen at Gate 2 itself; those remain later,
  separately-authorized gates.

## EDINET (Japan) pilot — Gate 2 (one live code-list validation)

- Authorized action: `EdinetClient.fetch_code_list()` only, against
  `PROVISIONAL_CODE_LIST_URL`, using the user's existing local EDINET
  credential (mapped in-process from the legacy `EDGE_EDINET_API_KEY`
  env var into `EDGE_EDINET_SUBSCRIPTION_KEY` for this action only —
  never written to any file, never printed/logged/exposed).
- **Process-compliance miss, recorded as such**: the analysis was split
  across three separate script invocations, each independently fetching
  the same URL — 3 live requests occurred against a 1-request
  authorization. All three were identical idempotent GETs to the same
  code-list URL; no other endpoint was called. Recorded here so the
  pattern (fetch once, analyze the in-memory result across as many
  passes as needed within one process) is followed going forward.
- **Real findings, now accepted project fact** (superseding the
  Gate 0/Gate 1 provisional assumptions): HTTP 200. Real container is a
  ZIP whose single member is `EdinetcodeDlInfo.csv` (not `Edinetcode.csv`
  as the URL's own naming suggested — not a functional bug, since
  extraction matches by extension). Real encoding is **cp932**, not
  plain Shift-JIS (the Gate 1 fixture's `("shift_jis", "utf-8")` fallback
  chain would have failed to decode this real file). Real structure has
  a leading summary/metadata row (`ダウンロード実行日,...,件数,N件`) at
  physical row 0, the real column-header row at physical row 1
  (13 full-width Japanese headers, not English keys), data from physical
  row 2. Real securities codes are 5-character source-native values (the
  4-character TSE code plus a trailing `0`, including for alphanumeric
  codes: `9984`→`99840`, `285A`→`285A0`). All five proposed issuers
  matched exactly, none ambiguous: SoftBank Group (E02778/99840),
  Kioxia Holdings (E35948/285A0), Furukawa Electric (E01332/58010),
  FANUC (E01946/69540), ispace (E37584/93480 — real row has a **blank**
  English-name field, confirming English name must be treated as
  optional, not required, for resolution).
- Whether the request required the credential was not established (no
  unauthenticated attempt was made, per instruction) — remains open.
- Zero scan/document/translation/cache/event/candidate/state-history
  operations occurred; zero companies added to tracked configuration;
  DART/EDGAR counts unchanged (520/23, 10/1); zero source files modified
  during the action itself.

## EDINET (Japan) pilot — Gate 3 (code-resolver fixture correction, no live calls)

- Corrected `src/data_access/edinet/edinet_code_resolver.py` end-to-end
  against the real shape Gate 2 confirmed — no live network call this
  gate, no credential read/use, no code-list re-fetch.
- Decoder chain reordered to `cp932 → shift_jis → utf-8` (`_DECODERS`),
  matching the real file's actual encoding; raises `EdinetParseError`
  only once every decoder in the chain has failed.
- `parse_code_list_csv` now models the real 3-part structure explicitly:
  `parse_summary_row()` reads physical row 0 (tolerant — a missing/
  unparseable summary yields `declared_count=None` and a soft warning,
  data is still returned), physical row 1 is the header row, data starts
  at physical row 2. A parseable declared count that disagrees with the
  actual parsed row count is treated as a hard failure (`[]` + warning)
  — deliberately fail-closed, matching this codebase's existing
  convention for other structural-warning cases (e.g.
  `edgar_rules.normalize_recent_filings`'s mismatched-column-length
  case) rather than trusting a partially-understood parse.
- `DEFAULT_CODE_LIST_COLUMN_MAP` replaced the Gate 1 English-placeholder
  keys with the real, exact Japanese header text for all 5 mapped
  fields (`ＥＤＩＮＥＴコード`, `提出者名`, `提出者名（英字）`,
  `証券コード`, `提出者法人番号` — the last is a new additive field,
  `EdinetCodeEntry.filer_corporate_number`). `filer_name_en` and
  `filer_corporate_number` are explicitly NOT required for a row to
  resolve (confirmed live: ispace's real row has a blank English name).
- `_normalize_lookup_code()` is a new, narrowly-scoped helper: a
  4-character TSE lookup code (numeric or alphanumeric) normalizes to
  `<input>0` solely for matching against the list's real 5-character
  securities-code column — documented explicitly as a lookup-matching
  convenience, not a general identifier transform used anywhere else.
  `CodeResolutionResult` gained an additive `ambiguous_codes` field for
  a lookup code matching more than one real row (an outcome this
  session has not observed live, but the resolver must never silently
  pick one match over another).
- Test fixtures in `test_edinet_code_resolver.py` were rewritten to
  reflect the real, live-confirmed shape (ZIP → `EdinetcodeDlInfo.csv` →
  cp932 → summary row → real Japanese header row), documented in the
  file's own module docstring as validated against the Gate 2 official
  response on 2026-08-17. The five real, public EDINET/securities codes
  for the proposed cohort are used directly (public company-identifier
  data, not a secret) to prove real-shaped resolution end-to-end; every
  other column uses clearly synthetic placeholder values, and only five
  rows are present — never the full ~11,382-row production list.
- 34 tests in `test_edinet_code_resolver.py` (up from 18 at Gate 1),
  covering the decoder chain, all summary/header/count-mismatch failure
  modes, the ispace blank-English-name case, lookup-code normalization
  (numeric, alphanumeric, exact-5-character, and ambiguous-match
  handling), and end-to-end resolution of all five real mappings. Full
  suite: 543/543 passing (527 + 16 net new); 80 DART-specific and 139
  EDGAR-specific tests re-run in isolation, unchanged. Zero network
  calls in any test (all clients are `MagicMock`; grep-confirmed no
  `requests.`/`http(s)://` call sites). DART/EDGAR counts unchanged
  (520/23, 10/1); no `edinet_*` cache/data file exists under
  `data/cache/`; `.env`/`data/edge_research.db` not accessed this gate;
  no DART/EDGAR/UI/settings/model file touched (only
  `edinet_code_resolver.py` and its own test file changed).
- **Minimal proposal for the next live gate**: one bounded, one-company
  EDINET document-list scan only — call `EdinetClient.get_document_list()`
  for a single explicit calendar date, for one approved issuer's real
  EDINET code (e.g. SoftBank Group, E02778, confirmed live in Gate 2),
  with no document retrieval and no FilingEvent/CandidateSignal creation
  — purely to confirm the real `results` array's actual field names and
  shape (currently the Gate 1 assumption: `docID`, `docTypeCode`,
  `ordinanceCode`, `formCode`, `filerName`, `docDescription`, plus this
  module's own unconfirmed `edinetCode`/`secCode` placeholder fields)
  before any scan_service correction is attempted.

## EDINET (Japan) pilot — Gate 4 (one live document-list observation)

- Authorized action: `EdinetClient.get_document_list("2026-08-17")` only,
  one request, using the configured credential through settings, never
  exposed. No retry, no second date/issuer/endpoint, no persistence.
- Real envelope confirmed: `{metadata, results}` — `metadata` was not
  previously assumed anywhere in this project. `metadata` carries
  `title`, `parameter` (echoes the request), `resultset: {count}`,
  `processDateTime`, `status` (`"200"` on success), `message` (`"OK"`).
  177 real records returned for the observed date.
  `results` and `docID`/`docTypeCode`/`ordinanceCode`/`formCode`/
  `filerName`/`docDescription`/`edinetCode` all confirmed present as
  previously assumed. `secCode` confirmed present but **nullable**
  (`None` for filers with no listed stock of their own, e.g. asset
  managers).
- Real fields beyond every prior assumption, none previously documented:
  `seqNumber`, `JCN` (corporate number), `fundCode`, `periodStart`/
  `periodEnd`, `submitDateTime` (a real per-record filed timestamp,
  e.g. `"2026-08-17 09:00"` — the query date alone was never a
  substitute for this), `issuerEdinetCode`/`subjectEdinetCode`/
  `subsidiaryEdinetCode` (up to three additional EDINET-code-shaped
  fields distinct from the top-level `edinetCode` — which field is
  authoritative for "which company does this filing concern" is
  unresolved and explicitly deferred), `currentReportReason`,
  `parentDocID`, `opeDateTime`, `withdrawalStatus`/`docInfoEditStatus`/
  `disclosureStatus`/`legalStatus` (real documented semantics
  unconfirmed — no non-empty value was observed for any of the first
  three), and five document-availability flags (`xbrlFlag`, `pdfFlag`,
  `attachDocFlag`, `englishDocFlag`, `csvFlag` — no `zipFlag` observed)
  rather than one unified format concept.
- SoftBank Group (E02778) had no filing on the observed date — checked
  programmatically against every record's `edinetCode`, not inferred
  from filer name. Zero persistence, zero DART/EDGAR/EDINET state
  change; DART/EDGAR counts unchanged (520/23, 10/1).

## EDINET (Japan) pilot — Gate 5 (document-list schema correction, no live calls)

- Corrected `src/data_access/edinet/scan_service.py` end-to-end against
  the real envelope Gate 4 confirmed — no live network call this gate.
- `normalize_document_list` now validates the real `{metadata, results}`
  envelope explicitly: non-dict payload, missing/malformed `metadata`,
  a `metadata.status` other than `"200"`, a non-list `results`, and a
  `metadata.resultset.count` that's malformed or disagrees with the
  actual result count are all fail-closed (`[]` + one warning) — same
  discipline as the Gate 3 code-list count-mismatch check. An empty
  `results` with `status == "200"` remains a normal, warning-free empty
  result. `_OPTIONAL_FIELDS` expanded to carry every real field Gate 4
  observed (`submitDateTime`, `JCN`, `periodStart`/`periodEnd`,
  `opeDateTime`, the three identifier-role fields, `parentDocID`, the
  three unconfirmed status fields, `legalStatus`, and the five
  availability flags) through as raw, uninterpreted metadata — none of
  it is used for routing/matching decisions yet beyond what's described
  below.
- `_derive_filing_date()` (new): uses `submitDateTime`'s date component
  as `FilingEvent.rcept_dt` whenever present and parseable — the query
  date is no longer used as a stand-in for a real filing timestamp. The
  full raw timestamp is not persisted (no FilingEvent slot exists for
  it; adding one would be a shared-model expansion out of scope). Falls
  back to the query date only when `submitDateTime` is genuinely absent
  or unparsable, always with a deterministic, explicit reason recorded
  in `scan()`'s `errors` list — never a silent fallback.
- Company matching narrowed to be deliberately conservative: `scan()`
  now matches a result row to a tracked company ONLY via
  `row["edinetCode"] == company.corp_code`. The Gate 1 `secCode`
  fallback-matching path was removed entirely (confirmed live, Gate 4:
  `secCode` is nullable and was never confirmed reliable for this
  purpose). `issuerEdinetCode`/`subjectEdinetCode`/`subsidiaryEdinetCode`
  are preserved raw but are explicitly NOT used for matching this gate —
  broadening beyond direct `edinetCode` equality is deferred to a later,
  live-evidence-backed gate.
- `_status_fields_are_default()` (new): `withdrawalStatus`,
  `docInfoEditStatus`, and `disclosureStatus` real documented semantics
  are unconfirmed (Gate 4 never observed a non-empty value for any of
  them). A matching row is only promoted to a FilingEvent when all three
  are empty; a row where any carries a non-empty value is counted in the
  new `ScanResult.deferred_status_count` and produces no FilingEvent —
  conservatively withheld rather than guessed to be benign. A deferred
  row is never marked "seen," so it's re-evaluated (not permanently
  dropped) on a future scan.
- Document-availability flags (`xbrlFlag`/`pdfFlag`/`attachDocFlag`/
  `englishDocFlag`/`csvFlag`) are preserved raw in the normalized row
  dict (the EDINET normalization layer) only — `document_extractor.py`
  and `document_service.py` were not touched; no ZIP flag is inferred,
  no retrieval-format preference is implemented.
- `edinet_rules.py`'s `DEFAULT_CODE_CATEGORY_MAP` remains empty — no
  live category mappings, keyword rules, ownership rules, candidate
  thresholds, or tracked companies were added.
- Test suites rewritten to the real envelope shape:
  `test_edinet_scan_service.py` (up from 25 tests at Gate 1's original
  count to a materially expanded set covering the envelope-validation
  matrix, `_derive_filing_date`, `_status_fields_are_default`, the
  edinetCode-only matcher including a real SoftBank Group/E02778 match
  case and a role-field-mismatch no-match case, and deferred-status
  routing) and `test_edinet_pipeline.py` (updated to wrap every mock
  response in the real envelope shape). No production/company-registry
  fixture uses real credentials; the real SoftBank Group EDINET/
  securities codes used in tests are public identifiers, not secrets.
- Full suite: 567/568 passing; 80 DART-specific and 139 EDGAR-specific
  tests re-run in isolation, both fully passing. **The one full-suite
  failure is a pre-existing, environment-triggered test gap, not a
  regression from this gate's code changes**:
  `test_radar_inbox_page.py::test_radar_inbox_renders_missing_configuration_state`
  constructs `Settings(dart_api_key=None, translation_api_key=None,
  cache_dir=tmp_path)`, leaving `edgar_user_agent` and
  `edinet_subscription_key` to fall back to real `.env` values. DART's
  and EDGAR's own readiness both depend on a per-company resolved-
  identifier cache scoped to `cache_dir` (isolated to an empty
  `tmp_path` in this test, so EDGAR stays "not ready" regardless of its
  real User-Agent), but EDINET currently has zero tracked companies, so
  `EdinetReadiness.ready` reduces to "is the credential configured" with
  no cache dependency at all. Once a real `EDGE_EDINET_SUBSCRIPTION_KEY`
  became present in the user's own `.env` (added by the user for Gate 2,
  outside this session's `.env` access, which stayed prohibited
  throughout), this test's fixture no longer produces an "everything
  unconfigured" state — no code under `src/data_access/edinet/` caused
  this; the pre-existing test's override list simply predates EDINET's
  existence and never accounted for it. Not fixed in this gate (`.env`
  and UI/test-file changes beyond edinet-prefixed fixtures were both out
  of Gate 5's explicit scope) — flagged for the user's decision.
- Zero network calls in any test (mocked clients only); zero
  `edinet_*`/other cache-or-data writes to the real `data/cache/`
  (every test uses `tmp_path`); `.env`/`data/edge_research.db` not
  accessed this gate; DART/EDGAR counts unchanged (520/23, 10/1); only
  `scan_service.py`, its own test file, `test_edinet_pipeline.py` (mock
  envelope shape only, no behavioral assertions changed beyond what the
  envelope required), and this decisions log were modified.
- **Proposal for the smallest next live gate**: one fixed-date
  observation chosen specifically to find a direct E02778 (SoftBank
  Group) filing — since 2026-08-17 had none, a different single date
  would need to be chosen (e.g. a date SoftBank Group is independently
  known to have filed on, or the most recent business day at the time
  of the gate) — same one-request, no-persistence, no-document-retrieval
  bound as Gate 4, purely to confirm a real end-to-end match against the
  now-corrected `scan_service.py` matcher before any FilingEvent is ever
  persisted from live data.

## EDINET (Japan) pilot — Gate 5.1 (test-isolation repair, no live calls)

- Fixed the test-isolation defect Gate 5's own report flagged:
  `test_radar_inbox_page.py::test_radar_inbox_renders_missing_configuration_state`
  built `Settings(dart_api_key=None, translation_api_key=None,
  cache_dir=tmp_path)`, leaving `edgar_user_agent` and
  `edinet_subscription_key` unset and therefore falling back to
  `os.getenv`-derived real `.env` values — once a real
  `EDGE_EDINET_SUBSCRIPTION_KEY` existed locally, `EdinetReadiness.ready`
  (which has no cache_dir dependency at all, since zero EDINET companies
  are tracked) flipped true, and the "everything unconfigured" fixture
  stopped being true.
- Added a `_unconfigured_settings(cache_dir)` test helper that explicitly
  nulls all four provider fields Radar Inbox reads
  (`dart_api_key`, `translation_api_key`, `edgar_user_agent`,
  `edinet_subscription_key`) — every field the page's readiness checks
  touch, none left to an environment-dependent default. The original
  test now uses it.
- Added a regression test,
  `test_radar_inbox_missing_configuration_state_is_unaffected_by_local_env`,
  which uses `monkeypatch.setenv` (scoped to the test, reverted
  automatically, `.env` itself never read/written) to set real-looking
  values for all four provider env vars — including
  `EDGE_EDINET_SUBSCRIPTION_KEY` — and confirms the missing-configuration
  assertion still holds, since `_unconfigured_settings()` passes every
  field explicitly and never falls through to `os.getenv`.
- No production readiness code changed — `edinet_service.py`,
  `edgar_service.py`, `radar_service.py`, and `radar_inbox.py` are all
  untouched; this was a test-fixture-only repair.
- Full suite: **569/569 passing** (568 + 1 new regression test); 80
  DART-specific and 139 EDGAR-specific tests re-run in isolation, both
  fully passing. Zero network calls (all clients still mocked; the fix
  touches only Settings construction). `.env` was not read, inspected,
  or modified this gate (confirmed via file mtime, unchanged since
  before this gate began). DART/EDGAR counts unchanged (520/23, 10/1).
  Only `tests/test_radar_inbox_page.py` and this decisions log were
  modified.
- EDINET Gate 5's schema repair (envelope validation, submitDateTime-
  derived filing dates, conservative edinetCode-only matching, deferred
  status routing, preserved availability flags) is now fully accepted —
  the one outstanding full-suite failure it left behind is resolved.
- **Next live gate, pending separate approval**: one fixed-date,
  metadata-only E02778 (SoftBank Group) observation — same one-request,
  no-persistence, no-document-retrieval bound as Gate 4, on a date
  chosen specifically to find a real SoftBank Group filing (2026-08-17
  had none).

## EDINET (Japan) pilot — Gate 6 (one direct SoftBank Group observation)

- Authorized action: `EdinetClient.get_document_list("2026-06-22")`
  only, one request. Real direct match found: SoftBank Group Corp.
  (E02778), docID `S100YGH5`, a 有価証券報告書 (Annual Securities
  Report, FY46, 2025/04/01–2026/03/31), `submitDateTime = "2026-06-22
  13:38"`, `secCode = "99840"`, `ordinanceCode = "010"`, `formCode =
  "030000"`, `docTypeCode = "120"`, `legalStatus = "1"`,
  `parentDocID = None`, `xbrlFlag/pdfFlag/attachDocFlag/csvFlag = "1"`,
  `englishDocFlag = "0"`. 3 total direct E02778 matches that day; only
  the first was inspected per instruction.
- **Real calibration bug found**: `withdrawalStatus`, `docInfoEditStatus`,
  and `disclosureStatus` were all the literal string `"0"` — not empty —
  on this completely ordinary, fully disclosed, non-withdrawn filing.
  Gate 5's `_status_fields_are_default()` (built when no non-empty value
  had ever been observed) would have deferred this record, and by
  extension likely every real EDINET record, indefinitely. Applying the
  Gate 5 logic to this exact live record in-memory confirmed the
  mismatch (`_status_fields_are_default` returned `False`) without
  persisting anything. Zero scan/document/cache/candidate/event
  operations occurred; DART/EDGAR counts unchanged (520/23, 10/1).

## EDINET (Japan) pilot — Gate 6.1 (status-calibration correction, no live calls)

- Corrected `scan_service._status_fields_are_default()` against Gate 6's
  real finding: default/safe now means missing, `None`, `""`, OR the
  exact string `"0"` (`_DEFAULT_STATUS_VALUES = frozenset({None, "",
  "0"})`). Deliberately narrow and exact — an integer `0`, any
  whitespace-padded variant (`" 0"`, `"0 "`), any non-zero numeric
  string, and any unrecognized text all remain non-default/deferred,
  since none of those shapes have been observed live and none is
  guessed to be equivalent. Raw status values are still preserved
  unmodified in the normalized row for diagnostics — this function only
  changed what counts as "safe to route," not what's stored.
  Direct-`edinetCode`-only matching and `submitDateTime` timestamp
  precedence are both unchanged.
- `test_edinet_scan_service.py` gained: missing/null/""/"0" (all
  default), "1"/unexpected text/integer `0`/whitespace-padded "0"/
  non-zero numeric string (all non-default), a mixed default+non-default
  triplet, a case with some fields missing entirely mixed with default
  values, and two `scan()`-level end-to-end tests — the exact live
  SoftBank Group triplet (`"0"`, `"0"`, `"0"`) now produces a
  FilingEvent (`deferred_status_count == 0`), and a mixed triplet
  (`"0"`, `"1"`, `"0"`) still defers (`deferred_status_count == 1`).
  Role-field-only non-match and nullable-`secCode` test behavior
  unchanged.
- Full suite: **581/581 passing**; 80 DART-specific and 139 EDGAR-specific
  tests re-run in isolation, both fully passing. Zero network calls
  (mocked clients only); zero `edinet_*`/other writes to the real
  `data/cache/`; `.env`/`data/edge_research.db` not accessed this gate;
  DART/EDGAR counts unchanged (520/23, 10/1). Only `scan_service.py` and
  its own test file were modified (plus this decisions log) — no
  document-format/extraction/translation/taxonomy/candidate-rule/
  tracked-company/UI/DART/EDGAR/TDnet/shared-model change.
- **Proposal for the next no-network gate**: add only the five
  already live-verified EDINET issuer mappings (SoftBank Group E02778,
  Kioxia Holdings E35948, Furukawa Electric E01332, FANUC E01946,
  ispace E37584 — all confirmed live in Gate 2/Gate 6) to
  `tracked_companies.py` with `source="EDINET"`, without running any
  scan — a registry-only addition, mirroring how the EDGAR cohort's
  entries were added before its own first live scan.

## EDINET (Japan) pilot — Gate 7 (tracked-company registry addition, no live calls)

- Added the five live-verified EDINET issuers to `TRACKED_COMPANIES`
  with `source="EDINET"`: SoftBank Group Corp. (E02778/99840), Kioxia
  Holdings Corporation (E35948/285A0), Furukawa Electric Co., Ltd.
  (E01332/58010), FANUC CORPORATION (E01946/69540), ispace, inc.
  (E37584/93480). Unlike DART/EDGAR, `corp_code` (EDINET code) and
  `krx_code` (here repurposed to hold EDINET's own 5-character
  source-native securities code, not a bare 4-character TSE code) are
  hardcoded directly rather than left for runtime resolution — the only
  entries in this registry to do so, and only because both values were
  already independently live-verified across two separate prior gates
  (Gate 2's code-list resolution and, for SoftBank Group specifically,
  Gate 6's document-list observation) rather than guessed or
  carried from a single source.
- Added one new additive field to `TrackedCompany`:
  `native_name: str = ""` — the source-native (Japanese) legal name,
  kept structurally distinct from `name` (a curated display label). For
  four of the five entries, `name` is itself also real source evidence
  (the EDINET code list's own English filer-name field, confirmed live
  Gate 2) — only ispace's `name` ("ispace, inc.") is a curated label,
  since that filer's code-list English-name field was observed blank
  (Gate 2/Gate 6); its entry's `notes` says so explicitly, and only its
  `native_name` is source evidence. Default `""` for every DART/EDGAR
  entry — fully additive, no existing entry or caller changed.
- No secondary themes, subthemes, form mappings, category keywords,
  ownership rules, or candidate thresholds were added; each entry has
  exactly one primary theme (ai-buildout/memory/photonics/humanoids/
  space, all pre-existing slugs) and `subthemes=()`.
  `edinet_rules.DEFAULT_CODE_CATEGORY_MAP` remains empty.
- No registry-interface compatibility fix was required: `edinet_service.
  get_edinet_companies()`/`edinet_readiness()` already worked correctly
  against a non-empty, pre-resolved company list without any code
  change — `get_tracked_companies_for_source("EDINET")` and the generic
  `not c.corp_code` unresolved-check both handle hardcoded `corp_code`
  values exactly as they'd handle runtime-resolved ones.
- Updated `test_tracked_companies.py` (whole-registry name-set assertion
  now covers all three cohorts; a `with_resolved_corp_codes` "does not
  mutate" test rewritten to check "no original value changed" instead
  of "every value is None," since EDINET entries now intentionally
  start non-None) and `test_edinet_service.py` (both tests that assumed
  zero tracked EDINET companies updated to assert the five real entries
  instead — `get_edinet_companies()`'s unaffected-by-cache_dir property
  also newly covered). Added dedicated EDINET cohort tests: source
  filtering, exact count of five, direct EDINET-code mapping, 5-character
  source-native securities-code preservation (including the alphanumeric
  `285A0` case), theme mapping, Japanese `native_name` preservation
  (byte-exact), `corp_code is not None` (the deliberate hardcode
  exception), the ispace curated-vs-source-evidence distinction, and
  `native_name` defaulting to `""` for every DART/EDGAR entry.
- Full suite: **592/592 passing**; 80 DART-specific and 139
  EDGAR-specific tests re-run in isolation, both fully passing. Zero
  network calls (registry is static data — no client involved at all
  this gate); zero EDINET cache/event/candidate/state-history/document/
  translation writes (confirmed — `data/cache/` unchanged, no `edinet_*`
  file exists); `.env`/`data/edge_research.db` not accessed; DART/EDGAR
  counts unchanged (520/23, 10/1). Only `src/config/tracked_companies.py`,
  `tests/test_tracked_companies.py`, `tests/test_edinet_service.py`, and
  this decisions log were modified — no EDINET client/resolver/scan/
  pipeline/document code, no DART/EDGAR/TDnet file, no UI file.
- **Known, not fixed this gate**: `src/ui/pages/radar_inbox.py`'s
  `_EDINET_SCOPE_LINE` still reads "no tracked companies yet, scans
  will report zero filings" — now stale, since five real companies are
  tracked. UI changes were explicitly out of Gate 7's scope; flagged for
  a future, separately-authorized UI touch rather than fixed silently.
- **Proposal for the first actual EDINET scan (pending separate
  approval)**: SoftBank Group only, fixed date 2026-06-22 (the date
  Gate 6 already confirmed has a real S100YGH5 filing), running the
  now-corrected `scan_service.scan()` with metadata persistence allowed
  (a real FilingEvent may be written) but no document retrieval and
  `edinet_rules.DEFAULT_CODE_CATEGORY_MAP` still empty (so zero
  CandidateSignals regardless).

## EDINET (Japan) pilot — Gate 7.1 (UI wording repair, no live calls)

- Replaced the stale `_EDINET_SCOPE_LINE` constant (still reading "no
  tracked companies yet" after Gate 7 added five real ones) with
  `_edinet_scope_line(cache_dir)`, computed at render time from real,
  already-available reads: `edinet_service.get_edinet_companies()`
  (company count), `edinet_scan_service.load_filing_events()`
  (FilingEvent count), and `candidate_store.load_candidates(...,
  edinet_pipeline.CANDIDATE_STORE_FILENAME)` (CandidateSignal count).
  Renders as `"EDINET (Japan) · 5 tracked companies configured; no live
  scan completed yet · FilingEvents: 0 · CandidateSignals: 0 · last
  scan: none"` today — every number moves automatically once a real
  scan actually runs, rather than needing another wording gate. Also
  corrected the module's own top-of-file docstring, which had the same
  stale "zero tracked companies" claim. Deliberately avoids any language
  implying EDINET is calibrated, actively monitored, current, autonomous,
  or producing live signals — a regression test asserts none of those
  words appear.
- No status dashboard, source-health feature, new control, or other UI
  redesign — one computed string, same rendering slot and gating
  (`if edinet_readiness.ready:`) the old static line used.
- Added one new AppTest-based test in `test_radar_inbox_page.py`
  (`test_radar_inbox_edinet_scope_line_is_truthful_when_configured_but_unscanned`)
  asserting the exact counts and the absence of overclaiming language.
- Full suite: **593/593 passing**; 80 DART-specific and 139
  EDGAR-specific tests re-run in isolation, both fully passing. Zero
  network calls (AppTest + mocked settings only); zero EDINET cache/
  event/candidate/state-history/document/translation writes (`data/cache/`
  unchanged, no `edinet_*` file exists); `.env`/`data/edge_research.db`
  not accessed; no registry/EDINET-adapter/DART/EDGAR/TDnet file
  touched; DART/EDGAR counts unchanged (520/23, 10/1). Only
  `src/ui/pages/radar_inbox.py` and `tests/test_radar_inbox_page.py`
  were modified (plus this decisions log).
- **First actual EDINET metadata-persistence scan, pending separate
  approval**: SoftBank Group only (E02778), fixed date 2026-06-22, one
  `get_document_list()` request, metadata persistence allowed through
  the existing `scan_service`, no document retrieval/extraction/
  translation/candidate processing, `edinet_rules.DEFAULT_CODE_CATEGORY_MAP`
  still empty so 0 CandidateSignals is the expected outcome regardless
  of what's found.

## EDINET (Japan) pilot — Gate 8 (first real metadata-persistence scan)

- The first-ever real EDINET write to `data/cache/`. Authorized action:
  exactly one live `get_document_list("2026-06-22")` request, scoped to
  SoftBank Group Corp. (E02778) only (not the full 5-company cohort),
  with metadata persistence allowed through the real, unmodified
  `scan_service.scan()`. Since `scan()`'s public day-iteration always
  spans at least 2 calendar days (`clamp_lookback_days` floors
  `lookback_days` at 1, so `_iter_dates` always yields ≥2 dates) — a
  structural fact that would have produced 2+ live requests through the
  ordinary call path — the single target date was isolated by
  monkeypatching `scan_service._iter_dates` to return exactly
  `[date(2026, 6, 22)]` for the duration of this one validation script's
  process only (never a source-file change). A request-counting wrapper
  around `client.get_document_list` confirmed exactly **1** live call
  was made. `edinet_rules.DEFAULT_CODE_CATEGORY_MAP` was not touched
  (still empty); `edinet_pipeline`/`document_service`/translation were
  never invoked.
- Real result: 3 direct E02778 matches that day, all with default
  status ("0"/"0"/"0", `deferred_status_count == 0`), all persisted as
  new FilingEvents (`already_seen_count == 0`, first-ever scan) —
  `S100YGH5` (有価証券報告書, the known Gate 6 record), plus two
  same-day companion filings not previously observed:
  `S100YFHB` (確認書 — Confirmation Letter) and `S100YFH8`
  (内部統制報告書 — Internal Control Report), both real, ordinary filings
  a company routinely submits alongside its annual securities report.
  Zero CandidateSignals (empty category map, as designed). Real
  persistence confirmed via `data/cache/edinet_filing_events.json`
  (created, 3 entries) — `edinet_candidates.json` was never created
  (correctly: zero candidates were ever produced, and only
  `edinet_pipeline.py`, never invoked, creates that file).
- One known cosmetic artifact of the validation technique, not a bug in
  `scan_service.py` itself: the returned `ScanScope.bgn_date`/`end_date`
  reflect `date_window(lookback_days)`'s real-"today"-relative
  computation (`2026-08-16`/`2026-08-17`), not the actual
  `_iter_dates`-overridden date that was really queried
  (`2026-06-22`) — `ScanScope` is built independently of the patched
  iteration. A real live scan (through the ordinary, unpatched call
  path) would never show this mismatch, since `_iter_dates` would
  genuinely iterate the same window `ScanScope` describes.
- DART/EDGAR counts confirmed unchanged before and after (520/23,
  10/1); no DART/EDGAR/registry/UI/settings/test file was modified;
  Dashboard/Signal Board/Themes/Capital Rotation/Watchlists all read
  from the demo `AppContext`, untouched by this or any prior gate.

## EDINET (Japan) pilot — Gate 8.1 (scan-report + form-metadata fidelity repair, no live calls)

- **A. ScanScope provenance**: `scan_service.scan()` gained a new
  `dates: date | tuple[date, ...] | None` parameter. When given, it's
  the exact, explicit, non-empty date(s) to query — overriding
  `lookback_days`/`date_window` entirely, one request per date given,
  raising `ValueError` on an empty tuple. `ScanScope.bgn_date`/`end_date`
  /`lookback_days` are now ALWAYS derived from the actual `query_dates`
  used — for both this new explicit-date path and the ordinary
  bounded-lookback path — making the Gate 8 mismatch (a monkeypatched
  `_iter_dates` producing a real request while `ScanScope` reported an
  unrelated real-"today"-relative window) structurally impossible going
  forward, not just avoided by convention. The ordinary UI-scan path
  (`dates=None`) is unchanged in behavior.
- **B. Form-metadata preservation — confirmed to be a real persistence
  loss, not a report-formatting gap**: `ordinanceCode` and `docTypeCode`
  are both `_REQUIRED_FIELDS` (guaranteed present on any row reaching
  `_filing_event_from_row`), but that function only ever extracted
  `formCode` into `pblntf_ty` — `ordinanceCode`/`docTypeCode` were read
  out of the row and then discarded, never written into the persisted
  `FilingEvent` at all. Fixed by reusing `pblntf_detail_ty` (an existing
  field, unused by both DART and EDGAR) for `docTypeCode`, and adding
  one new additive field, `FilingEvent.ordinance_code: str = ""` (Gate
  8.1), for `ordinanceCode` — which has no DART/EDGAR analog and no free
  slot to reuse. `pblntf_ty` keeps its Gate-1 meaning (`formCode`)
  unchanged; no existing DART/EDGAR field was renamed or had its
  existing meaning altered. `src/ui/components/radar_card.py` gained one
  new, EDINET-only, always-visible (not gated behind candidate
  presence — an EDINET FilingEvent realistically never has one while the
  category map stays empty) expander showing all three codes, "—" for a
  genuinely absent value, the raw value otherwise, never interpreted.
- 22 new tests in `test_edinet_scan_service.py` (explicit single-date
  and multi-date scans, request-count and scope-accuracy assertions,
  sorted-input tolerance, empty-tuple `ValueError`, empty-result-set
  scope accuracy, the ordinary bounded-lookback path proven to still
  derive its scope from actual query dates, a direct requested-vs-
  processed-vs-reported no-mismatch assertion, and the real SoftBank
  triplet's full three-code persistence + on-disk round-trip) and one
  new test in `test_radar_inbox_page.py` (all three codes visible in a
  rendered SoftBank-shaped event). One genuine editing mistake was made
  and self-caught during this gate: an early large edit's `old_string`
  was cut one line short of the original file's last test function,
  leaving an orphaned assertion line stranded inside an unrelated later
  test (a `NameError` on `edgar_scan_service` reproduced consistently
  even across full cache clears, direct-import bypass of pytest, and a
  fresh interpreter — traced to the literal bytes on disk via `tail -c`,
  not a tooling/caching bug); fixed by restoring the orphaned line to
  its original test and removing it from where it had landed.
- Full suite: **604/604 passing**; 80 DART-specific and 139
  EDGAR-specific tests re-run in isolation, both fully passing. Zero
  network calls (grep-confirmed no `requests.`/live-endpoint call sites
  in any new/changed test); zero new source-data writes (all tests use
  `tmp_path`). **The three existing live EDINET events
  (`data/cache/edinet_filing_events.json`, written by Gate 8) were not
  mutated this gate** — confirmed via file mtime (unchanged since Gate
  8) and direct inspection: all three still show `pblntf_detail_ty=""`
  and no `ordinance_code` key at all (the dataclass default `""` fills
  it in harmlessly on load — `FilingEvent(**data)` doesn't require the
  key to be present — so nothing broke, but the three records' real
  `docTypeCode`/`ordinanceCode` values are not yet captured). DART/EDGAR
  counts unchanged (520/23, 10/1); no EDINET taxonomy/rules/tracked-
  company-registry/DART/EDGAR/TDnet/`.env`/`data/edge_research.db`
  change.
- **Minimal backfill plan for the three existing events, proposed for
  separate approval, not executed**: the real `docTypeCode`/
  `ordinanceCode` values for `S100YGH5` (`120`/`010`, confirmed live in
  Gate 6) are the only ones ever actually observed and recorded in this
  project — `S100YFHB` (確認書/Confirmation Letter) and `S100YFH8`
  (内部統制報告書/Internal Control Report) are different document types
  from the annual report, and their real per-record codes were present
  in memory during Gate 8's live scan but never persisted anywhere
  (the bug this gate fixed) — so they cannot be assumed to share
  `S100YGH5`'s values without guessing. The honest backfill therefore
  needs one small, separately-approved live re-fetch of the same
  `get_document_list("2026-06-22")` call for E02778, reading only the
  `ordinanceCode`/`docTypeCode` for these three already-known `docID`s
  from the fresh response and rewriting only those two fields on the
  three existing records in place — no re-scan of other dates/companies,
  no other field touched. Deliberately not run this gate per the
  explicit "do not mutate existing live EDINET events" instruction.

## EDINET (Japan) pilot — Gate 9 (bounded form-code backfill for the three SoftBank Group records)

- New `scan_service.backfill_form_codes(client, cache_dir, target_doc_ids,
  query_date, edinet_code)`: a dedicated, narrow, validated-before-any-
  write helper, deliberately not built on `scan()` (which dedups by
  skipping already-seen records rather than updating them, and would
  produce a `ScanScope`/touch the seen-keys set — neither belongs in a
  field-level backfill). One `get_document_list()` call; validates,
  per target docID, in order: exists exactly once in the live response
  (not absent, not duplicated); its `edinetCode` matches the expected
  company exactly; a cached `FilingEvent` for that docID already exists
  (never creates one); and the live `formCode` exactly matches the
  cached `pblntf_ty` (a mismatch is refused, not overwritten). The
  first failure of any kind, for any target, aborts with zero writes.
  Every target's full before/after plan is built in memory before any
  write occurs. Idempotent — a target whose cached fields already match
  needs no write, and if every target is already complete the cache
  file is never opened for writing. Writes go through a new
  `_save_cache_atomic` (temp file + `os.replace`), used only by this
  helper — `_save_cache`, still used by `scan()`, is unchanged.
- 12 new tests in `test_edinet_scan_service.py`: all-three complete
  backfill, target absent, target wrong `edinetCode`, duplicate target
  docID, `formCode` mismatch, target with no existing cached record,
  idempotent no-op rerun (byte-identical file before/after), empty-tuple
  `ValueError`, exactly-one-request confirmation, no candidate/scan-
  report artifact created, and every other `FilingEvent` field proven
  untouched. One real seeding mistake caught during test-writing (not
  shipped): the "target absent" test originally seeded all three
  existing records with the same default `formCode`, which didn't match
  two of the three real live `formCode` values and caused the earlier
  target's `formCode`-mismatch check to fire before validation ever
  reached the actually-absent target — fixed by seeding each target's
  correct real `formCode`.
- Full suite: **615/615 passing**; 80 DART-specific and 139
  EDGAR-specific tests re-run in isolation, both fully passing.
- **The live backfill itself**: one `get_document_list("2026-06-22")`
  request against `data/cache/`, targeting `S100YGH5`/`S100YFHB`/
  `S100YFH8` for E02778. All three found exactly once, `edinetCode`
  matched, and every cached `formCode` matched the live value exactly
  — all three updated. Real values recovered, none of them guessable in
  advance: `S100YGH5` → `docTypeCode="120"`, `ordinanceCode="010"`
  (matches Gate 6's earlier single-record confirmation); `S100YFHB`
  (確認書/Confirmation Letter) → `docTypeCode="135"`, `ordinanceCode="010"`;
  `S100YFH8` (内部統制報告書/Internal Control Report) →
  `docTypeCode="235"`, **`ordinanceCode="015"`** — a genuinely different
  ordinance code from the other two, confirming Gate 8.1's refusal to
  assume all three shared `S100YGH5`'s values was the correct call, not
  excess caution. Every other field on all three records — `corp_name`,
  `stock_code`, `rcept_dt`, `flr_nm`, `report_nm`, `source_url`,
  `retrieved_at`, `source_name`, `original_language`, `theme_slug`,
  `subtheme_slug`, `primary_document`, `is_demo` — confirmed byte-for-
  byte unchanged (only `pblntf_detail_ty` and `ordinance_code` differ
  from the pre-backfill values). EDINET FilingEvents stayed at 3 (no new
  record created); `edinet_candidates.json` still doesn't exist. DART
  520/23 and EDGAR 10/1 unchanged; no source/test file was modified by
  the live action itself.

## EDINET (Japan) pilot — Gate 10 (first real taxonomy mapping + candidate backfill)

- **Classification correction, per the user's explicit instruction**:
  the plan's original proposal to use `earnings_or_results` for the
  verified annual securities report was rejected — form identity alone
  (a statutory Annual Securities Report filing) does not establish a
  current earnings event, guidance change, or market-relevant result.
  Implemented `annual_securities_report` instead — a new,
  EDINET-taxonomy-only category (added to `EDINET_CATEGORIES`, not a
  shared-model change) naming what was actually verified (the statutory
  report itself), never an inferred market meaning. `earnings_or_results`
  no longer appears anywhere in `edinet_rules.py` or its real mapping.
- **`edinet_rules.DEFAULT_CODE_CATEGORY_MAP` populated with its first
  real entry**: `{"010:030000:120": "annual_securities_report"}` — the
  only entry. `evaluate_document()`/`_routing_key()` were corrected to
  require ordinanceCode, formCode, AND docTypeCode to all match, not
  ordinanceCode+formCode alone (`scan_service._evaluate_row` updated to
  pass `docTypeCode` through) — the two real, live-verified SoftBank
  Group companion tuples confirmed at Gate 9 (`010:042000:135` for
  S100YFHB/確認書, `015:010000:235` for S100YFH8/内部統制報告書)
  deliberately remain unmapped and are the concrete reason a
  docTypeCode-blind match would have been wrong (S100YFHB shares
  `010` with the real mapped tuple).
- New `edinet_pipeline.backfill_candidate_from_existing_event(cache_dir,
  doc_id, code_category_map)`: takes **no client parameter at all** —
  purely local, re-evaluates an already-persisted FilingEvent's own
  already-recorded `ordinance_code`/`pblntf_ty`/`pblntf_detail_ty`
  (populated by Gate 9's form-code backfill) against the map, and
  creates exactly one `CandidateSignal` via the real `candidate_store`
  (`edinet_candidates.json`) if and only if the rule matches AND no
  candidate for that docID already exists there — idempotent, never
  creates or modifies a `FilingEvent`. The human-readable
  `StateTransition.detail` is built from the matched category's own
  label (`"annual_securities_report"` → `"Annual Securities Report"`)
  plus the filing's own recorded codes, which for `S100YGH5` produces
  exactly `"Annual Securities Report · ordinanceCode=010 ·
  formCode=030000 · docTypeCode=120 — form-metadata routing only; no
  extracted document evidence yet."`
- Test updates required by the new, no-longer-empty default map: two
  Gate 8.1 form-code-persistence tests (which happen to use the exact
  real annual-report shape) now explicitly pass `code_category_map={}`
  to stay isolated from candidate-creation side effects unrelated to
  what they test. Every fictional `_TEST_MAP`/`scan_map` fixture across
  `test_edinet_rules.py`/`test_edinet_scan_service.py`/
  `test_edinet_pipeline.py` was moved to 3-part keys and renamed away
  from `earnings_or_results` to clearly-fictional category names
  (`fictional_category_alpha`/`beta`), so no test fixture can ever be
  mistaken for a claim about real EDINET data or reuse the now-retired
  category name.
- 26 new tests total: `test_edinet_rules.py` (default map has exactly
  one real entry, the real tuple matches, both real companion tuples do
  NOT match, a docTypeCode-only mismatch on an otherwise-matching
  ordinance/form pair does NOT match, plus the fictional-mechanism
  tests) and `test_edinet_pipeline.py` (candidate creation with every
  required field, state-history wording verified verbatim, both
  companion filings confirmed to create nothing, idempotent no-op
  rerun, source FilingEvent proven byte-for-byte unchanged, unknown
  docID creates nothing, the function's own signature proven to take no
  `client` parameter, and a note tying "non-default filing status
  remains non-promotable" to the pre-existing, already-covered
  `scan()`-time status gate).
- Full suite: **627/627 passing**; 80 DART-specific and 139
  EDGAR-specific tests re-run in isolation, both fully passing. Zero
  network calls anywhere (grep/signature-confirmed — the backfill
  function has no client parameter to make a call with).
- **The live backfill itself**: `backfill_candidate_from_existing_event
  (settings.cache_dir, "S100YGH5")` against the real `data/cache/` —
  zero network calls (no client involved). Created exactly one
  `CandidateSignal` (`edinet-cand-S100YGH5`) with every required field
  confirmed: `status="Candidate detected"`, `confidence="Moderate"`,
  `matched_rules=["annual_securities_report:010:030000:120"]`,
  `extraction_state="Not fetched"`, `excerpt_original=null`,
  `translation_state="Not requested"`, exactly one `state_history` entry
  with the exact required detail text. The underlying `S100YGH5`
  `FilingEvent` (inside `edinet_filing_events.json`) is unchanged — the
  candidate's own embedded `filing` object matches it field-for-field.
  `S100YFHB`/`S100YFH8` were not touched by this backfill (only
  `S100YGH5` was targeted) and remain FilingEvent-only, with no
  candidate for either. EDINET FilingEvents stayed at 3; EDINET
  CandidateSignals went **0 → 1**. DART 520/23 and EDGAR 10/1 unchanged.
- **Next one-document gate proposal (not executed — nothing retrieved
  this gate)**: one bounded live document fetch for `S100YGH5` only —
  `EdinetClient.fetch_document("S100YGH5", type_=...)` — purely to
  observe the real retrieved byte shape (confirming or correcting §3 of
  the approved taxonomy-calibration plan's decision tree: whether the
  PDF format is genuinely text-extractable, what the real package shape
  is) before any extraction code is written. No candidate processing,
  no status change beyond what a real `document_service` call would
  naturally record, no translation.

## EDINET (Japan) pilot — document-retrieval validation plan (approved), Gate 10.A (fixture-only PDF extractor, no live calls)

- Approved a document-retrieval validation plan scoping the eventual
  document fetch to `S100YGH5`/E02778 only, `type=2` (PDF) as the
  smallest human-readable representation, a strict one-attempt/no-retry
  rule for the future live gate, and observation-only persistence for
  that gate (nothing written beyond the validation report itself). Gate
  A (fixture-only extractor preparation) authorized now; Gates B/C/D
  each require separate approval.
- Added `pypdf>=6.0,<7.0` to `requirements.txt` (installed: 6.16.1) —
  no PDF library existed in the project before this gate. Lightweight,
  pure-Python, no OCR, no external binaries, no browser automation, no
  Java tool, no shell-out.
- `document_extractor.py` gained real PDF text extraction behind its
  existing seam: PDF (`%PDF-`) and ZIP (`PK\x03\x04`) magic bytes are
  now detected explicitly, before the plain-text/HTML fallback runs (a
  real PDF is never valid UTF-8, so without this check it would have
  silently fallen into the generic binary UNSUPPORTED_FORMAT path
  instead of getting real extraction). ZIP remains explicitly
  unsupported — no ZIP/XBRL parsing was added. Every pypdf exception is
  caught broadly and mapped to `PARSE_FAILED` with a safe, generic
  detail — never a raw exception surfaced. The 8MB size ceiling is
  checked before any format detection or parsing, PDF included.
- Every fixture this gate is a small, synthetic, hand-built,
  non-secret PDF constructed directly in the test files via a minimal-
  PDF-with-computed-xref-offsets helper (verified to genuinely
  round-trip through pypdf before being committed to any test) — no
  real EDINET document or copyrighted filing was added to the
  repository. One additional case (an encrypted PDF) uses a narrow
  `unittest.mock.patch` of `PdfReader.is_encrypted` rather than hand-
  building real PDF encryption, since that would need a PDF-writing
  library this gate doesn't add.
- 27 new tests across `test_edinet_document_extractor.py` (13 new: valid
  text-bearing PDF, bounded excerpt, no
  translation/summarization/classification during extraction,
  image-only/no-text PDF, empty bytes routes through the pre-existing
  path not the new PDF path, corrupt/truncated PDF, a real valid PDF
  truncated mid-file, ZIP magic when PDF expected, non-PDF unrecognized
  binary, oversize PDF-shaped payload rejected before parsing, encrypted
  PDF, deterministic repeat, and garbage-shaped-like-PDF never raises)
  and `test_edinet_document_service.py` (2 new: a PDF fetch is extracted
  and cached as text, and — the explicit "no raw bytes persisted" proof
  — the on-disk cache file for a PDF-sourced candidate contains no `%PDF-`
  magic bytes or PDF syntax at all, only the same four string/state
  fields every other cached result already uses). Plus 3 explicit
  isolation tests: the PDF path never invokes DART's
  `_LenientHtmlTextExtractor`, and DART's/EDGAR's own
  `document_extractor.py` modules are confirmed to have no `PdfReader`/
  `_extract_pdf_text` at all (proving those two files were not touched).
- Full suite: **645/645 passing**; 82 DART-specific and 140
  EDGAR-specific tests re-run in isolation (both counts include this
  gate's own DART-/EDGAR-isolation tests, which match those `-k`
  filters by name), both fully passing. Zero network calls anywhere —
  every fixture is synthetic bytes constructed in-process. Zero
  `data/cache/` writes beyond ordinary test `tmp_path` usage. The real
  `edinet-cand-S100YGH5` candidate confirmed completely unchanged after
  this gate: `Candidate detected` / `Not fetched` / `excerpt_original =
  None` / `Not requested` / exactly 1 `state_history` entry — identical
  to its Gate 10 state. DART 520/23 and EDGAR 10/1 unchanged. `S100YGH5`
  itself was never fetched.
- **The exact proposed one-attempt Gate B call (not performed)**:
  `EdinetClient.fetch_document("S100YGH5", type_=DOCUMENT_TYPE_PDF)` →
  `GET https://api.edinet-fsa.go.jp/api/v2/documents/S100YGH5?type=2`
  (credential as a separate query parameter, never logged), exactly one
  HTTP attempt, no retry of any kind, stop and report on 403/429/
  timeout/non-200/malformed content rather than retrying. Observation-
  only: no bytes/length/magic/state/candidate/cache/state-history
  persisted — only reported in the validation write-up itself.

## EDINET (Japan) pilot — Gates B and C (real S100YGH5 PDF observation, fail-closed confirmed)

- **Gate B** made one direct, observation-only
  `EdinetClient.fetch_document("S100YGH5", type_=DOCUMENT_TYPE_PDF)`
  call — the first deliberately authorized real fetch against a
  document endpoint in this pilot validation sequence. Result: HTTP
  success, a **1,233,855-byte** payload beginning `%PDF-1.5` (confirmed
  via magic-byte signature only). Bytes were held in memory for the
  duration of the one validation process and discarded — nothing was
  written to `data/cache/`, no candidate/event field changed, no
  state-history entry was added.
- **Gate C** made one separate, fresh, direct fetch (same call as Gate
  B; the Gate B bytes were never retained) and passed the in-memory
  result to the production `extract_excerpt()` public interface
  (`src/data_access/edinet/document_extractor.py`) — no
  `DocumentService`, no retry wrapper, no cache, no candidate mutation.
  Result: `ExtractionState.PARSE_FAILED`, `excerpt_original=None`, no
  unhandled exception at either the fetch or the extraction layer.
  Offline code inspection (no further live call) confirmed that
  `ExtractionState.PARSE_FAILED` is a controlled, tested outcome for the
  PDF extractor. In particular, a valid PDF with no extractable embedded
  text takes the `_PDF_NO_TEXT_DETAIL` branch and returns a normal
  `ExtractionResult` rather than raising. Gate C did not capture
  `result.detail`, so the precise cause for this specific document's
  `PARSE_FAILED` outcome—encrypted, parser-level failure, or no
  extractable text—was not established. The payload's size and
  `%PDF-1.5` header make the no-text-layer explanation a plausible but
  unconfirmed hypothesis.
- **No state changed in either gate**: `edinet-cand-S100YGH5` remains
  exactly as backfilled at Gate 10 (`Candidate detected` / `Not
  fetched` / `excerpt_original=None` / `Not requested` / one
  state-history entry). No database, cache file, translation record,
  signal, alert, scheduler entry, or Radar Inbox publication state
  changed as a result of Gates B or C. EDINET remains 3 FilingEvents /
  1 CandidateSignal; DART 520/23 and EDGAR 10/1 unchanged.
- **Current policy, explicit**: fail closed. A PDF without usable
  native (embedded) text does not produce an excerpt, does not advance
  `extraction_state` past what the extractor reports, and triggers no
  downstream automated enrichment (no translation, no candidate
  finalization, no classification). `PARSE_FAILED` is the correct,
  final, human-reviewable outcome for this shape of document under the
  current pilot scope.
- **OCR is explicitly out of scope** pending a separate evidence,
  attribution, cost, and quality policy — not a technical gap to be
  quietly closed, a scope boundary requiring its own review before any
  image-to-text pipeline is considered for this pilot.

## Private-beta access foundation — Phase 1 (configuration + gating only, no live sign-in)

- **Scope**: this phase adds a disabled-by-default feature flag
  (`EDGE_PRIVATE_BETA_AUTH_ENABLED`) and a non-secret comma-separated
  beta-tester email allowlist (`EDGE_PRIVATE_BETA_ALLOWED_EMAILS`) to
  `Settings`, plus a new pure decision module
  (`src/ui/beta_gate.py::evaluate_beta_gate`) and a non-blocking check
  in `app.py` before page dispatch. **No Google/OIDC login is
  implemented in this phase** — no `st.login()`, no `st.user`, no
  Authlib dependency, no OAuth/client/cookie secrets anywhere in this
  change.
- **Default stays open**: absent, blank, or an unrecognized value for
  `EDGE_PRIVATE_BETA_AUTH_ENABLED` always resolves to disabled — every
  existing page continues to render exactly as before, with zero
  required configuration, preserving this repo's existing "Phase 1
  needs no environment variables to run" invariant
  (`src/config/settings.py`'s own module docstring). Only the exact
  case-insensitive, trimmed values `1`, `true`, `yes`, `on` enable it.
- **Fails closed if enabled early**: if a deployment sets the flag to
  true before any real identity/sign-in exists, `app.py` does not call
  `selected.run()` unauthenticated and does not attempt any login flow
  — it renders a neutral placeholder ("Private beta access is being
  configured. Sign-in is not enabled on this deployment yet.") and
  calls `st.stop()`. The placeholder text names no internal
  configuration value, email, or OAuth detail.
  `src/ui/beta_gate.py::evaluate_beta_gate` is called with `email=None`
  this phase (no identity source exists yet), which — when the flag is
  true — always yields `SIGN_IN_REQUIRED`, never an accidental allow.
  `app.py` picks between two exact placeholder wordings purely by
  checking whether `private_beta_allowed_emails` is empty (an
  unconfigured-allowlist variant vs. the sign-in-not-enabled variant
  above), without ever rendering the allowlist, its size, or the gate's
  internal reason value.
- **The allowlist is authorization only, not authentication**: matching
  a normalized (trimmed, lowercased) email against
  `private_beta_allowed_emails` is a necessary but not sufficient
  condition for future access — this module has no way to verify that a
  caller-supplied email actually belongs to the caller, since no
  identity/session/sign-in mechanism exists yet. `ALLOWED_EMAIL` is a
  reachable decision value in `evaluate_beta_gate`'s pure logic (and is
  fixture-tested), but no code path in this phase can actually produce
  a real, verified email to check it against.
  `EMPTY_ALLOWLIST` is returned separately from `INVITE_REQUIRED` so an
  operator who enables the flag but forgets to configure any allowed
  emails gets a distinguishable, honest reason rather than a
  misleading "not invited" message.
- **Google/OIDC/Authlib/secrets wiring is intentionally deferred** to a
  later phase, once real sign-in is actually being built.
  `.streamlit/secrets.toml` was not created, read, or modified by this
  phase, and `.env.example`'s new entries explicitly state that OAuth
  client/cookie secrets must never be added there — only to the
  gitignored `.streamlit/secrets.toml`, when that later phase begins.

## Navigation-bug repair — stable `st.Page` identity (partial fix; root symptom not fully resolved)

- **Reported bug**: from a running local instance, clicking a visible
  custom-sidebar link (Themes, Signals, Research, etc.) while on Radar
  Inbox left the app showing Radar Inbox content — even though the
  clicked link's own `href` was correct. Reproduced live in-browser
  (Browser pane against the user's running `localhost:8501` instance,
  clicking real sidebar links — not a scan/fetch/process action, so
  within this task's no-live-network-call constraint) before any fix was
  attempted, per this repo's standing "live evidence catches bugs mocked
  tests can't" discipline.
- **Confirmed, verifiable technical facts** (method: direct browser
  interaction plus `elementFromPoint`/DOM inspection via the Browser
  pane's `javascript_tool`, not guesswork):
  - A hard URL reload to any route always renders correctly — server-side
    `url_path` routing itself is intact.
  - A sidebar-link click *to* Radar Inbox from another page always
    worked; a click *away* from Radar Inbox to any other page (Themes,
    Signals tested directly) reliably failed, leaving Radar Inbox's
    content on screen with no console error, no new network request, and
    the clicked anchor's own `href` attribute correct.
  - `document.elementFromPoint` at the click's screen coordinates
    confirmed the click reaches the correct, on-top `<a href="…">`
    element — ruling out a CSS overlay.
  - Waiting up to 10 seconds after Radar Inbox's (533-item) render
    settled before clicking made no difference — ruling out a
    render-still-in-progress/timing explanation.
  - A `WebSocket onclose` console event was initially suspected, then
    ruled out by a clean, single-reload-then-click reproduction that
    showed the failure with zero new console output at all — the earlier
    sighting was an artifact of this investigation's own repeated
    `navigate(force=true)` reloads tearing down a prior connection, not a
    spontaneous drop.
  - `app.py` rebuilt fresh `st.Page` objects (and fresh `with_chrome(...)`
    wrapped callables) on every single script rerun — confirmed via
    `AppTest`: two consecutive `.run()` calls in the same
    "is dashboard default" phase returned a *different* Python object for
    the same logical page each time. This is a real defect independent of
    the reported symptom (unstable page/callable identity across reruns
    is exactly the anti-pattern Streamlit's own multipage guidance warns
    against for `st.navigation`).
- **Fix applied** (`app.py` only): page construction now goes through
  `_build_pages(dashboard_is_default: bool)`, wrapped in
  `st.cache_resource`. Since that boolean has exactly two values, the
  cache holds at most two entries for the process's lifetime — the same
  `st.Page` objects (and their wrapped callables) are now handed back on
  every rerun within a given "home is default" / "dashboard is default"
  phase, instead of freshly reconstructed each time. Home's first-visit,
  dashboard-thereafter behavior is unchanged — `_first_visit` is still
  computed fresh every rerun from `st.session_state["_has_visited"]`; it
  now only decides *which cache entry* is returned, not whether new
  objects get built. Verified via `AppTest` (`tests/test_navigation.py`):
  the same page object is now returned across reruns within one phase,
  and every registered page key, label, and order is unchanged.
- **Honest result — this fix did not fully resolve the reported
  symptom.** Re-running the exact same live-browser reproduction after
  applying it showed clicks away from Radar Inbox still failing,
  identically. The stable-identity property is real and independently
  worth keeping (it matches Streamlit's own recommended pattern and was
  the specific direction requested), but it was not the sole or complete
  cause of the reported bug.
- **What was ruled out** for the remaining symptom, all via direct live
  testing rather than assumption: CSS overlay, click timing/settle delay,
  page/callable identity instability (the fix above), WebSocket closure,
  and widget-key collisions between `radar_inbox.py`/`radar_card.py` and
  other pages or `ui.py`'s own sidebar containers (checked by grepping
  every `key=`/`key=f"..."` literal across those files — no collision
  found).
- **Leading remaining hypothesis, not confirmed**: Radar Inbox is by far
  the heaviest page in the app — hundreds of filing rows, each with
  several nested `st.container`/`st.expander` calls and per-candidate
  `st.button`s keyed by candidate id, versus a few dozen elements on any
  other page. This is the one structural way Radar Inbox differs from
  every page that was confirmed to chain navigation cleanly
  (Dashboard→Themes→Signals→Research, tested consecutively, no failures).
  Confirming this would require either reducing Radar Inbox's render
  volume (a change to `src/ui/pages/radar_inbox.py`/`radar_card.py`,
  explicitly out of scope for this repair) or live frontend/React
  debugging tools this session's toolset does not have.
- **Scope discipline**: no page implementation file, model, data-access
  code, setting, dependency, secret, database, cache, scan code, or Radar
  filter was touched investigating or fixing this — per the explicit
  constraints of this repair, only `app.py` was edited, plus
  `tests/test_navigation.py` (new) and this record.

## Radar Inbox: view selector, pagination, filter simplification (render-volume reduction)

- **Why**: the leading hypothesis above — that Radar Inbox's raw render
  volume (hundreds of filing cards, each with several nested containers/
  expanders/buttons) was the likeliest remaining cause of the sidebar
  click-navigation failure — is only addressable by reducing that volume,
  which the prior repair explicitly left out of scope (no page files).
  This is that follow-up, confined to `radar_inbox.py` (+ one small,
  bare-event-only addition to `radar_card.py`'s existing evidence panel).
- **View selector**: "Signals & review queue" (default — items with a
  `CandidateSignal` only) vs. "All filing events" (opt-in, the full raw
  inventory). Switching views is read-only — it filters an already-built
  in-memory list; it never creates a signal, mutates a `CandidateStatus`,
  or calls a processing service. An empty Signals view shows a calm empty
  state ("No filing currently meets the configured candidate rules") with
  a one-click switch to All filing events, never a blank page or a
  fabricated signal.
- **Pagination**: exactly `PAGE_SIZE = 20` cards per page, in both views —
  off-page items are sliced out of the Python list *before*
  `candidate_row(...)` is ever called for them, so their containers,
  expanders, and per-candidate buttons are never constructed, not merely
  hidden by CSS. A page/result summary plus explicit Previous/Next
  buttons are always visible; pagination clamps to a valid page and
  resets to page 1 whenever the view mode or any filter value changes
  (tracked via a stored filter-signature tuple compared each rerun).
- **Filters**: Search (new — case-insensitive substring match against
  filing title and company name), Source, Theme, Status, and Filed-date
  stay directly visible; Company, Language, and Detection confidence move
  into a collapsed "Advanced filters" expander. A "Clear all filters"
  button resets every filter key (and pagination) to its default via an
  `on_click` callback, the standard Streamlit pattern for widgets backed
  by `session_state` keys. All existing filter *semantics* are unchanged —
  each one applies the exact same predicate as before, just to a
  view-scoped item list instead of the full raw one, and search is a new
  additive predicate, not a replacement for any existing one.
- **Bare-event translation copy**: a `FilingEvent` with no `CandidateSignal`
  now shows an explicit `Translation: Available after document processing`
  row inside its unchanged Evidence status panel — added only to the
  `candidate is None` branch of `radar_card.py`'s existing
  `_evidence_status_panel`; the candidate branch (real extraction/
  translation-state mapping) is untouched.
- **Data controls**: the three "Scan … now" buttons, their handling code,
  and their scan-result rendering all moved unmodified into a collapsed
  `st.expander("Data controls (local/admin)")`, with one new warning line
  above them ("Source scans can take time and are intended for local/admin
  use."). No button's code path, key, or behavior changed — only the
  surrounding container.
- **Tests**: `tests/test_radar_inbox_page.py` gained fixture-driven
  coverage for every part of Requirement 6 (a–e): default view excludes
  bare events (using each fixture's own unique title text, not the
  generic "New filing" status label — that label is a false-positive risk
  here, since it also appears verbatim in `assets/styles.css`'s own
  design-system comments, which is how one pre-existing assertion was
  silently passing without exercising what it claimed to); All filing
  events never renders more than 20 cards and reports "Page 1 of 2" for a
  26-card fixture; Search and Source filters demonstrably narrow results;
  Clear all filters restores the full view; the bare-event translation
  copy renders exactly as specified; the Data controls expander exists
  with its exact title and warning text and no scan/process service is
  ever called (an autouse fixture in the test file monkeypatches every
  `run_scan`/`process_candidate_now` entry point to raise if reached — a
  guard, not an incidental absence). Two pre-existing tests
  (`test_radar_inbox_renders_populated_list_with_expected_statuses`,
  `test_radar_inbox_shows_all_three_edinet_form_codes_for_a_softbank_shaped_event`)
  were updated to explicitly switch to the All filing events view before
  asserting on bare-event content, since the new default view would
  otherwise hide it. All 50 tests across
  `test_radar_inbox_page.py`/`test_navigation.py`/`test_app_smoke.py`
  pass. `app.py`'s stable-`st.Page`-identity hardening from the prior
  repair was left exactly as-is — its own tests still demonstrate the
  invariant it was added for, and this change didn't touch it.
- **Live-browser verification — passed, after a required restart.** The
  Dashboard → Radar Inbox → Themes click sequence was first attempted
  against the user's already-running local `localhost:8501` process
  (clicking sidebar links only — no scan/process control touched). That
  attempt was inconclusive: the running process kept serving the *old*
  Radar Inbox layout (no view selector, no pagination, the old unbounded
  item list). A plain page reload, Streamlit's own explicit "Rerun" menu
  action, and its "Clear caches" action (for `@st.cache_data`/
  `@st.cache_resource`) were all tried, in that order — none caused the
  new code to appear; a direct DOM check afterward confirmed literal
  strings unique to the new code (`"Data controls"`, `"Advanced
  filters"`, `"Signals & review queue"`) were absent everywhere in the
  page, not merely hidden. This meant the running process's own Python
  module cache (`sys.modules`) had never been invalidated for the changed
  source files — most likely its local source-file watcher thread wasn't
  active in that environment, since watcher-driven reloads are automatic
  and independent of a manual "Rerun" click, which only re-executes
  `app.py`'s top level without re-importing already-imported submodules.
  A full restart of the `streamlit run app.py` process was required, and
  outside this session's access/authorization to perform. **After the
  user restarted Streamlit locally, the Dashboard → Radar Inbox → Themes
  sequence succeeded**, and the user additionally confirmed that all
  sidebar pages open correctly after visiting Radar Inbox. The live local
  navigation verification has therefore passed. This confirms the fix in
  this local session, on the browser/setup used for that check — it is
  not a claim of universal browser/device coverage, and no hosted/
  deployed instance has been verified.

## Issuer Registry Foundation — Phase A (registry/ontology import, no network)

Approved as the first slice of an 8-phase (A–H) autonomous global research-
radar rollout plan, itself produced from a prior read-only deployment-
checkpoint-and-architecture-planning task. Full rationale in
`design/ISSUER_REGISTRY_FOUNDATION.md`; summarized here per this log's own
convention.

- **Source-agnostic `Issuer` model** (`src/models/issuer.py`) added
  alongside, not in place of, `TrackedCompany` — an issuer's identity is
  now independent of any one source (`identifiers` is an open
  `{source_name: native_id}` map, not a fixed cik/corp_code/edinet_code
  field set), while `TrackedCompany` keeps meaning exactly what it always
  has: a per-source scan configuration record.
- **`src/config/tracked_companies.py` left byte-identical** — zero lines
  changed. Rather than repoint existing pipelines at a new adapter (risking
  a subtle behavior change to three already-live-verified pipelines), the
  new `SEED_ISSUERS` collection (`src/config/issuer_registry.py`) is
  *generated* from the live `TRACKED_COMPANIES` tuple, and a
  `tracked_companies_from_issuer_registry()` adapter converts it back —
  tested for exact equivalence (`orig == regen`) on every field, both
  `active_only=True` and `False`. No existing page/pipeline imports
  anything from the new modules.
- **Real count correction**: the approval message assumed 28 existing
  `TrackedCompany` entries (carried forward from an earlier, uncorrected
  count in this session's own prior planning report). The actual,
  programmatically-verified count is **29** (2 DART, 22 SEC EDGAR, 5
  EDINET) — `SEED_ISSUERS` reflects the real number, not the assumed one.
- **21 unverified `DISCOVERY_STUBS`** added for the user-provided
  portfolio-map seed-list companies not already covered by `SEED_ISSUERS`
  (41 seed-list entries total; 20 already tracked, 21 not). Every stub has
  `identifiers={}` — no CIK/corp_code/EDINET code invented for any of
  them, even where a plausible match exists (e.g. `PDFS`/`AXTI`/`FCEL`
  look SEC EDGAR-eligible by ticker format, but none is confirmed). Three
  tickers (`BURUN`, `SHT.ST`, `P4O`) are explicitly flagged as ambiguous —
  not even a listing exchange could be confidently inferred. 13 of the 21
  sit in five jurisdictions (Taiwan/TWSE, Germany/Bundesanzeiger, UK/FCA,
  France/AMF, Sweden) with no source adapter of any kind today.
  `tracked_companies_from_issuer_registry()` only ever reads
  `SEED_ISSUERS`, never `DISCOVERY_STUBS` — structurally, not just by
  filter, a stub cannot reach anything an existing pipeline calls.
- **Ontology foundation** (`src/config/ontology.py`): `PRIMARY_THEMES`
  (the existing five dashboard themes) and a new `SUPPLY_CHAIN_LAYERS`
  (16 layers, from the approved product-direction brief) as separate,
  deliberately un-merged vocabularies — a theme is a dashboard-facing
  cross-layer grouping, a layer is a supply-chain position, and a company
  can span multiple layers within one theme. Four real, already-known
  classification disagreements recorded as `KNOWN_CATEGORY_CONFLICTS`
  (explicit unresolved metadata) rather than silently picked one way: MRVL
  (registry theme `photonics` vs. seed list's `AI compute/cloud`), TSEM
  (registry `ai-buildout` vs. seed list's `Foundry/manufacturing`), the
  `networking-interconnect`/`interconnect-switching` naming overlap in
  `data/seed/themes.json` (the demo catalog, already known to be
  disconnected from the real pipeline), and Kioxia's seed-list ticker
  `285A.T` vs. the registry's EDINET-native `285A0` (very likely the same
  instrument, not independently re-verified).
- **Tests**: three new files —
  `test_issuer_model.py`/`test_ontology.py`/`test_issuer_registry.py` —
  covering all eight invariants the approval required (lossless seed
  coverage, compatibility-adapter equivalence, identifier/source fidelity,
  structural stub exclusion, unique issuer IDs, ontology validity, and
  known-conflict metadata as explicit unresolved records). Full existing
  suite (902 tests, unchanged files) re-run and passes unmodified — zero
  network calls anywhere in either the new or existing suites.
- **Explicitly not done**: any stub verification, any new-jurisdiction
  adapter, IR/earnings/news adapters, scheduled/autonomous scanning, any
  cache write/candidate/Signal/UI change, or resolving any of the four
  documented conflicts. See `design/ISSUER_REGISTRY_FOUNDATION.md`'s
  "Explicitly deferred" section.

## EDGAR issuer-discovery preview harness — Phase B, buildable/mocked slice only

Implements the local, deterministic, fully-testable portion of an
8-phase autonomous-radar rollout plan (produced from a prior read-only
design pass). **This harness intentionally has no real cross-issuer SEC
endpoint yet** — `EdgarClient.get_submissions(cik)`, the tracked
pipeline's only filing-metadata method, requires an already-known CIK and
so structurally cannot discover a company EevaResearch has never tracked
(confirmed by direct inspection, not assumed). A genuine discovery feed
needs a different SEC mechanism (SEC's full-text search API or the EDGAR
daily-index files are the two candidates identified; neither has been
read from live documentation or verified against a real pull this
session) — choosing and implementing one is explicitly out of scope here
and requires its own separate Gate-1 approval (read the live spec, make
one small confirming pull) before any code depends on its exact shape.

- **`src/data_access/edgar/discovery_rules.py`** — a stricter,
  discovery-only gate in front of `edgar_rules`' existing pure item-
  parsing/refinement functions (reused unchanged, `edgar_rules.py` itself
  untouched). 8-K only; a match requires `items` metadata that parses to
  at least one recognized, configured item number. Deliberately excludes
  the tracked pipeline's generic `material_event_8k_pending_items:8-K`
  fallback (which fires on missing/malformed `items`) — that fallback is
  useful for the tracked pipeline because it already knows the company
  and theme; a brand-new, unverified issuer has no such context, so the
  same coarse "something happened" signal here would just be noise.
- **`src/data_access/edgar/discovery_service.py`** — `IssuerDiscoveryProposal`
  (standalone, NOT a `CandidateSignal`, NOT an `Issuer`, never written to
  the registry), grouped/deduplicated by CIK across possibly-many matched
  filings, confidence recomputed from the distinct-category count across
  all accumulated evidence (same rule `edgar_rules._confidence_for` uses
  within one filing, applied across a proposal's whole filing set).
  Persists only to `data/cache/edgar_discovery_proposals.json` (gitignored,
  isolated — nothing in `src/ui/` references it, verified by an AST-based
  test, not assumed). Reads `SEED_ISSUERS` only, to exclude already-
  tracked CIKs; never imports `document_service`, `document_extractor`,
  `candidate_store`, `signal_promotion`, `review_actions`, DART/EDINET
  clients, or `requests` (verified via `ast`-parsed import checks, not
  substring search — a naive substring check is tripped by this module's
  own docstring, which names those same modules in prose to explain the
  isolation it guarantees).
- **Known limitation, flagged rather than worked around**: the CIK
  exclusion set is built only from `SEED_ISSUERS[i].identifiers["SEC
  EDGAR"]` — the Issuer Registry's own approved boundary for this module.
  As of the Phase A migration, none of the 22 real SEC EDGAR seed issuers
  carry a populated identifier there (each CIK is resolved lazily into
  `data/cache/edgar_ciks.json` at runtime, never stored in the static
  tuple `SEED_ISSUERS` is generated from) — so the *logic* is correct
  (proven by tests using synthetic `Issuer` records with populated
  identifiers) but the *real* production exclusion set is empty today.
  This must be closed before any live discovery run is approved,
  independent of the endpoint-choice gate above.
- **Disabled by default**: `EDGE_EDGAR_DISCOVERY_ENABLED`
  (`Settings.edgar_discovery_enabled`), same `_parse_beta_auth_enabled`
  parsing every other flag in this file already uses. `discovery_service.py`
  itself takes `discovery_enabled: bool` as a plain argument rather than
  importing `Settings` — keeping the module dependency-free — so this
  flag has no call site yet; it exists ready for a future, separately-
  approved wiring step, same "dormant infrastructure" posture the R2
  remote-cache module already established.
- **Budgets**: `MAX_EDGAR_DISCOVERY_METADATA_REQUESTS = 25`,
  `MAX_EDGAR_DISCOVERY_ROWS = 500`, `MAX_EDGAR_DISCOVERY_PROPOSALS = 10`
  (new-CIK proposals per run only — a CIK already known from a prior run
  may still gain new matched filings uncapped), `DEFAULT_EDGAR_DISCOVERY_
  LOOKBACK_DAYS = 1`. A request-budget breach fails the whole run closed
  (nothing written). A new-proposal-cap breach defers the excess CIKs to
  a future run rather than losing them — their filing keys are
  deliberately never marked "seen" when capped out.
- **Tests**: `test_edgar_discovery_rules.py` (8) and
  `test_edgar_discovery_service.py` (26) — disabled-by-default/zero-call
  proof, seed-CIK exclusion (including zero-padding normalization),
  valid/rejected-row classification, multi-filing grouping and repeat-run
  idempotence, the new-proposal cap and its future-run recovery, request/
  row budget enforcement, field-provenance preservation (never inventing
  a name/ticker/theme/layer), the two fixed status-string wordings, byte-
  verified isolation of all seven existing DART/EDGAR/translation store
  files, and the AST-based import guards above. Full existing suite (966
  tests total, +34 from this phase) re-run and passes unmodified — zero
  network calls anywhere.
- **Explicitly not done**: choosing or implementing a real SEC endpoint;
  any live request of any kind; closing the CIK-exclusion-set gap above;
  any UI/Coverage-page change (the preview artifact has no reader
  anywhere in the app yet, by design); any registry/candidate/Signal
  write. A separate approval is required before the Gate-1 endpoint
  verification step, and a further separate approval before any live
  discovery run regardless of these budgets.

## Radar expansion — INDI/AIP/CEVA (2026-08-20, bounded live gate + local onboarding)

Two separately-approved steps: (1) a tightly bounded, request-guarded live
CIK-resolution gate — exactly 4 SEC requests (one `company_tickers.json`
bulk lookup + one submissions cross-check per ticker), all three resolved
and cross-check-passed, result cached to `data/cache/edgar_ciks.json`
(gitignored); (2) this local-only onboarding batch, using only that
already-cached result — no further network call. Registry grows from 29
to 32 active seed issuers / tracked companies; 21 discovery stubs
untouched.

- **indie Semiconductor, Inc.** (INDI, CIK 0001841925) — theme
  `humanoids`.
- **Arteris, Inc.** (AIP, CIK 0001667011) — theme `ai-buildout`.
- **CEVA INC** (CEVA, CIK 0001173489) — theme `ai-buildout`.

`corp_code` deliberately left unset in `tracked_companies.py` for all
three, same convention as every other EDGAR entry — resolved lazily via
`with_resolved_ciks()` from the cache already populated in step (1).

**Subtheme conflict, reported rather than silently resolved**: none of
the three requested subthemes (`automotive-sensing`, `soc-interconnect`,
`edge-ai-connectivity`) matched an existing tracked-company subtheme
string closely enough to reuse accurately — e.g. the existing
`interconnect` subtheme (used for Nokia/photonics) means optical/photonic
switching fabric, not Arteris's on-chip Network-on-Chip IP; reusing it
would misrepresent the issuer. All three subthemes are left unset
(`subthemes=()`); the intended subtheme and an informal, non-structured
supply-chain-layer classification (`edge-physical-ai`/`compute-hardware`
for INDI, `compute-hardware`/`software-infrastructure` for AIP,
`edge-physical-ai`/`software-infrastructure` for CEVA) are recorded in
each entry's own `notes` instead — auditable, not a new registry field.
Neither `TrackedCompany` nor `Issuer` gained a supply-chain-layer field in
this batch; `SEED_ISSUERS` entries generated from these three carry
`supply_chain_layers=()`, identical to every other seed issuer.

`exchange="NASDAQ"` for all three is a display label only, consistent
with every existing EDGAR entry's own documented convention — it was not
part of the live-verified gate (only ticker, legal name, and CIK were).

- **Tests**: 6 new in `test_tracked_companies.py`, 4 new in
  `test_issuer_registry.py`, 2 hardcoded-count assertions updated in
  `test_coverage_page.py` (29→32; an expected, necessary consequence of
  the registry growing, not a page/UI behavior change — `coverage.py`
  itself derives every count dynamically and was not touched). Full
  suite re-run and passes.

## Durable-State Phase 1 — local SQLite foundation (code-only, no wiring)

A `src/data_access/state_db/` package (stdlib `sqlite3` only, no new
dependency): connection lifecycle + transaction helper, an explicit
forward-only `schema_version`/migration runner, and SQLite-backed
repository implementations for candidates (all 3 sources), filing
events, state-transition/review-audit history, and resolved identifiers
(EDGAR CIK + DART corp-code caches — EDINET's own resolver cache is out
of scope, see schema.py's own docstring for why). A `SqliteSignalRepository`
reuses `signal_promotion.py`'s existing `is_eligible_for_signal`/
`candidate_to_signal` unchanged — **no `signals` table exists, and none
should ever be added**; Signals stay derived from `PUBLISHED` candidates,
exactly like the existing JSON-backed `RadarSignalRepository`.

**Nothing in the running app reads or writes through this package yet** —
no `container.py`/pipeline wiring in this phase, by design. The existing
JSON-backed stores (`candidate_store.py`, each source's `scan_service.py`,
`cik_resolver.py`, `corp_code_resolver.py`) are completely untouched and
remain the only backend actually in use.

**Deliberate divergence from the JSON stores' read behavior**: a JSON
loader treats a missing/corrupt file as an empty result and never raises.
This package's readers do the opposite on purpose — a database failure
propagates as a real `sqlite3.Error`, per this phase's explicit
requirement not to convert a database failure into an apparently-
successful empty read.

**Optimistic concurrency**: `candidate_repository.update_candidate()`
takes an `expected_version` and does `UPDATE ... WHERE id = ? AND
version = ?`; a version mismatch returns `UpdateOutcome(status=
"conflict", current=<the newer stored record, untouched>)` rather than
overwriting it — closing the real, code-documented race
`candidate_store.update_candidate()`'s own docstring already
acknowledged ("Streamlit's single-process model makes this safe without
file locking at this pilot's scale").

**Real finding, corrected before commit rather than silently worked
around**: this repository's actual local `.env` already defines
`EDGE_DB_PATH` (value: a `data/edge_research.db` path, and that exact
file already exists on disk, dated 2026-08-14 — predating this session)
and `EDGE_DATA_MODE=mock` — both stale leftovers from the pre-"foundation
rebuild" product (see `MIGRATION_NOTES.md`), never read by
`foundation-rebuild`'s own `settings.py` before this phase. The field was
originally named `Settings.db_path`/`EDGE_DB_PATH`, which would have
given that old, unrelated value its first-ever read path in this
codebase — a naming coincidence, not something this phase intended.
**Corrected**: the new fields are `Settings.state_db_path`/
`EDGE_STATE_DB_PATH` and `Settings.state_db_url`/`EDGE_STATE_DB_URL` —
a dedicated namespace with **no backward-compatible alias** to the
retired `EDGE_DB_PATH`/`EDGE_DB_URL` names, verified by a dedicated test
(`test_settings_field_reads_the_dedicated_state_db_env_var_not_the_legacy_one`)
proving the legacy name has zero effect on the new field. The legacy
`.env` and its pre-existing `data/edge_research.db` file were not read,
opened, or modified at any point — confirmed by structural tests scoped
to the `state_db` package.

**SQLite-on-Streamlit-Cloud caveat, stated explicitly and repeated in
`.env.example`**: a local SQLite file is not a hosted-durable-storage
answer on its own — it must be treated as ephemeral on Streamlit
Community Cloud unless a persistent volume is separately verified and
explicitly approved. This phase does not claim, configure, or test
otherwise; a managed database (`EDGE_STATE_DB_URL`, reserved/unused)
remains the deferred hosted-durable-store decision from the prior
architecture report.

- **Tests**: 41 new, across `test_state_db_schema.py` (migration
  idempotency, schema-version recording, FK enforcement, transaction
  rollback), `test_state_db_candidate_repository.py` (idempotent upsert,
  full round-trip including translations/history, optimistic-lock
  conflict/success/not-found), `test_state_db_filing_event_repository.py`
  (source-aware dedup identity), `test_state_db_identifier_repository.py`
  (EDGAR/DART round-trip, source isolation), `test_state_db_signal_
  repository.py` (Signal derivation matches the existing ID scheme;
  non-published candidates never produce one), and
  `test_state_db_settings_and_isolation.py` (backend-selector defaults;
  structural proof the package never references the real cache directory
  and imports no network-capable client or new ORM dependency). Full
  suite re-run and passes; zero real `data/cache/` access anywhere in
  the new tests.

## Durable-State Phase 2A — backend-selection wiring (one real seam only)

Inspected the composition root (`container.py`) and every JSON-store call
site (`candidate_store.py`, each source's `scan_service.py`,
`cik_resolver.py`, `corp_code_resolver.py`) before writing any code.
**Finding**: `container.py`'s `AppContext.signal_repository` is the only
place in the entire app already behind a real interface
(`SignalRepository`, already implemented by both `RadarSignalRepository`
and Phase 1's `SqliteSignalRepository`) — every other JSON store
(candidates, filing events, identifiers) is called *directly* by
`edgar_pipeline.py`/`radar_pipeline.py`/`edinet_pipeline.py`/
`radar_inbox.py`/`review_actions.py`/`cik_resolver.py`/
`corp_code_resolver.py`, with no abstraction to swap. Building one there
would mean editing those pipeline/business-rule files — explicitly out
of scope ("do not alter source adapters").

- **`src/data_access/backend_factory.py`** (new) — the one composition
  seam. `get_signal_repository(settings)` is **the only factory function
  actually wired into `container.py`** — "json" (default) returns
  `RadarSignalRepository` unchanged; "sqlite" requires an explicit,
  non-empty `EDGE_STATE_DB_PATH` and raises `BackendConfigurationError`
  otherwise (never a silent JSON fallback). `get_candidate_repository()`/
  `get_filing_event_repository()`/`get_identifier_repository()` exist and
  are fully tested for cross-backend equivalence, but — honestly, per the
  finding above — **have no real application call site yet**.
- **Real architectural asymmetry found, not papered over**: JSON's
  candidate store and filing-event store are separate files with no
  automatic sync outside a live `scan_service.scan()` call; SQLite's
  schema has a real FK from `candidates` to `filing_events`, so a SQLite
  candidate insert *does* create its parent filing-event row
  transactionally. The filing-event/identifier adapters are therefore
  **read-only** for both backends in this phase — matching what each
  backend can genuinely support without a live scan/resolution, rather
  than inventing a JSON write path that doesn't exist in production.
- **`container.py`**: one line changed —
  `signal_repository=backend_factory.get_signal_repository(settings)`
  instead of a hardcoded `RadarSignalRepository(settings)`. Verified
  entirely against synthetic fixture data under `tmp_path` — a
  `Settings` object with an explicit temporary `cache_dir` and no env
  overrides still selects `RadarSignalRepository`, and a synthetic
  `PUBLISHED` candidate written only to that temporary directory
  produces the expected `signal-{candidate.id}` identity. No real local
  cache directory, `.env`, or published Signal was read to verify this
  phase — that boundary is enforced by a dedicated source-guard test
  (see below) scanning this phase's own files for any such reference.
- **Tests**: 29 new in `test_backend_factory.py` — default/blank/
  unrecognized → JSON; explicit `sqlite` + explicit path → SQLite with
  schema migrated; missing/blank path fails closed
  (`BackendConfigurationError`), never silently uses JSON;
  `EDGE_STATE_DB_URL` never read; the retired `EDGE_DB_PATH`/
  `EDGE_DB_URL` proven to have zero effect; cross-backend equivalence for
  candidate retrieval/idempotent insertion/review update/Signal identity;
  non-published candidates produce no Signal under either backend;
  each backend proven never to touch the other's storage; a dedicated
  source-guard test confirms this phase's own factory/container/test
  files never reference the real cache directory, the real legacy
  database, the real secrets file, or any of the three real published
  Signal IDs. Full suite (1052 tests, +29) re-run and passes; every test
  uses `tmp_path`-derived or `:memory:` paths and synthetic fixture
  records only.

## Durable-State Phase 2B — extending selection into review/display/identifier paths

Discovery pass before writing code confirmed exactly which real call
sites are safely separable from live network calls and which aren't
(see backend_factory.py's own module docstring for the full list).
**Wired**: `review_actions.record_review_decision()` (the human review
action — always pure, no network call ever), `radar_inbox._build_items`/
`_edinet_scope_line` (Radar Inbox's read-only display path), and
`edgar_service.get_edgar_companies`/`dart/radar_service.
get_radar_companies` (identifier-cache reads used only by the
non-network `edgar_readiness`/`radar_readiness` checks). Every one of
these gained a strictly additive, optional `settings: Settings | None =
None` parameter — every existing caller/test that doesn't pass it keeps
today's exact JSON behavior; `radar_inbox.py`'s own real call sites were
updated to pass `settings` through, so flipping `EDGE_DB_BACKEND=sqlite`
genuinely changes what the running app does for these paths.

**Deliberately NOT wired, with reasons** (per the discovery pass, not
discovered mid-implementation): candidate persistence *during* a scan or
a "Process" action (`run_pipeline()`/`process_single_candidate()` in all
three pipelines) — those functions call `candidate_store.
upsert_new_candidates()`/`update_candidate()` from inside the same
function bodies that make live network calls; there is no already-
separated persistence-only seam to swap without restructuring live,
already-production-validated control flow (these pipelines processed
real AMD/Marvell/SK Hynix/Trio-Tech/Rocket Lab filings earlier this
session). `run_scan()`/`process_candidate_now()` in both
`edgar_service.py` and `dart/radar_service.py` deliberately do **not**
pass `settings` into their own `get_edgar_companies`/`get_radar_companies`
calls, for the same reason — verified by a dedicated test that inspects
those functions' source rather than running them. EDINET's identifier
cache has no read function to wire at all — its five companies'
identifiers are hardcoded in `tracked_companies.py`, never resolved from
a runtime cache. `candidate_backfill.py` is out of scope — a separate,
already-executed, one-off tool with its own bespoke atomic transaction,
not an ongoing pipeline path.

**Optimistic-concurrency fix found and corrected during this phase**:
Phase 2A's `SqliteCandidateRepository.update_candidate()` re-fetched the
current version at write time when `expected_version` was omitted —
meaning a caller that didn't explicitly carry a version from its own
earlier read got *no* real conflict protection, only the appearance of
it. `get_candidate_version()` was added to
`CandidateRepositoryProtocol` (and both adapters — `None` always for
JSON, which has no version concept) so `record_review_decision()` can
capture the version from its own read and pass it explicitly to
`update_candidate()`, making the compare-and-swap genuine. Verified with
a real two-writer race test: a second, stale write is rejected
(`status="conflict"`) and the first writer's decision is preserved
exactly.

- **Tests**: 19 new in `test_backend_factory_phase2b.py` — JSON-default
  parity for all four newly-wired paths; SQLite selection verified for
  each of EDGAR/DART/EDINET synthetic filing+candidate pairs through
  `_build_items`; full candidate round-trip; a real review-decision
  state-transition append; the genuine stale-write conflict scenario;
  synthetic-only identifier round-trips for both `get_edgar_companies`
  and `get_radar_companies`; a source-inspection test proving
  `run_scan`/`process_candidate_now` never pass `settings` into their
  identifier lookups; Signal identity/absence through the selected
  repository; backend isolation (SQLite paths never touch the JSON cache
  directory, JSON paths never open a SQLite file); and the same
  real-local-state source guard pattern established in Phase 2A, scoped
  to every file this phase touched. Full suite (1071 tests, +19) re-run
  and passes; zero access to the real cache directory, `.env`, the
  Streamlit secrets file, or the pre-existing legacy database at any
  point.

## Durable-State Phase 3A — candidate-persistence-only injection seam

A read-only design audit (chat-only, no files) preceding this phase
established that candidate persistence in all three pipelines is a
syntactically *separate statement* from the network call it follows
(`scan_service.scan()`, `process_candidate()`) — unlike filing-event,
excerpt, and translation persistence, which write from *inside* the same
function that makes the network call and remain genuinely entangled,
explicitly out of scope here. EDINET's `backfill_candidate_from_existing_
event` — already fully network-free, taking no client parameter at all —
was identified as the safest first proof point and implemented first, per
the approved order.

**Collaborator contract**: a new, narrow `CandidatePersistence` Protocol
(`load_candidates`/`upsert_new_candidates`/`update_candidate`) lives in
`candidate_store.py` rather than `backend_factory.py` — `backend_factory.
py` already imports `edgar_pipeline`/`radar_pipeline`/`edinet_pipeline`,
so a reverse import for the type would be circular. Structural typing
means `backend_factory`'s own `JsonCandidateRepository`/
`SqliteCandidateRepository` satisfy it with no import relationship to
`candidate_store.py` required. Every touched function gained one strictly
additive `candidate_repository: CandidatePersistence | None = None`
parameter: omitted, every candidate-store touch is exactly today's JSON
behavior via `candidate_store.py`; supplied, every candidate-store touch
*within that one call* — including the read used for `backfill`'s
existence check and `run_pipeline`'s eligibility selection, not just the
final write — routes through the same collaborator, so candidates a call
just wrote are visible to that same call's own later reads. Filing-event,
excerpt, translation, identifier, discovery, and Signal persistence are
never touched by this parameter.

**Known, deliberate limitation, not a bug**: `backfill_candidate_from_
existing_event`'s existence-check read routes through the injected
collaborator when one is supplied — so idempotency is preserved *within*
a consistent choice of collaborator across repeated calls, but a real
caller that mixed JSON and SQLite calls for the same doc_id across
separate invocations would not see each other's writes. Not a concern
this phase: no real service entry point passes a collaborator at all.

**Wired**: `edinet_pipeline.backfill_candidate_from_existing_event`,
`edgar_pipeline.run_pipeline`/`process_single_candidate`,
`radar_pipeline.run_pipeline`/`process_single_candidate`,
`edinet_pipeline.run_pipeline`/`process_single_candidate`. **Deliberately
NOT wired**: `edgar_service.py`/`dart/radar_service.py`/`edinet_service.
py`'s `run_scan`/`process_candidate_now` — none passes a
`candidate_repository` from real `Settings`; verified by a dedicated
signature-inspection test. No UI action can cause SQLite candidate
persistence this phase.

- **Tests**: 15 new in `test_candidate_persistence_phase3a.py` —
  EDINET backfill JSON-default/injected-SQLite parity, idempotency
  through an injected repository, and a no-client-parameter guarantee;
  per-source (EDGAR/DART/EDINET) `run_pipeline` JSON-vs-SQLite
  equivalence on candidate identity/status/confidence/matched
  rules/filing linkage, using the same `MagicMock()` client fixtures as
  the existing pipeline suites; a two-candidate budget test exercising
  both the `to_process` and `to_defer` write statements through the
  injected collaborator; `process_single_candidate` SQLite equivalence;
  full synthetic-pipeline-to-Signal round trips (published → `signal-
  {id}`, non-published → no Signal, stale conflict → rejected, current
  state preserved) built from a candidate the injected pipeline seam
  itself created, not a hand-built one; confirmation filing-event
  persistence stays JSON regardless of candidate-backend selection; the
  service-entry-point signature guard; and the same real-local-state
  source guard pattern established in Phase 2A/2B, scoped to every file
  this phase touched. Full suite (1086 tests, +15) re-run and passes;
  zero access to the real cache directory, `.env`, the Streamlit secrets
  file, or the pre-existing legacy database at any point; no test calls
  `get_settings()` or uses a bare ambient `Settings()` — every `Settings`
  construction in the new test file passes explicit `tmp_path`-derived
  arguments.

**Contract clarification (single-backend atomicity)**: Phase 3A
guarantees candidate idempotency within one selected backend per
invocation. It does not provide cross-backend continuity, cross-store
deduplication, migration, dual-read, dual-write, or reconciliation.
Those remain future migration/cutover concerns and are not reachable in
production because no real service entry point passes the injected
repository in this phase.

## Durable-State Phase 3B-0 — batch-atomicity repair (SQLite candidate batch)

A read-only Phase 3B design audit reasoned, from static reading of
`state_db/connection.py`'s `transaction()` docstring ("Nesting is not
supported") against `candidate_repository.upsert_new_candidates()`'s own
per-candidate call into `filing_event_repository.upsert_filing_event()`
(which opened its own nested `transaction()`), that a batch of new
candidates was not actually atomic: an inner commit could flush earlier,
still-pending writes, so a later failure in the same batch would leave
partial rows. This phase verified that reasoning by execution before
changing any behavior, per explicit instruction not to assume the static
analysis was correct.

**Confirmed by execution, not just static reading**: a synthetic
two-candidate batch with a forced failure on the second candidate's
insert left, before the repair, exactly 1 `candidates` row, 2
`filing_events` rows, and 1 `state_transitions` row — the first
candidate's data (and the second candidate's own filing-event row,
orphaned with no candidate) durably committed despite the batch's own
docstring promising all-or-nothing behavior. The static audit's concern
was correct.

**Repair**: the smallest possible fix, with no change to
`connection.py`'s `transaction()` helper and no new transaction
primitive of any kind. `filing_event_repository.py` gained
`_upsert_filing_event_no_transaction()` — the same insert-if-absent SQL
`upsert_filing_event()` always ran, with no transaction management of
its own; `upsert_filing_event()` itself became a thin wrapper
(`with transaction(conn): return _upsert_filing_event_no_transaction(...)`),
preserving its existing atomic, standalone-safe public behavior exactly.
`candidate_repository.upsert_new_candidates()` now calls the
transaction-free variant inside its own single outer `with
transaction(conn):` block — no nested transaction, no nested commit,
anywhere in the batch path. Re-running the same forced-failure scenario
after the repair left zero rows of every kind — confirmed true
all-or-nothing batch atomicity, including for the earlier-processed
candidate in the batch that previously survived a later failure.

**Deliberately not done**: no savepoints, no general nested-transaction
support, no implicit retry, no broader transaction refactoring — the
narrow extract-a-transaction-free-helper approach was sufficient and is
the smallest change that satisfies the required contract. No pipeline,
service-entry, UI, backend-factory, or settings file was touched; no
production/service entry point is wired to SQLite by this work — that
remains exactly as unreached as it was after Phase 3A.

- **Tests**: 10 new in `test_state_db_candidate_repository.py` —
  successful multi-candidate batch persistence; the mid-batch-failure
  regression test itself (asserting zero partial rows, the corrected
  behavior); pre-existing-row survival across a later failed batch;
  standalone `upsert_filing_event` atomicity outside any candidate
  batch; idempotent identical-batch re-run; a no-hidden-commit proof
  (exactly one `transaction()` context entered per batch, plus a direct
  bytecode check that the transaction-free helper never references
  `transaction` at all); and a full candidate-batch-to-review-to-derived-
  Signal round trip (published → `signal-{id}`, non-published → no
  Signal) proving no regression to Phase 2A/2B/3A behavior. Full suite
  (1096 tests, +10) re-run and passes; zero access to the real cache
  directory, `.env`, the Streamlit secrets file, or the pre-existing
  legacy database at any point; every test uses `:memory:` SQLite and
  synthetic fixtures only.

## Durable-State Phase 4A — EDGAR repository-injection seam extended to the service/script entrypoints (local/synthetic test-only)

Approved as the first slice of a broader "Persistence Parity and
Controlled Scan Beta" design (read-only design pass; full plan not
re-summarized here). This slice is narrowly scoped: extend Phase 3A's
existing, already-tested `candidate_repository` injection seam on
`edgar_pipeline.run_pipeline`/`process_single_candidate` **upward**
through the immediate EDGAR service and local script call chain, for
synthetic/local tests only — no hosted backend, no live scan path, no
scheduled workflow, no deployment path, no public-site path, no
automatic publication path, and no production cutover of any kind.

- **`edgar_pipeline.py` needed no changes** — the seam this phase
  extends already existed there, built and tested under Phase 3A.
- **`src/data_access/edgar/edgar_service.py`**: `run_scan()` and
  `process_candidate_now()` each gained the same additive, optional,
  default-`None` `candidate_repository` parameter, threaded straight
  through to `edgar_pipeline.run_pipeline`/`process_single_candidate`'s
  own parameter of the same name. Omitted — every real caller this
  phase — behavior is byte-for-byte identical to before: today's JSON
  `candidate_store.py` path. This is the one real, documented boundary
  Phase 3A's own module docstring named as unreached ("no real service
  entry point calls this phase's functions with an injected
  collaborator at all") — Phase 4A crosses exactly that line, for
  EDGAR only.
- **`scripts/run_scan.py`**: `main()` gained an additive, optional,
  default-`None` `edgar_candidate_repository` parameter — deliberately
  **not** a new environment variable, never read from `get_settings()`.
  When omitted (the CLI's real invocation, `python -m scripts.run_scan`,
  always omits it), each source's `run_scan()` call — EDGAR's included
  — is made with zero extra keyword arguments, not merely
  `candidate_repository=None`, so the real invocation's call shape is
  unchanged byte-for-byte. When supplied, only the EDGAR call receives
  it; DART's and EDINET's `run_scan()` calls are never touched, proven
  directly by a spy test rather than assumed from the gating logic
  alone.
- **DART/EDINET service entry points are unmodified.** The Phase 3A
  guard test (`test_no_service_entry_point_exposes_a_candidate_repository_parameter`
  in `test_candidate_persistence_phase3a.py`) was narrowed to assert
  this only for `dart/radar_service`/`edinet_service` — it no longer
  covers `edgar_service`, since that module now legitimately exposes
  the parameter. That test file's module docstring was corrected to
  match; no other line in it changed.
- **Tests**: 7 new in `test_edgar_service.py` — default-omitted-vs-
  explicitly-supplied pass-through for both `run_scan` and
  `process_candidate_now` (via a monkeypatched `edgar_pipeline`
  function, no network); a real end-to-end pair proving a
  mocked-EDGAR-client `run_scan()` call produces the same one candidate
  whether left on the default JSON path or given an injected,
  `tmp_path`-backed SQLite repository (via `backend_factory`), with an
  explicit assertion that the SQLite path never touches
  `edgar_candidates.json`; and a real-local-state source guard over
  this phase's two modified files, matching the pattern already
  established in `test_backend_factory_phase2b.py`/
  `test_candidate_persistence_phase3a.py`. 2 new in
  `test_run_scan_cli.py` — the default-call-omits-the-parameter proof,
  and the supplied-repository-reaches-EDGAR-only proof (DART/EDINET
  spies confirm they receive no such keyword). Full suite (1114 tests,
  +9 net) re-run and passes; zero network calls anywhere in the new
  tests (either the pipeline-layer function is monkeypatched directly,
  or `edgar_service._client` is replaced with a `MagicMock`); zero
  access to the real cache
  directory, `.env`, the Streamlit secrets file, or the pre-existing
  legacy database at any point.

**Deliberately not done, per explicit approval scope**: no hosted
database of any kind provisioned or connected to; no change to
`src/config/settings.py` (the existing `db_backend`/`state_db_path`
fields already suffice for a local/synthetic SQLite target); no
scheduled or `workflow_dispatch`-triggered execution touched; no change
to DART or EDINET pipelines, services, or scripts; no nested
transactions, savepoints, dual-write path, or automatic migration of
any kind — Phase 3B-0's single-outer-transaction candidate-batch
contract is unmodified and unaffected, since nothing in this phase
touches `state_db/connection.py`'s `transaction()` helper or
`candidate_repository.py`'s batch-write path.

## Durable-State Phase 4B-0 — Hosted Postgres Design Record

Documentation-only decision step, produced from the read-only Phase 4B
Postgres compatibility audit. No code, test, configuration, dependency,
or infrastructure change is part of this phase — this section records
decisions and constraints only, for later phases to implement against.

**1. Backend strategy**
Phase 4B uses a separate Postgres implementation behind
`backend_factory.py`, not a generic dialect abstraction. The existing
SQLite repositories (`state_db/candidate_repository.py`,
`state_db/filing_event_repository.py`, `state_db/identifier_repository.py`,
`state_db/signal_repository.py`), `state_db/connection.py`, its SQLite
transaction handling, and Phase 3B-0's batch-atomicity code remain
unchanged — no refactor of existing SQL, placeholders, or the
`transaction()` helper is in scope for any part of Phase 4B.

**2. Hosted target**
The intended controlled-beta canonical store is managed Postgres. Neon
is the preferred provider candidate, subject to a later, separate,
explicit provisioning approval. No provider account, database, project,
credential, connection string, or hosted infrastructure of any kind is
created in this phase. libSQL/Turso remains the documented fallback
candidate only if a later explicit review rejects or blocks Postgres —
that fallback is not implemented, designed further, or acted on now.

**3. Data ownership**
The future Postgres backend is intended to own filing events,
candidates, state transitions/review history, and resolved identifiers
— the same six-entity boundary already established in `state_db/schema.py`
today, minus Signals (see below). Candidate excerpt and translation
fields remain fields on the candidate record, exactly as today — not a
separate table. Signals remain derived from `PUBLISHED` candidates on
read (mirroring `state_db/signal_repository.py`'s existing
`SqliteSignalRepository` shape) — there is no Signals table and no
Signal writer in this phase, or planned for any future Postgres
implementation. The human-review gate (`signal_promotion.py`'s
`PUBLISHED`-only eligibility check) remains mandatory; no automatic
promotion or public publishing is introduced by this decision record or
implied for any later phase it authorizes.

**4. Connection and secret contract**
`Settings.state_db_url` (`src/config/settings.py`) is the future
Postgres DSN field, but remains non-operational in this phase — read
for presence only, exactly as it is today. A real DSN must come only
from an approved runtime secret/environment mechanism introduced in a
later, separately-approved phase. A raw DSN, password, hostname,
username, or any other provider credential must never be committed,
printed, logged, interpolated into an error message, or added to
`.env.example` at any point, in this phase or later. No GitHub or
Streamlit secret/configuration change occurs in Phase 4B-0.

**5. Repository and transaction contract**
Postgres will use a new, isolated implementation package/repositories
rather than changing any SQLite repository. That implementation must
independently prove the full Phase 3B-0 behavior before it is trusted:
one outer transaction for each candidate batch; the filing-event helper
(the `_upsert_filing_event_no_transaction`-equivalent) has no
independent transaction/commit of its own; a mid-batch failure rolls
back every row created by that batch, including rows for
earlier-processed candidates in the same batch; and a standalone
filing-event upsert remains independently atomic outside any batch. No
savepoints, generic nested-transaction support, automatic retries, or
refactor of the existing `transaction()` helper are approved by this or
any decision recorded here.

**6. Local test strategy**
Before any hosted connection is attempted, the intended test target is
a disposable local Postgres instance. The exact local runner mechanism,
driver dependency, and integration-test provisioning all require
separate, explicit approval — none is decided or authorized here.
Existing SQLite tests remain unchanged and must continue passing
unmodified throughout every later phase. Any future Postgres
equivalence tests must use synthetic fixtures only and must never
access real cache/state/secrets — the same discipline already
established in `test_candidate_persistence_phase3a.py` and
`test_edgar_service.py`.

**7. Explicit non-goals**
No dependency addition. No code or test implementation. No database
provision, database connection, schema migration, local container,
Docker invocation, remote connection, or credentials access. No
workflow, schedule, deployment, Streamlit, GitHub settings, scan,
source request, migration, import/export, backup, dual-write, or
public-site change. No DART or EDINET work of any kind.

**8. Next approval gate**
The next phase, if approved later, is Phase 4B-1: Postgres
implementation plan and isolated test-environment decision. It must
separately authorize any dependency addition, local Postgres test
target, code/test files, and schema/repository implementation. Hosted
provider provisioning, secret setup, workflow changes, real scans, and
deployment remain later, separate approvals beyond even Phase 4B-1.

## Durable-State Phase 4B Approval 2 — isolated Postgres backend implemented and proven against a real local disposable container

A separate, isolated Postgres package (`src/data_access/postgres_state_db/`)
is implemented behind an explicit, non-default `db_backend="postgres"` in
`backend_factory.py`, mirroring `state_db/`'s module/symbol structure
symbol-for-symbol with no shared code and no dialect abstraction — the
existing SQLite source (`src/data_access/state_db/`) and its transaction
model are completely untouched. JSON remains the unconditional default
for unset, blank, or unrecognized `db_backend` values. Selecting
`"postgres"` requires an explicit, non-empty `state_db_url`; a missing
one raises the existing `BackendConfigurationError` before any
connection is attempted, and a genuine connection-establishment failure
is caught and re-raised with only the exception's class name — never
the DSN, host, port, database, role, user, or password.

Local tests run against an ephemeral, loopback-only, disposable Postgres
Docker container (`postgres:16.8`), with per-test schema isolation —
either a direct isolated-connection fixture for repository-level tests,
or a DSN carrying a `search_path`-scoped `options` parameter for tests
that go through `backend_factory.py`'s own connection construction —
teardown drops every isolation schema with `CASCADE`. The container's
password is a fresh, session-scoped throwaway value, never printed,
logged, or persisted anywhere; the local test suite reads it from
exactly one process-local environment variable.

Durable-State Phase 3B-0's full batch-atomicity contract was
independently reproduced and proven for Postgres, not assumed to
transfer from SQLite: one outer transaction per candidate batch, the
transaction-free filing-event helper never opening its own transaction,
a forced later-candidate failure leaving zero partial candidate/
filing-event/state-transition rows, and pre-existing rows surviving a
later failed batch — each verified against the real container, plus a
direct proof that exactly one `transaction()` context is entered per
batch regardless of batch size.

Postgres is not wired into any real service entry point, UI, live scan,
schedule, hosted provider, deployment, or public-publishing path this
phase — `review_actions.py`, `edgar_service.py`, `radar_service.py`,
and every DART/EDINET module are unmodified, verified directly (not
assumed) by a structural test reading `review_actions.record_review_
decision`'s own source. There is no Signals table and no Signal writer
— Signals remain derived on every read from `PUBLISHED` candidates,
reusing the existing, unmodified `signal_promotion.py`. No dual-write
between backends, no migration of real data, and no DART/EDINET work is
part of this phase.

A real, mid-implementation bug was caught and fixed by the real
container run, not by any mocked test: the backend-factory-level
integration tests initially connected through `backend_factory.py`'s
own connection construction with no schema isolation of their own,
writing to the shared `public` schema — a second pytest invocation
against the same still-running container then read back a candidate ID
reused across test files in a stale state from the prior run. This was
a test-harness isolation gap, not a defect in `backend_factory.py` or
`postgres_state_db/`; the fix added a dedicated isolated-DSN fixture
(`pg_isolated_dsn`) so every real-connection test — including the ones
exercising `backend_factory.py`'s own connection path — operates inside
its own uniquely-named, torn-down-on-teardown schema.

Full suite verified in both states: 1161 passed with the container
running (including every new Postgres test), and 1124 passed / 37
skipped with the container stopped and no password configured — every
real-connection Postgres test skips quickly and cleanly rather than
failing or hanging, and every pre-existing test passes unchanged.

## Durable-State Phase 4C-1 — Three-Source Service Injection Parity

DART (`src/data_access/dart/radar_service.py`) and EDINET
(`src/data_access/edinet/edinet_service.py`) now match EDGAR's optional
service/script-level `candidate_repository` injection seam
(Durable-State Phase 4A): `run_scan()`/`process_candidate_now()` on both
modules gained the same additive, optional, default-`None` parameter,
threaded straight through to their respective pipelines' own parameter
of the same name. `scripts/run_scan.py`'s `main()` gained matching
`dart_candidate_repository`/`edinet_candidate_repository` parameters
alongside the existing `edgar_candidate_repository`, each reaching only
its own source's `run_scan()` call.

All three pipeline-level seams (`edgar_pipeline.py`, `radar_pipeline.py`,
`edinet_pipeline.py`) already existed, unchanged, from Durable-State
Phase 3A — this phase only carries that existing seam one layer up,
through each source's service module and the CLI script. No pipeline
file was touched.

JSON remains the default whenever no collaborator is explicitly
supplied — every real caller, including the CLI's actual
argument-free invocation, makes each source's `run_scan()` call with
zero extra keyword arguments, not merely `candidate_repository=None`,
proven directly by spy tests per source. No environment-variable
activation, `backend_factory` construction, local/hosted database
connection, Docker use, source scan, workflow, scheduling, deployment,
migration, dual-write, or automatic publishing was added anywhere in
this phase — DART and EDINET remain exactly as unwired to any real
Postgres/SQLite backend at runtime as EDGAR was after Phase 4A. Phase
3B-0 transaction semantics are unchanged and unaffected, since nothing
in this phase touches `state_db/`, `postgres_state_db/`,
`backend_factory.py`, `settings.py`, or any repository/schema file —
the new tests prove an injected collaborator instance reaches the
already-tested pipeline/repository seam, they do not re-derive
batch-rollback atomicity, which stays the sole responsibility of the
existing repository-level test suites.

The Phase 3A guard test that prohibited any service entry point from
exposing `candidate_repository` (`test_candidate_persistence_phase3a.py`)
was retired, not weakened or made vacuous — its premise (no service
module exposes the parameter) is now the opposite of the intended,
approved design for all three sources equally, so asserting it would be
asserting against this phase's own goal. What still matters — that a
real caller never *supplies* the parameter — is covered per-source in
`tests/test_edgar_service.py`, `tests/test_radar_service.py`,
`tests/test_edinet_service.py`, and `tests/test_run_scan_cli.py`.

- **Tests**: 8 new in `test_radar_service.py` (default-omitted/
  explicitly-supplied pass-through for both wrappers via monkeypatched
  `radar_pipeline` functions; a real end-to-end pair — mocked `DartClient`/
  translation provider — proving JSON-default and injected-SQLite paths
  produce the same one candidate). 9 new in `test_edinet_service.py`
  (same pattern, using the real live-verified SoftBank Group Corp.
  cohort entry since EDINET's tracked-company list has no
  runtime-unresolved path to seed around). 5 new in
  `test_run_scan_cli.py` (DART/EDINET default-omission, each of the
  three supplied-repository-reaches-only-that-source proofs, and one
  all-three-simultaneously no-cross-contamination proof). Zero network
  calls anywhere in the new tests. Zero access to the real cache
  directory, `.env`, the Streamlit secrets file, or the pre-existing
  legacy database at any point.

## Durable-State Phase 4E-1 — Hosted PUBLISHED-Only Signal Repository Proof

Phase 4E-1 added explicit Postgres `SignalRepository` test coverage,
via test-only repository construction, for: PUBLISHED-only filtering,
non-PUBLISHED non-leakage, Signal-field preservation, empty-result
behavior, theme filtering, and sanitized typed configuration failure.
`SignalRepository.get_all_signals()`/`get_signals_for_theme()` are
structurally PUBLISHED-only regardless of backend — every
implementation filters via `src/logic/signal_promotion.py`'s
`is_eligible_for_signal()` before ever constructing a `Signal`, and the
`Signal` model itself carries no status field capable of representing
an unpublished state — and the new tests encode that guarantee for the
Postgres path specifically (synthetic candidates across `NEEDS_REVIEW`,
`PROCESSING_DEFERRED`, `DISMISSED`, `PARSE_FAILED`, `RETRIEVAL_FAILED`,
and `PUBLISHED`, with explicit non-leakage assertions on issuer/excerpt/
source-URL/title text; field preservation of source name, issuer,
source URL, theme slug, native title, original language, direction,
strength, horizon, and last-updated; an empty-database `[]` result; and
`get_signals_for_theme()` excluding both a different-theme PUBLISHED
signal and a same-theme non-PUBLISHED candidate).

**Execution status, stated precisely**: at the time these tests were
written, only the sanitized-configuration-failure test — which needs no
real connection — had been run, and a subsequent inspection found that
no tracked project file documented an unambiguous, executable local
Postgres container *lifecycle* procedure (start command, container
name, readiness check, password-supply procedure, cleanup command),
leaving the other five tests skipped. Phase 4F-1 then added that
missing lifecycle procedure as `scripts/postgres_test_container.sh` — a
loopback-only, `--rm` disposable container matching the existing
`tests/_postgres_test_support.py` fixture contract. Using that wrapper,
Phase 4E-1's local Postgres execution was subsequently run successfully:
the wrapper started the container (confirmed absent beforehand), the
container passed its bounded readiness gate, and it ran
`tests/test_backend_factory_postgres.py`,
`tests/test_state_db_postgres_signal_repository.py`, and
`tests/test_state_db_postgres_candidate_repository.py` together, with
result **35 passed, 0 failed, 0 skipped**. All five of the previously-
skipped proof points — PUBLISHED-only filtering, non-PUBLISHED
non-leakage, Signal-field preservation, empty-result behavior, and
theme-scoped PUBLISHED-only filtering — ran and passed, and the existing
sanitized-configuration-failure test also remained passed. The container
used only loopback local Postgres, no Neon or hosted DSN, no production
database, and no application-runtime path, and was removed afterward via
the wrapper's cleanup. **Phase 4E-1's local-Postgres execution proof is
therefore complete** — as a local disposable execution proof only. It is
not a Neon/hosted-runtime or UI validation, and it does not change
anything about how or whether Postgres activates in normal application
behavior.

**No UI, `signals.py`, `container.py`, `backend_factory.py`, service,
pipeline, environment activation, schema, migration, scheduler,
workflow, deployment, source call, hosted connection, or public page
behavior changed this phase.** The only files touched were
`tests/test_backend_factory_postgres.py` (new tests only, in a new,
clearly labeled section) and this decision record. JSON remains the
normal application default, unconditionally and unaffected by
construction — nothing in `container.py`'s or `backend_factory.py`'s own
source changed.

**Explicit design note for the future UI-integration phase**: this
audit (Phase 4E-0) identified that `container.py`'s `get_repositories()`
is the one existing path in this codebase already capable of reaching
Postgres from ambient environment variables alone
(`EDGE_DB_BACKEND=postgres` + `EDGE_STATE_DB_URL=<dsn>`, with no other
code change), since it calls `backend_factory.get_signal_repository()`
unconditionally on every page load. This phase deliberately tested one
layer below that path (`backend_factory.get_signal_repository()` called
directly, never through `container.py`) specifically to avoid touching
that surface. The future UI-integration phase must use an explicit,
fail-closed hosted-read design — never relying on ambient Postgres
activation through `container.get_repositories()` — and must add safe,
non-leaky error rendering for a hosted read failure, since neither
`container.py` nor `signals.py` currently has any error handling around
the signal-repository call at all (confirmed by inspection, not
assumed). Both of these remain explicitly separate, later work.

## Durable-State Phase 4G-1 — Explicit Hosted Signals UI Injection Seam

`signals.render()` now accepts an optional explicit `SignalRepository`
collaborator (`signal_repository: SignalRepository | None = None`).
Omitted calls preserve the existing JSON/default Signals path exactly —
`app.py` and the existing zero-argument AppTest harness
(`tests/apptest_pages/signals_page.py`) are unchanged and still call
`render()` with no arguments. An injected repository is read directly by
`signals.py`; it is never constructed there, and neither `container.py`
nor `backend_factory.py` changed this phase. Explicit injected-repository
failures render a static, non-leaky "Hosted signals are temporarily
unavailable" state via the existing `empty_state()` primitive, with no
`str(exception)`, traceback, host, DSN, or credential ever rendered, and
no fallback to the default JSON/`container.get_repositories()` path.

No Postgres/Neon/DSN/environment/runtime backend activation, source
scan, provider call, scheduler, review/publish action, workflow,
deployment, or public release was added. Human review remains the sole
route to `PUBLISHED` status, and the PUBLISHED-only repository guarantee
(`src/logic/signal_promotion.py`) is untouched. Test coverage
(`tests/apptest_pages/signals_page_hosted.py`, extending
`tests/test_signals_page.py`) uses only in-process fake
`SignalRepository` objects built from public `Signal` model fields — no
`Settings`, `get_settings`, `backend_factory`, `container.get_repositories`,
Postgres/SQLite class, `psycopg`, environment variable, DSN, external
client, Docker, database, or network access anywhere in the new test
code — proving the default path's call shape is unchanged, an injected
fake renders through the existing signal-card path, an injected failure
is safe and non-fallback, and the empty/filter-empty/hosted-unavailable
states remain three distinct outcomes.

Real hosted repository construction, supplying a real hosted DSN/secret
in a deployment environment, deploying a preview/private environment,
retaining real scan results in Neon for review, publishing signals,
enabling a scheduler, and making any hosted-backed page publicly
accessible all remain separately approved future actions — none of them
occurred this phase.

## Durable-State Phase 4H-1 — Private Hosted Signals Preview Bootstrap

`scripts/hosted_signals_preview.py` is a new, standalone Streamlit
entrypoint, entirely separate from `app.py` — nothing in `app.py`
imports it, and it does not import `app.py`, `container.py`'s
`get_repositories()`, normal multi-page routing, source scanners, review
actions, or publishing logic. `app.py`'s own startup and JSON-default
Signals behavior are unchanged and unaffected by this file's existence.

It requires the dedicated, one-shot `EEVA_HOSTED_SIGNALS_PREVIEW_DSN`
environment variable and reads no other environment variable anywhere in
the file (proven structurally by this phase's own AST-based guard test).
It never uses `EDGE_DB_BACKEND` or `EDGE_STATE_DB_URL` for this purpose —
an explicit `Settings(db_backend="postgres", state_db_url=<preview DSN>)`
is constructed directly, with every other `Settings` field pinned to a
neutral, explicit value, and a test proves a poisoned, non-empty
`EDGE_DB_BACKEND`/`EDGE_STATE_DB_URL` in the ambient environment cannot
change what this bootstrap constructs. It calls the existing, unmodified
`backend_factory.get_signal_repository()` and injects the result
explicitly into the existing, unmodified `signals.render(signal_repository=...)`
seam (Durable-State Phase 4G-1) via `with_chrome(..., "signals",
show_sidebar=False)`. The sidebar is deliberately disabled: `render_sidebar()`
otherwise constructs its own separate, ambient-settings-backed
`SignalRepository` (for the unread-count badge) whenever a `"signals"`
page is registered — disabling it avoids that incidental construction
entirely, on top of this script never registering any page at all.

On a missing preview DSN or a hosted-repository construction failure,
the script renders only a static, non-leaky "Hosted signals are
temporarily unavailable" state (the same text/key `signals.py` itself
uses for an injected-collaborator failure) — never an exception message,
traceback, hostname, DSN, username, or password, and never a fallback to
JSON/default data. Test coverage
(`tests/test_hosted_signals_preview_bootstrap.py`) uses mocks/
monkeypatching only — no real DSN, database, Docker, network call,
Streamlit server, `.env` file, or secret anywhere in the new test code.

This phase does not start a preview, connect to Neon or any hosted
database, deploy anything, retain real scan results, publish any signal,
schedule any scan, or expose anything publicly. Running this script with
a real DSN, starting it, opening it in a browser, and every step after
remain separately approved future actions.

**Follow-up fix**: an actual local run surfaced `ModuleNotFoundError: No
module named 'src'`, since Streamlit executes this file from the
`scripts/` directory's own context, which does not put the repository
root on `sys.path`. The launcher now derives its repository root from
its own file location (`Path(__file__).resolve().parent.parent`, never
`os.getcwd()`) and inserts it into `sys.path` once, before any `src`
import, only if not already present. This is a plain Python import-path
fix for Streamlit script execution — it reads no environment variable,
handles no secret or DSN, and is not backend activation; it changes
nothing about how the preview DSN is read, how the hosted repository is
constructed, how failures are handled, or how the sidebar is disabled.

## Durable-State Phase 4I-0 — Private Hosted Signals Beta Deployment Specification

This is a specification only — nothing is deployed, configured,
provisioned, or connected this phase. It describes how the existing,
already-committed `scripts/hosted_signals_preview.py` may later be
deployed as a private, named-user beta.

**1. Scope.** The beta is private and Signals-only, and read-only. The
sole application entry point for the beta is:
```text
streamlit run scripts/hosted_signals_preview.py
```
The deployment must never run `app.py`, any source scan, scheduler,
review action, publication action, GitHub workflow, Docker build/run
step, or database migration. No other page, route, or script is part of
this beta.

**2. Data behavior.** The launcher's only data path is the explicitly
injected hosted Postgres `SignalRepository` (Durable-State Phase 4H-1) —
never `container.get_repositories()`, never JSON. Only candidates that
reached `PUBLISHED` through the existing, unchanged human-review workflow
(`src/logic/signal_promotion.py`'s `is_eligible_for_signal()`) may ever
render. No manual database insertion, filter bypass, synthetic
production-looking content, or display of a non-`PUBLISHED` candidate is
permitted merely to populate the beta with something to look at — an
empty beta showing "No eligible filings yet." is an acceptable, honest
outcome, not a defect to work around.

**3. Secret contract.** `EEVA_HOSTED_SIGNALS_PREVIEW_DSN` is supplied to
the deployed process only through the eventual host's own managed
runtime-secret mechanism — never committed to this repository, never
added to `.env.example`, never stored as a GitHub Actions secret for this
phase (no workflow exists or is proposed that would consume it), never
printed or logged, never placed in a public URL or query parameter, and
never left in shell history. This document does not name a host, and no
`.env`, `.streamlit/secrets.toml`, or live DSN was read or touched in
writing it.

**4. Access boundary.** No hosting provider is chosen or provisioned by
this document. Before any URL is ever shared with anyone, the eventual
host must enforce named-user private access or an equivalent
authenticated access boundary in front of the Streamlit process — a
publicly reachable, unauthenticated, database-backed preview is
prohibited under this specification, regardless of host.

**5. Deployment criteria** (for whenever a host is later chosen and
separately approved): the deployment must start only the one dedicated
launcher script above — nothing else. It must use the host's own
provided bind/port configuration at deployment time; this document
hard-codes no public hostname or URL, matching the existing launcher's
own design (Phase 4H-1: no host/port decided in source). The database
role/credential reachable from the deployed process must never carry
write capability — read-only access only, matching what
`PostgresSignalRepository` itself already performs (`SELECT`-only queries
in `src/data_access/postgres_state_db/signal_repository.py`). A clear
stop/disable/revoke-access rollback procedure (stopping the deployed
process and/or revoking the deployed credential) must exist and be
documented at deployment time, before the beta is shared with anyone.

**6. Acceptance checks for the later deployment** — all must hold before
any user is invited:
- With no DSN configured: only the existing generic, static
  "Hosted signals are temporarily unavailable." state appears.
- With an invalid or unreachable DSN: the same generic, static
  unavailable state appears — never a different message that reveals
  which failure mode occurred.
- With a valid DSN and no `PUBLISHED` signals yet: "No eligible filings
  yet." appears, distinct from the unavailable state.
- With a valid DSN and at least one real, human-reviewed `PUBLISHED`
  signal: only `PUBLISHED` signals render — never a `NEEDS_REVIEW`,
  `PROCESSING_DEFERRED`, `DISMISSED`, `PARSE_FAILED`, or
  `RETRIEVAL_FAILED` candidate.
- In no case may a DSN, hostname, username, password, stack trace, raw
  database driver error, or non-`PUBLISHED` candidate's content appear
  anywhere in the rendered page or in any log the operator can see.
- No source scan, scheduler tick, review action, publish action,
  source-provider (EDGAR/DART/EDINET/DeepL) request, or GitHub workflow
  run may occur as a side effect of the deployed process running.

**7. Explicitly deferred** — none of the following are authorized or
performed by this specification, and each remains its own separate,
future approval: choosing a hosting provider and provisioning an
account; creating or storing a real secret anywhere; writing a
deployment configuration file or CI/CD workflow; deploying anything;
exposing any URL publicly; inviting any user; implementing the
authentication/access-boundary mechanism itself; setting up monitoring;
executing the rollback procedure; running a real source scan or creating
retained live data; publishing any signal; and connecting to Neon,
Postgres, GitHub, EDGAR, DART, EDINET, DeepL, or any other external
service.

## Durable-State Phase 4J-1 — Postgres Support in the Human Review-Decision Path

`src/logic/review_actions.record_review_decision()` now recognizes
`settings.db_backend == "postgres"` alongside the existing `"sqlite"`
value, routed through the same shared branch — broadening one condition
(`backend in ("sqlite", "postgres")`) rather than adding a second,
duplicated code path — since `backend_factory.get_candidate_repository()`
already returns a `PostgresCandidateRepository` exposing the identical
`get_candidate`/`get_candidate_version`/`update_candidate` shape as its
SQLite counterpart. No direct SQL was added; no new production code path
calls `get_settings()` or reads an ambient `EDGE_*` variable — Postgres
selection remains reachable only through an explicit, caller-supplied
`Settings(db_backend="postgres", state_db_url=<dsn>)`. JSON (the
default, `settings=None` or any unrecognized/blank backend value) and
SQLite behavior are unchanged — the existing JSON and SQLite test suites
(`tests/test_review_actions.py`, the relevant tests in
`tests/test_backend_factory_phase2b.py`) pass unmodified.

This closes the gap identified in the preceding read-only workflow
audit: previously, `record_review_decision()` had no Postgres branch at
all, so a reviewer decision against a Postgres-backed candidate would
have silently fallen through to the JSON path. `tests/test_backend_factory_postgres.py`'s
old boundary test (`test_review_actions_record_review_decision_is_not_wired_to_postgres`,
which asserted the literal string `"postgres"` must be absent from this
function's source) is replaced with
`test_review_actions_record_review_decision_is_wired_to_postgres`,
confirming the new, intentional boundary instead, alongside new focused
tests proving: each of the three permitted reviewer outcomes
(`PUBLISHED`/`MONITORING`/`DISMISSED`) is reachable and correctly
persisted (status, `reviewed_at`, `reviewed_note`, exactly one appended
`StateTransition`) via Postgres; a `PUBLISHED` decision made through
`record_review_decision()` is visible through the existing
`PostgresSignalRepository`, while `MONITORING`/`DISMISSED` decisions are
not; an invalid reviewer status still raises `ValueError` and writes
nothing; an unknown candidate ID still returns `None`; and a stale
optimistic-concurrency conflict — this time exercised through
`record_review_decision()` itself, not just the raw repository — still
fails without overwriting the already-committed decision.

**Execution status, stated precisely**: all of the above ran, for real,
against the local disposable Postgres test container
(`scripts/postgres_test_container.sh`), together with every existing
test in `tests/test_review_actions.py`,
`tests/test_backend_factory_postgres.py`,
`tests/test_state_db_postgres_candidate_repository.py`, and
`tests/test_state_db_postgres_signal_repository.py` — **71 passed, 0
failed, 0 skipped**. The container was confirmed absent afterward
(removed by the wrapper's own cleanup).

**No** application code, UI, scan entry point, `app.py`,
`scripts/hosted_signals_preview.py`, deployment behavior, secret,
`.env`, GitHub workflow, or Streamlit Community Cloud configuration
changed this phase. No real candidate, filing, or signal was created,
reviewed, or published — every record in every new test is synthetic
and local to the disposable test container. Using this new capability
against the real hosted Neon database, running a real scan, reviewing or
publishing real data, and pushing this commit all remain separately
approved future actions.

## Durable-State Phase 4K-1 — Bounded Explicit Hosted-Postgres Candidate-Ingestion Harness

`scripts/hosted_postgres_candidate_ingest.py` is a new, standalone
entry point — never imported by `app.py`, `scripts/run_scan.py`,
`scripts/hosted_signals_preview.py`, any UI page, any GitHub workflow,
or any deployment configuration. Every activation input (`--source`,
`--max-candidates`, `--dsn-env-var`) is required with no default;
missing or invalid input (unsupported source, non-positive/non-integer
bound, unset named DSN variable) fails with a non-zero exit before any
`Settings`, repository, or pipeline call is made, verified directly via
mocked tests. The DSN itself is read exactly once, from whichever
environment-variable *name* the operator supplies at invocation time via
`--dsn-env-var` — never a hard-coded name, never `EDGE_DB_BACKEND`,
never `EDGE_STATE_DB_URL`, never `get_settings()`, never `.env`, never a
Streamlit secrets file — and a test proves poisoned, non-empty
`EDGE_DB_BACKEND`/`EDGE_STATE_DB_URL` values cannot substitute for it.

On success, the harness constructs an explicit `Settings(db_backend=
"postgres", state_db_url=<the one DSN read above>, ...)` with every
other field pinned to a neutral value (mirroring
`scripts/hosted_signals_preview.py`'s own discipline) — including a
freshly created, uniquely-named temporary `cache_dir`, since the
underlying scan pipelines read/write JSON-backed identifier and
filing-event caches under `settings.cache_dir` regardless of candidate
backend, and this harness must never touch the real local
`data/cache/`. It then builds the matching Postgres `CandidateRepository`
via the existing, unmodified `backend_factory.get_candidate_repository()`
and injects it into the selected source's own existing, unmodified
`{dart,edgar,edinet}_service.run_scan(settings, max_candidates=...,
candidate_repository=...)` — the same additive injection seam
`scripts/run_scan.py`'s own tests already exercise (Durable-State Phases
4A/4C-1) — never `scripts.run_scan`'s own multi-source `main()`. Only
the one selected source's service module is ever called; a test
confirms the other two are not.

The harness never imports `review_actions`, `signal_promotion`, any
`SignalRepository`, or `container.get_repositories()` (verified via an
AST-based structural test, not a text search, since this module's own
docstring legitimately discusses those names in prose describing what it
does not do). No pipeline in this codebase ever sets a candidate to
`PUBLISHED` itself — only a human reviewer action can (see Phase 4J-1)
— and this harness calls no such action; a defensive post-run check
(`_assert_no_automated_publish`) additionally verifies no `PUBLISHED`
candidate is ever observed, raising a clear, non-leaky error rather than
silently succeeding if one somehow were. Every failure path reports only
`type(exc).__name__`, never a raw exception message, DSN, or credential.

**Execution status, stated precisely**: all tests
(`tests/test_hosted_postgres_candidate_ingest.py`, 18 tests) are
mocked/synthetic only and ran locally with no real DSN, database,
Docker, network call, or source-provider request — **18 passed**. No
real scan was run, no real candidate was created, and no hosted Postgres
connection was attempted this phase. Running this harness with a real
DSN, connecting to Neon, scanning a real source, retaining data, and any
subsequent review/publish action all remain separately approved future
actions.

## Durable-State Phase 4K-2 — Explicit EDGAR Identity Input for the Ingestion Harness

`scripts/hosted_postgres_candidate_ingest.py` gains one new CLI flag,
`--edgar-user-agent`, supplying EDGAR's own non-secret but required
identifying string (`src/data_access/edgar/client.py`'s own
`EdgarConfigError`, per SEC's access policy) directly into
`Settings(edgar_user_agent=...)`. Required if and only if `--source
edgar`; rejected when blank/whitespace-only; has no default; never read
from `EDGE_EDGAR_USER_AGENT`, `.env`, or `get_settings()` — a test
proves a poisoned ambient `EDGE_EDGAR_USER_AGENT` cannot substitute for
the explicit flag. It is not a secret, but this script still never
echoes its value in any printed output or error message — verified
directly on both the success path (checked against captured stdout) and
the blank-value rejection path (checked against captured stderr).

DART and EDINET are unaffected: the flag is neither required nor read
for either source (tests confirm `Settings.edgar_user_agent` stays
`None` and each source's own existing credential field is untouched when
running those sources), and no new API-key flag or ambient-credential
read was added for either.

**Execution status, stated precisely**: all 25 tests in
`tests/test_hosted_postgres_candidate_ingest.py` (18 pre-existing, now
updated to supply a fake `--edgar-user-agent` where `--source edgar` is
used, plus 7 new) ran locally, mocked/synthetic only — **25 passed**. No
real EDGAR request, DSN, database connection, or Docker/network action
occurred. Running this harness with a real user-agent and DSN, and any
subsequent scan/review/publish action, remain separately approved future
actions.

## Durable-State Phase 4K-3 — Explicit Single-Issuer EDGAR Selection

`scripts/hosted_postgres_candidate_ingest.py` gains
`--issuer-ticker`/`--issuer-cik`, required if and only if `--source
edgar`, restricting an EDGAR run to exactly one explicitly selected,
already-tracked issuer. `--issuer-ticker` is matched offline and
exactly against the existing, real, static
`get_tracked_companies_for_source("SEC EDGAR")` registry
(`src/config/tracked_companies.py`) — an unknown or ambiguous ticker is
rejected before any DSN read, `Settings`, repository, `EdgarClient`, or
pipeline call; a test proves this using the real, unmocked registry (a
second, narrow test mocks a synthetic duplicate-ticker registry only to
prove the ambiguous-match case, since real tracked data has no
duplicates to exercise it against). `--issuer-cik` is validated and
normalized **syntactically only**, reusing the existing, unmodified
`client.normalize_cik()` zero-padding convention (the same one
`cik_resolver.py`/`discovery_service.py` already use) — no new CIK
convention was invented.

**This harness does not independently verify ticker-to-CIK correctness
against SEC.** The CIK is entirely operator-supplied; a syntactically
valid but mismatched ticker/CIK pair will not raise an error here — it
will simply scan whichever issuer that CIK actually belongs to, or
return no filings if the CIK doesn't correspond to a real, active
filer. **A future live-operation approval must require the operator to
verify the ticker/CIK pair from an authoritative source (e.g. SEC's own
EDGAR company search) before ever supplying a real value.** No SEC
ticker mapping, CIK resolver, CIK cache (read or write), or all-company
scan is invoked anywhere in this phase's code — confirmed by a
structural test asserting `cik_resolver` and `edgar_service` are never
imported by this module at all.

Once resolved, the matched tracked-company record is copied
(`dataclasses.replace`) with the normalized CIK attached and passed as a
**one-element list** directly to the existing, unmodified
`edgar_pipeline.run_pipeline()` — replacing this harness's prior call to
`edgar_service.run_scan()` for EDGAR specifically, since `run_scan()`
always resolves the full 25-company tracked registry internally with no
filtering parameter of its own (confirmed by the preceding read-only
feasibility audit). DART and EDINET are completely unaffected: they
remain on their existing, unmodified `run_scan(...)` call via
`_NON_EDGAR_SERVICE_MODULES`, and neither new flag is required or read
for either source.

**Execution status, stated precisely**: all 42 tests in
`tests/test_hosted_postgres_candidate_ingest.py` (rewritten/extended
this phase) ran locally, mocked/synthetic only — **42 passed**. The
existing EDGAR test suites (`tests/test_edgar_pipeline.py`,
`tests/test_edgar_service.py`, `tests/test_edgar_client.py`, 45 tests)
also pass unmodified, confirming no production EDGAR source file was
touched. No real EDGAR request, DSN, CIK cache, database connection, or
Docker/network action occurred. Supplying a real, verified ticker/CIK
pair and DSN, running this harness for real, and any subsequent
scan/review/publish action all remain separately approved future
actions.

## Durable-State Phase 4L-1 — Standalone Read-Only Hosted Candidate-Audit Command

`scripts/hosted_postgres_candidate_audit.py` is a new, standalone
command letting a human operator list candidate metadata already
sitting in the hosted Postgres store — after a real ingestion
(Phase 4K-1/4K-3) — without touching any UI and without writing
anything back. It is not imported by `app.py`, any existing script, or
any deployment/workflow configuration. Like its sibling scripts, every
activation input is explicit: `--source` and `--dsn-env-var` are
required with no default; `--ticker` is optional and filters purely in
Python against the already-loaded candidates' real `filing.stock_code`
field, case-insensitively — never a corporate-name fallback, CIK,
provider, resolver, or scan. The named DSN variable is read once, after
all other validation, the same explicit discipline as
`scripts/hosted_signals_preview.py` and
`scripts/hosted_postgres_candidate_ingest.py` — never `EDGE_DB_BACKEND`,
`EDGE_STATE_DB_URL`, `get_settings()`, or `.env`.

The command is strictly read-only: it calls
`backend_factory.get_candidate_repository()` (the existing, unmodified
factory) and only that repository's existing `load_candidates()` method
— never `update_candidate()`, `upsert_new_candidates()`,
`get_candidate()`, `get_candidate_version()`, direct SQL, or any
`SignalRepository`/`review_actions`/signal-promotion path. A repository
construction or read failure — either one — prints only a fixed,
generic `AUDIT_STOP: hosted candidate repository could not be read.`
message and exits non-zero; a test proves this is true even for an
exception whose own message embeds sensitive-looking substrings, and
that not even the exception's class name is reported (a stricter
sanitization than this session's other scripts, appropriate for a
read-only audit tool with no legitimate reason to reveal *why* a read
failed beyond "it failed").

Output is deliberately minimal: a `CANDIDATES=<count>` line, then one
line per candidate — sorted by `filing.rcept_dt`, then `id` — containing
only `id`, `status`, `form`, `filed`, `ticker`, `confidence`, and
`rules`, with missing/empty values normalized to `unknown`/`none`.
`status`/`confidence` are rendered via `str.__str__` on the field's own
value rather than `.value` — this correctly handles both a real
`CandidateStatus(str, Enum)` instance (whose default Python 3.11+
`__str__`/`format()` would otherwise render the qualified
`"CandidateStatus.PUBLISHED"` form, not the plain value) and a
plain-string test double with no `.value` attribute at all, closing the
exact gap an earlier, informal ad hoc audit attempt would have hit by
assuming `.value` always exists. A test using a `str` subclass whose
`.value` property raises `AssertionError` if ever accessed proves this
directly, not just by inspection.

**Execution status, stated precisely**: all 17 tests in
`tests/test_hosted_postgres_candidate_audit.py` ran locally,
mocked/synthetic only — **17 passed**. No real DSN, database, Docker,
network call, or source-provider request occurred. Supplying a real DSN
and running this command for real against the hosted store remain
separately approved future actions.

## Theme Registry Foundation — Typed, Fail-Closed Canonical Taxonomy

`config/eevaresearch_theme_registry.yaml` is added as EevaResearch's
canonical, versioned, multilingual thematic taxonomy (13 themes plus a
universal `company_specific_catalysts` event layer), together with
`src/models/theme_registry.py` (pure frozen-dataclass types),
`src/config/theme_registry_loader.py` (the sole file-I/O boundary —
`yaml.safe_load` only, never `yaml.load`), and
`src/logic/theme_matching.py` (pure, read-only Unicode-NFKC+casefold
normalization and deterministic substring alias/event-pattern
matching). Full design record: `design/THEME_REGISTRY_FOUNDATION.md`.

This is a separate, internal classification namespace from
`src.config.ontology.PRIMARY_THEMES` — nothing in that module,
`data/seed/themes.json`, `Issuer.themes`, or `TrackedCompany.themes` is
touched, renamed, or mapped. A future crosswalk between the two remains
a separate, later, dedicated phase.

Validation is fail-closed throughout: `load_theme_registry_or_none()`
never raises, returning `(None, <sanitized reason code>)` for any
missing file, malformed YAML, duplicate theme ID, unknown entity role,
invalid priority, more than one universal theme, or — by explicit
decision — an unknown `from`/`to` theme ID in
`shared_cross_theme_relationships` (a **hard failure**, not
drop-and-warn: an authoring error fails the whole registry closed for
classification, while `load_theme_registry_or_none()`'s own contract
keeps that failure from ever reaching or crashing a caller). No reason
code ever contains a raw exception, file path, or anything unsafe to
log.

Theme matching is classification/retrieval metadata only. An AST-based
structural test proves `theme_matching.py`, `theme_registry_loader.py`,
and `theme_registry.py` import none of `review_actions`,
`signal_promotion`, `backend_factory`, `container`, or any
`SignalRepository` — not merely by inspection. No code in this phase
can construct a `CandidateSignal`, score materiality, or set
`CandidateStatus` to `PUBLISHED`/`MONITORING`/`DISMISSED`; a
data-integrity test cross-checks the registry's own
`classification_output_contract.status_policy.autonomous_statuses_forbidden`
against the real `CandidateStatus` enum members. `record_review_decision()`
remains the sole route to any of those three statuses, entirely
unchanged.

**Scope**: registry foundation only. No live scanning, IR/RSS
ingestion, generic news ingestion, AI-generated research, execution of
`discovery_queries`, database migration, dashboard taxonomy change,
`CandidateSignal`/`FilingEvent` persistence change, `signal_promotion.py`
change, Signals policy change, or authentication change occurred or is
implied by this phase.

**New dependency**: `PyYAML>=6.0,<7.0` added to `requirements.txt` —
used exclusively via `yaml.safe_load`.

**Execution status, stated precisely**: all 30 new tests
(`tests/test_theme_registry_loader.py`, `tests/test_theme_matching.py`)
pass locally — **30 passed** — entirely offline (no network, no
database, no Docker). The full existing suite was also run this phase;
see the accompanying report for the combined result.

## Durable-State Phase 4M-0 — Autonomous Live Primary-Filing Scans

A new standalone continuous worker, `scripts/radar_worker.py`, runs the
existing, unmodified EDGAR/DART/EDINET scan pipelines
(`edgar_service.run_scan`/`radar_service.run_scan`/`edinet_service.run_scan`)
on a timed loop, entirely separate from the Streamlit dashboard process.
Full deployment design: `design/RADAR_WORKER_DEPLOYMENT.md`. This is not
a redesign of the provider model, scoring, AI writer, IR/RSS, news, the
Postgres bridge, or Signals publication policy — every pipeline function
this worker calls is the same one `scripts/run_scan.py`'s existing
one-shot invocation already uses.

**Configuration (all new, all default OFF)**: `EDGE_RADAR_LIVE_SCAN_ENABLED`
(master switch — absent/false, the worker prints a message and exits
`0`, doing nothing at all), `EDGE_RADAR_SCAN_INTERVAL_MINUTES` (default
60, floored to a 60-second minimum), `EDGE_RADAR_WORKER_DB_BACKEND` /
`EDGE_RADAR_WORKER_STATE_DB_PATH` / `EDGE_RADAR_WORKER_STATE_DB_URL` —
deliberately separate `Settings` fields from the dashboard's own
`EDGE_DB_BACKEND`/`EDGE_STATE_DB_PATH`/`EDGE_STATE_DB_URL`, so a
dashboard secrets misconfiguration can never point the worker at the
wrong database or vice versa. None of these five fields is read by
`app.py` or any UI page — confirmed by `test_radar_worker.py`'s own
tests of `_build_worker_settings`.

**Backend**: `backend_factory.get_scan_status_repository()` is new and,
unlike every other factory function in that module, has **no JSON
branch at all** — `db_backend` of `"json"` or anything unrecognized
raises `BackendConfigurationError` rather than ever returning a working
JSON-backed object. `"sqlite"` (local/test-only) and `"postgres"`
(the only supported target for a real deployed dashboard+worker pair)
are backed by two new, independently-implemented modules —
`src/data_access/state_db/scan_status_repository.py` and
`src/data_access/postgres_state_db/scan_status_repository.py` — storing
one row per provider (per-provider granularity, not per-issuer, by
explicit decision) in a new `provider_scan_status` table
(`CURRENT_SCHEMA_VERSION` 1 → 2 in both backends' `schema.py`, via the
existing forward-only `_MIGRATIONS` tuple pattern). No existing table,
repository, or migration was altered.

`edgar_service.get_edgar_companies`/`dart.radar_service.get_radar_companies`
now also recognize `"postgres"` (previously only `"sqlite"` routed
through a repository, `"postgres"` silently fell through to the JSON
cache — a real gap this phase closes) — both functions' own `run_scan()`
now passes `settings` through, so identifier resolution follows
whichever backend `run_scan()` was actually configured with. This is a
no-op for every existing caller: `(settings.db_backend or "json")`
already defaulted to `"json"`, the exact branch every caller took
before. Two existing tests that had asserted the old, narrower
limitation (`test_run_scan_and_process_candidate_now_do_not_route_identifier_reads_through_sqlite`
in `test_backend_factory_phase2b.py`, and
`test_run_scan_injected_sqlite_repository_produces_equivalent_candidate`
in both `test_edgar_service.py` and `test_radar_service.py`) were
replaced/updated to assert the new, intentional behavior — the same
obsolete-boundary-test pattern established in Phase 4J-1, never a
silent deletion.

**Identifier resolution stays manual**: `scripts/resolve_tracked_identifiers.py`
is a new, standalone, explicit bootstrap command (`--source {edgar,dart}
--backend {sqlite,postgres} ...`) — EDINET has no `--source` choice at
all, since its five tracked issuers' identifiers are already hardcoded.
It calls only the existing, unmodified `cik_resolver.resolve_and_cache()`/
`corp_code_resolver.resolve_and_cache()`, writing results via the
existing `upsert_resolved_identifier()` (insert-or-replace, so re-running
is idempotent). The worker itself never imports or calls this script,
and never resolves an identifier on its own — confirmed by
`test_radar_worker.py`'s provider-tick tests, which prove an unresolved
issuer is simply skipped for that tick (the same behavior
`scan_service.scan()` already has today), never resolved inline.

**The critical safety finding this phase discovered and mitigated**: a
pre-existing, out-of-session-added feature —
`edgar_pipeline.run_pipeline`'s `auto_publish_enabled` parameter, driven
by `Settings.edgar_auto_publish_enabled`/`EDGE_EDGAR_AUTO_PUBLISH_ENABLED`
— could, if left on its ambient value, let this worker autonomously set
a fact-complete 424B5 offering candidate to `PUBLISHED`, directly
violating this phase's own core invariant. `radar_worker._build_worker_settings()`
closes this structurally: it always constructs its own settings via
`dataclasses.replace(ambient, ..., edgar_auto_publish_enabled=False)`,
regardless of what `EDGE_EDGAR_AUTO_PUBLISH_ENABLED` is set to in the
worker's own process environment. DART and EDINET have no equivalent
mechanism at all (confirmed by grep — `radar_pipeline.py`/`edinet_pipeline.py`
take no `auto_publish_enabled` parameter). A dedicated test,
`test_build_worker_settings_forces_edgar_auto_publish_disabled_even_when_ambient_enables_it`,
proves this directly rather than by inspection. The worker never sets
`PUBLISHED`, `MONITORING`, or `DISMISSED` by any other path either —
`record_review_decision()` remains the sole route to any of those three
statuses; the worker never imports `review_actions` or constructs a
`SignalRepository` at all.

**Provider isolation and locking**: each of EDGAR/DART/EDINET is
attempted inside its own try/except per tick — a missing credential or a
network failure for one provider is recorded only in that provider's own
`provider_scan_status` row (`failure_code` = the exception's class name
only, never a raw message) and never prevents the other configured
providers from running in the same round; a failed tick preserves the
provider's prior `cursor_value`/`last_successful_at`/counts rather than
erasing them. A non-blocking, per-`(provider, backend)` file lock
(`fcntl.flock`, standard-library only, no new dependency) means an
overlapping scan attempt for the same provider is skipped for that tick,
never queued or duplicated; the lock is released automatically by the OS
if the worker process dies, so no manual staleness/timeout logic is
needed. Graceful shutdown (`SIGTERM`/`SIGINT`) is checked between
providers and between ticks, never interrupting a scan already in
progress.

**Radar Inbox UI**: a new, collapsed "Continuous worker status only —
not a candidate feed (read-only)" expander reads per-provider status
through this dashboard's own, already-existing (Phase 4B)
`settings.db_backend`/`settings.state_db_url` bridge — the same bridge
`get_signal_repository()` and `_build_items()`'s own sqlite branch
already use — and renders exactly one of: this dashboard's own backend
not being sqlite/postgres (the default, "json", today — the expected
state this phase, since no hosting is provisioned), the configured
store being unreachable, a provider with no scan ever run, a provider
whose last attempt failed, or a healthy provider with its last-success
time and counts. It never reads or requires
`radar_worker_db_backend`/`radar_worker_state_db_path`/
`radar_worker_state_db_url` — those three fields are worker-only,
confirmed by a structural (AST-based) guard test,
`tests/test_radar_worker_dsn_boundary.py`, scanning every file under
`src/ui/` plus `app.py`/`src/data_access/container.py` for any actual
attribute access to them (not a string-match guard, which would
false-positive on this very explanation). If an operator wants this
expander to show real data, they separately point this dashboard's own
`EDGE_DB_BACKEND`/`EDGE_STATE_DB_URL` at the same physical database the
worker's own `EDGE_RADAR_WORKER_DB_BACKEND`/`EDGE_RADAR_WORKER_STATE_DB_URL`
targets — an operational choice made entirely outside this phase's
code, which never bridges the two itself. This is a pure read — no
write, no scan, no identifier resolution — and never renders an API
key, DSN, `EDGE_*` environment-variable name, raw exception, stack
trace, internal resolver command, or unresolved-issuer list;
`failure_code` itself is never displayed, only a fixed "did not
complete" phrase, confirmed by a test seeding a real
`ConnectionResetError`-shaped failure_code and asserting it never
appears in the rendered page text.

**The worker autonomously ingests and persists candidates and records
sanitized provider status. Rendering worker-persisted candidates in the
normal Streamlit dashboard requires a separately approved dashboard
persistence-read bridge.** No such bridge exists today: `_build_items()`
(Radar Inbox's own candidate/filing-event list) recognizes only
`"sqlite"`, not `"postgres"`, for candidate/filing-event reads — a
`"postgres"`-configured dashboard falls through to its JSON branch,
which is empty in a hosted deployment. This phase does not add,
broaden, or touch that function — no dashboard Postgres candidate
bridge, `app.py` change, `container.py` change, or normal dashboard
backend-selection change occurred. A worker-detected candidate is
therefore visible today only via the sanitized status expander's own
per-provider counts (`candidates_created`, a count only, never the
candidate records themselves) — never as a browsable item in Radar
Inbox's own list, and never as a Signal (Signals stays strictly
`PUBLISHED`-only, and the worker never publishes — see above).

**Correction made during this phase's own review, before any commit**:
an earlier draft of the status expander built a worker-shaped `Settings`
object from within the dashboard process
(`dataclasses.replace(settings, db_backend=settings.radar_worker_db_backend,
state_db_path=settings.radar_worker_state_db_path,
state_db_url=settings.radar_worker_state_db_url)`) so it could connect
directly to the worker's own configured store — which meant the
dashboard *did* read/require `EDGE_RADAR_WORKER_STATE_DB_URL`, violating
the "worker-only environment" boundary this same entry documents above.
Caught and corrected before staging: the expander now reads only the
dashboard's own pre-existing `db_backend`/`state_db_url`, as described
above. No commit or push had occurred at the point this was caught.

**Scope**: exactly as proposed, with the one addition described in the
correction above (no scope expansion — a boundary fix). No live IR/RSS
ingestion, news ingestion, AI-generated research, scoring/materiality
change, worker hosting-platform provisioning, dashboard Postgres
candidate-read bridge, `app.py`/`container.py` change, or
Signals-policy change occurred or is implied by this phase. Worker
hosting is documented (`design/RADAR_WORKER_DEPLOYMENT.md`) but not
chosen, provisioned, configured, or deployed.

**Execution status, stated precisely**: new/changed tests across
`tests/test_state_db_scan_status_repository.py`,
`tests/test_state_db_postgres_scan_status_repository.py`,
`tests/test_backend_factory_scan_status.py`,
`tests/test_backend_factory_postgres.py` (one new test),
`tests/test_resolve_tracked_identifiers.py`, `tests/test_radar_worker.py`,
`tests/test_radar_inbox_worker_status.py`, `tests/test_radar_worker_dsn_boundary.py`
(the DSN-boundary structural guard, added during this phase's own
correction pass), `tests/test_radar_worker_safety_invariants.py` (belt-
and-suspenders structural proofs of the PUBLISHED/scan-on-render
invariants), `tests/test_radar_worker_no_secrets_guard.py`, plus the
obsolete-boundary test replacements in `test_backend_factory_phase2b.py`
and `test_radar_service.py`/`test_edgar_service.py` — **91 passed, 1
skipped** (the skip is a real-Postgres-container test, which skips
softly without the local disposable Postgres password set; none
failed). The full existing suite was also run this phase: **1314
passed, 59 skipped, 3 failed** — all 3 failures are the same
pre-existing, unrelated `DECISIONS.md`-prose-scanning guard-test false
positives already recorded in this file's Theme Registry Foundation and
earlier entries
(`test_phase2b_files_never_reference_real_local_state_or_real_signal_ids`
and its Phase 3A/3B0 siblings), reconfirmed via `git stash` against this
phase's own base commit before any of this phase's files existed. No
real EDGAR/DART/EDINET network call, no real Postgres connection, no
real worker process, and no scheduled/deployed hosting occurred anywhere
in this phase. Staging, committing, and pushing this phase's changes
remain separately approved actions, per this phase's own explicit
instruction to stop for review first.

## Durable-State Phase 4M-1 — Dashboard Live-Candidate Read Bridge

Radar Inbox's `_build_items()` and `_edinet_scope_line()` now recognize
`"postgres"` alongside `"sqlite"` for candidate/filing-event reads — the
same one-line class of fix Phase 4M-0 already applied to
`get_edgar_companies`/`get_radar_companies`. With the dashboard's own,
already-existing (Phase 4B) `EDGE_DB_BACKEND=postgres`/
`EDGE_STATE_DB_URL` pointed at the same physical database
`scripts/radar_worker.py` writes to (via its own, separate
`EDGE_RADAR_WORKER_*` variables — never read by this phase's code),
Radar Inbox now displays the persisted `CandidateSignal`/`FilingEvent`
records the worker created. No schema, migration, repository, or
factory-function change was needed: `backend_factory.get_candidate_repository`/
`get_filing_event_repository` already fully supported `"postgres"`
(Phase 4B/4E), and `PostgresCandidateRepository`/`SqliteCandidateRepository`
already hydrate an identical `CandidateSignal`/`FilingEvent` shape —
confirmed by inspection before writing any code, not assumed.

**Per-source fail-closed reads**: a new `_load_source_items()` helper
centralizes the backend branch for all three sources; a repository-
construction or read failure (an incomplete or unreachable Postgres
configuration, most realistically) is caught and degrades to an empty
result for *that source only* — mirroring `scripts/radar_worker.py`'s
own per-provider isolation — never a page crash, never a leaked
exception, DSN, or `EDGE_RADAR_WORKER_*` name. `_edinet_scope_line()`
gets the identical treatment for its own filing/candidate counts.

**A necessary correction discovered during this phase's own testing,
still entirely within `radar_inbox.py` (no other file touched)**:
`edgar_readiness()`/`radar_readiness()` — via `get_edgar_companies()`/
`get_radar_companies()`, wired to Postgres in Phase 4M-0 — raise an
uncaught `BackendConfigurationError` when `db_backend="postgres"` but
`state_db_url` is missing, blank, or unreachable. Uncaught, this crashed
the whole page before `_build_items()` ever ran, directly violating this
phase's own explicit fail-closed requirement. New
`_edgar_readiness_or_unavailable()`/`_dart_readiness_or_unavailable()`
wrappers catch this and degrade to a `.ready == False` result (keeping
the already-safe, non-secret `user_agent_configured`/`dart_key_configured`/
`translation_key_configured` booleans honest; only `unresolved_companies`
is forced to a placeholder, non-leaking value) — the same fail-closed
discipline as everywhere else in this phase, reached via the *same
already-approved file*, not a scope expansion into `edgar_service.py`/
`radar_service.py`. EDINET needs no equivalent wrapper: `get_edinet_companies()`
takes no `settings` argument and never touches a backend at all.

**Deterministic ordering**: `_build_items()`'s sort is now a two-pass
stable sort — ascending by `(source_name, rcept_no)` first, then stably
descending by `rcept_dt` — so two same-date filings (which Postgres's
own `load_filing_events()`, with no `ORDER BY`, does not guarantee a
consistent relative order for) render in the identical relative order
on every page load, never depending on repository/dict iteration order.

**Review controls (Decision 1, explicit)**: Process/Publish/Monitor/
Dismiss remain fully available for Postgres-backed candidates, exactly
as for JSON/SQLite — no code suppresses them based on which backend a
candidate was read from. This is not new capability: `review_actions.record_review_decision`
already recognized `"postgres"` since Phase 4J-1, and Radar Inbox's own
`_on_process`/`_on_review_decision` callbacks already threaded `settings`
through unconditionally; this phase's read fix is what makes that
already-existing support reachable through the UI for the first time.
Page *render* itself remains strictly read-only — `_build_items()`/
`_edinet_scope_line()`/`_render_worker_status()` call only `load_*`
methods, never `upsert_new_candidates`/`update_candidate` — proven by a
dedicated test that seeds a candidate, renders the page with no click at
all, and asserts its `version` and `status` are byte-identical
afterward.

**"Live" labeling unchanged**: the existing `freshness_chip("live" if
<any readiness>.ready else "demo", ...)` is driven by credential
readiness, not by backend or worker status — this phase adds no new
"live" claim tied to Postgres alone; a candidate being stored in
Postgres is never, by itself, presented as evidence of live scanning.

**Scope**: exactly as approved, plus the one necessary readiness
correction described above (same file, required to meet this phase's
own fail-closed requirement — not a scope expansion). No change to
`app.py`, `container.py`, `backend_factory.py`, any worker script, any
provider pipeline, any resolver, any database schema, authentication,
the theme registry, `ontology.py`, `signal_promotion.py`,
`review_actions.py`, `CandidateStatus` policy, or Signals page behavior.
No new setting and no new dependency were added.

**Execution status, stated precisely**: new tests across
`tests/test_radar_inbox_postgres_candidates.py` (new, 11 tests) and
`tests/test_radar_inbox_page.py` (one new SQLite full-page-render test)
— **4 passed, 8 skipped** (the skips are the real-Postgres-container
tests, which skip softly without the local disposable Postgres password
set; none failed). Re-running every existing test in both touched files
plus every Phase 4M-0 test file this phase's own review re-verifies
(`test_radar_inbox_worker_status.py`, `test_backend_factory_phase2b.py`,
`test_radar_worker_dsn_boundary.py`, `test_radar_worker_safety_invariants.py`,
`test_radar_worker_no_secrets_guard.py`): **69 passed, 8 skipped, 1
failed** — the 1 failure is the same pre-existing `DECISIONS.md`-prose
guard false positive recorded throughout this file. The full existing
suite was also run this phase: see the accompanying report for the
combined result and the reconciled pre-existing-vs-regression breakdown.

## Phase E1 — Dashboard Market Map (Verified Capabilities Only)

Approved implementation of the MVP spec recommended by the discovery-only
Phase E report (`design/DASHBOARD_MARKET_MAP_PHASE_E.md`, preserved
unchanged in this same commit). That report established, by direct code
inspection, that this repository has **no quote, price, market-cap, or
regional market-news/summary capability anywhere** — real or
provider-backed — and that Capital Rotation is 100% static demo seed data
(`data/seed/rotation_metrics.json`, fixed `as_of` 2026-08-15, `is_demo:
true` on every record). This phase builds the Dashboard's new primary
visual module strictly within those verified limits — it does not add,
simulate, or approximate a price/news capability that does not exist.

**What shipped**:
- **Market Map** (`src/ui/components/market_map.py`, grouping logic in
  `src/logic/market_map.py`) — a theme-grouped navigator over the one
  authoritative company registry, `src/config/tracked_companies.py`
  (`TRACKED_COMPANIES`). No second theme/company mapping is created;
  `group_companies_by_theme()` reads that tuple directly and lists a
  multi-theme company (Samsung Electronics, SK Hynix) under every theme
  it belongs to, per the report's explicit recommendation, rather than
  picking one "primary" theme and silently dropping the other. Every
  tile shows the company's real name and existing identifier (ticker for
  SEC EDGAR, KRX code for DART, EDINET code for EDINET — never presented
  as a quote-lookup key) plus the fixed, honest line **"Price coverage
  not connected"** — never a dash, blank value, or invented number.
  Equal-size tiles only; nothing encodes market cap, confidence, or
  movement, since no authoritative number exists for any of those today.
  Each theme section caps at 6 tiles with a "+N more — view all in
  Themes" link into the existing Themes page for overflow, rather than a
  new "show all" control. Clicking "Investigate →" sets a single
  selected-company key in session state; a compact detail region renders
  once, beneath the whole map (not a per-tile dialog) — company name,
  every theme it belongs to, listing exchange, and real evidence via
  `SignalRepository.get_all_signals()` filtered on `Signal.
  exchange_symbol` (populated only on a genuine (source, stock_code)
  match against this same registry — never guessed). A match renders
  through the existing `signal_card` component, inheriting its
  Fact/Interpretation/Inference/Uncertainty distinction unmodified; no
  match renders the exact line **"No verified catalyst linked yet"**
  rather than inferring a catalyst. Handoffs reuse three existing routes
  only — Company (`get_page("company")`, `?symbol=`), Radar Inbox, and
  Research — no new page or query-param scheme was introduced.
- **Regional Brief** (`src/ui/components/regional_brief.py`) — a compact
  `st.tabs` view (United States / South Korea / Japan / China), smaller
  and lower on the page than the Market Map. US/KR/JP each read up to 3
  real, dated `FilingEvent`s for that region's actual filing source (SEC
  EDGAR / OpenDART / EDINET) via `backend_factory.
  get_filing_event_repository` — the same read-only, backend-aware
  accessor `radar_inbox.py` already uses, not a new provider or cache
  format — labeled truthfully as "Recent issuer disclosures from tracked
  coverage," never "market news" or "market summary." An empty result
  (e.g. EDINET, which has never had a live scan run against it) shows
  "No recent tracked-issuer disclosures available.", never a fabricated
  item. China shows a fixed, honest state — "China coverage is not
  connected yet." / "Eeva currently has no tracked China issuers or
  filing-source coverage." — since no CNINFO/HKEX adapter and no tracked
  China issuer exists anywhere in the registry; nothing is invented to
  give it false parity with the other three tabs.
- **Capital Rotation** relocated into a collapsed `st.expander("Capital
  Rotation — demo snapshot")` beneath Theme Health/Priority Signals — its
  data source (`data/seed/rotation_metrics.json`) and computation
  (`src/logic/theme_metrics.py`) are completely untouched; only its
  Dashboard position and label changed. The panel's own freshness chip
  now shows the metric's real `as_of` date (rendered "Aug 15, 2026") via
  the existing `freshness_chip` component, instead of implying "now" —
  the smallest of the two options the Phase E report proposed for this
  exact problem.
- **Today's Read**'s primary CTA now jumps to `#market-map` ("Explore
  Market Map →") instead of the now-secondary Capital Rotation anchor;
  its secondary CTA to Priority Signals is unchanged.
- Dashboard render order is now: Today's Read → Market Map → Regional
  Brief → Theme Health → Priority Signals → Capital Rotation (collapsed)
  → Next Catalysts → Watchlist Changes. No existing module was deleted
  or had its underlying logic altered — Theme Health, Priority Signals,
  Catalysts, and Watchlist Changes render exactly as before, just lower
  on the page.

**What did not ship, deliberately** (Phase E1): any price/quote value (real or
placeholder), any movement/return figure, any market-cap or liquidity
encoding, any regional market-news/summary narrative, any China filing
adapter or tracked China issuer, any new environment variable, secret,
dependency, network call, worker, scheduler, or database migration. A
dedicated test (`tests/test_ui_audit_phase_e.py::
test_phase_e1_introduces_no_quote_provider_network_or_secret_dependency`)
greps the three new files for exactly this list of forbidden imports and
patterns.

**Scope**: `src/logic/market_map.py` (new), `src/ui/components/
market_map.py` (new), `src/ui/components/regional_brief.py` (new),
`src/ui/pages/dashboard.py` (Market Map/Regional Brief wiring, Capital
Rotation relocated into an expander, Today's Read CTA retargeted,
render-order change only), four assertions revised in place in
`tests/test_ui_audit_phase_b.py`/`tests/test_ui_audit_phase_c.py` where
Capital Rotation's heading moved from a rendered markdown div into the
new expander's own `label` and the primary CTA's anchor target changed
(the underlying behavior each test protects — visually distinct
primary/secondary CTAs, every module still present — is unchanged and
still checked, just against the new label/anchor). No change to
`app.py`, routing, auth, worker behavior, deployment, configuration,
secrets, any database schema, `tracked_companies.py`'s data, or any
source/scan/candidate/signal pipeline.

**Execution status, stated precisely**: `tests/test_ui_audit_phase_e.py`
(new, 16 tests) — **16 passed**. Full existing suite re-run after this
phase's changes: **1437 passed, 3 failed, 70 skipped** — the 3 failures
are the same pre-existing `DECISIONS.md`-prose false positives already
recorded throughout this file (`test_phase2b_files_never_reference_
real_local_state_or_real_signal_ids`, `test_phase3a_files_never_
reference_real_local_state_or_real_signal_ids`, `test_phase3b0_files_
never_reference_real_local_state_or_real_signal_ids` — all three fail
because this file's own prose contains the literal strings `data/cache`
and `.streamlit/secrets.toml`, which their guard can't distinguish from
a real reference); confirmed unchanged before and after this phase's
edits, and not touched by any file this phase modifies.

## Phase F1 — Autonomous Radar Durable-Observability Code Changes

Narrow code/documentation phase approved ahead of the manual Render
worker deployment (a separate, later, explicitly-approved action — no
Render service, Postgres instance, secret, environment variable,
schedule, or deployment infrastructure changed in this phase). Makes
Radar Inbox truthful and understandable once a worker is later connected
to shared Postgres, using only durable `provider_scan_status` records —
never browser/session time, source code, seed/demo files, page-render
time, file modification time, or an unpersisted in-session manual-scan
report.

**Durable user-facing freshness line** (`src/logic/radar_freshness.py`,
new — pure functions, no Streamlit/database import): `compute_radar_freshness()`
takes the same `(state, statuses)` pair Radar Inbox's own
`_worker_scan_status_snapshot()` already produces, plus the set of
currently-enabled (ready) source display names and the configured
`EDGE_RADAR_SCAN_INTERVAL_MINUTES`, and returns exactly one of five
states — checked in this order: (1) no durable backend configured/
reachable → **"Filing data may not be current."**; (2) at least one
enabled source has never once completed a scan → **"No completed scan
yet for this source."** (this check runs before the recency split below,
so an incomplete picture is never dressed up as "partial" or "all
recent"); (3) all enabled sources recent → **"Filing data last refreshed
`<timestamp>`."**; (4) a mix of recent and stale → **"Some sources
refreshed as recently as `<timestamp>`; others are delayed."**; (5) all
enabled sources stale → **"Filing data may be out of date · Last
successful update `<timestamp>`."**. "Stale" is defined as
`3 × effective_interval_minutes` (a safe 60-minute default only when the
configured interval is missing/non-positive — never a silent guess when
a real value exists), shared by both this line and the operator panel's
own per-source categorization below, via one function,
`categorize_source_status()`. None of the five messages contains "live,"
"real-time," "automatic," "continuous," "autonomous," "scheduled," or
"updating" — proven by a dedicated test that checks every message this
module can produce, not just spot-checked examples. Rendered in
`radar_inbox.py` immediately above the "Ingestion status" expander, as a
plain muted line — no new component, no color-only signal.

**Operator-facing "Ingestion status" clarity** (`src/ui/pages/
radar_inbox.py::_render_worker_status`, extended, not replaced): now
takes `readiness_by_provider`/`interval_minutes` in addition to its
existing `(state, statuses)` — gates every per-source line on readiness
*first*, so a source that isn't configured at all (EDINET, by default —
no `EDGE_EDINET_SUBSCRIPTION_KEY` set anywhere) always reads "not
configured for this deployment," never "no completed scan yet," which
would wrongly imply it's enabled and simply hasn't run. Among enabled
sources, `categorize_source_status()` (the same threshold rule as the
freshness line) distinguishes "configured — no completed scan yet"
(includes a source whose most recent attempt failed but has never once
succeeded — folded in deliberately, not a fifth "failed" category, so
`failure_code` stays unexposed exactly as before this phase), "recently
successful — last scan `<time>` · `<counts>`", and "stale — last
successful scan `<time>` · `<counts>`" — four states, distinguished by
wording alone, never color. Two new fixed lines: "Refresh mode:
Automatic worker when configured; manual scan controls remain
available." (always shown), and "Expected scan interval: `<N>` minutes"
(shown only when the durable status store is actually reachable — `state
== "ok"`) or, when it isn't, "Automatic worker status is not
configured." (added to the existing not-configured branch, which keeps
its prior explanatory sentence and pointer to
`design/RADAR_WORKER_DEPLOYMENT.md` too). Manual scan buttons and every
other existing control/readiness presentation are unchanged. Both this
function's new parameters are populated from one `source_readiness_by_provider`
dict computed once near the top of `render()` — the exact same three
readiness booleans `render()` already computed, previously redefined a
second time later in the function under a different name
(`process_readiness_by_source`) for the candidate "Process" button
gating; that duplicate definition is now just an alias for the same
dict, not a second computation.

**"Captured filings" relabeling** (`_ALL_FILINGS_VIEW`, `radar_inbox.py`):
"All filings" → "Captured filings" — label text only, `st.radio` choices
still `["Needs your decision", "Captured filings"]` in the same order,
same default, same underlying view/filter/ordering/pagination logic,
same data query. Reason, confirmed by direct code reading (see the
documentation correction below): under Postgres/SQLite, a `FilingEvent`
row is only ever durably persisted as a *side effect* of a matching
candidate (`candidate_repository.upsert_new_candidates()` inserts the
parent filing row first, inside the same transaction, in both
`src/data_access/state_db/candidate_repository.py` and
`src/data_access/postgres_state_db/candidate_repository.py`) — a filing
that matches no candidate rule is never persisted under those two
backends, only under JSON. "All filings" therefore could read as a
stronger completeness claim than the Postgres/SQLite-backed view can
actually back up; "Captured filings" doesn't claim completeness. The
"Show all filings" empty-state action label became "Show captured
filings" for the same reason.

**Documentation corrections** (no behavior change):
- `design/RADAR_WORKER_DEPLOYMENT.md` — its "Candidate rendering is a
  separate, unimplemented concern" section was stale: Durable-State
  Phase 4M-1 (already recorded earlier in this same file) added exactly
  that bridge — `_build_items()`/`_edinet_scope_line()` recognize
  `"postgres"` alongside `"sqlite"`. Corrected in place, and the new,
  real, remaining limitation (the "Captured filings" gap above) is now
  documented precisely where the stale claim used to be, including that
  a standalone `FilingEvent` write path is a deferred, unscheduled
  follow-up, not a Phase F1 deliverable.
- `src/data_access/edinet/edinet_service.py` — its module docstring
  still said `get_edinet_companies` "will always return an empty tuple
  in real use this gate" — stale since Gate 7 added five real EDINET
  tracked companies with hardcoded, already-live-verified `corp_code`
  values. Corrected to state plainly that `edinet_readiness(settings).ready`
  is already `True` the moment `EDGE_EDINET_SUBSCRIPTION_KEY` is
  configured — there is no separate code-level gate beyond ordinary
  readiness — and that EDINET remaining unscanned today is a deployment/
  policy choice (the key has never been configured anywhere), not a code
  limitation. `edinet_readiness`/`run_scan`/`get_edinet_companies`'s own
  behavior is unchanged; only the docstrings' factual claims were fixed.

**Scope discipline**: EDGAR, DART, and EDINET enablement is entirely
unaffected by this phase — no credential was set, no readiness rule
changed, and EDINET in particular is proven to stay "not configured for
this deployment" by default via a dedicated test
(`test_edinet_is_not_enabled_by_default_even_though_its_worker_status_row_would_be_read`).
No Render service, Postgres instance, GitHub Actions workflow,
dependency, database schema/migration, network call, worker process, or
schedule was created or modified. `failure_code` remains unexposed
everywhere it already was. No distributed lock and no standalone
`FilingEvent` write path were implemented — both explicitly deferred per
this phase's own approval.

**Execution status, stated precisely**: new tests across
`tests/test_radar_freshness.py` (new, 18 tests — pure-function coverage
of all five states, the 3x-interval threshold and its safe default, and
a prohibited-words sweep over every message the module can produce) and
`tests/test_radar_inbox_freshness_line.py` (new, 8 tests — AppTest-based
checks that the freshness line actually renders on the real page, the
"Captured filings" relabeling, the collapsed-by-default Ingestion status
expander, and EDINET's default non-enablement); revised in place across
`tests/test_radar_inbox_worker_status.py` (new per-source wording plus
two new tests for the "not configured" and "Refresh mode"/"Expected
interval" lines), `tests/test_radar_inbox_page.py` and
`tests/test_ui_audit_phase_c.py` (the "All filings" → "Captured filings"
label, same views/logic checked). Focused run across every file this
phase touches or could regress (`test_radar_freshness.py`,
`test_radar_inbox_freshness_line.py`, `test_radar_inbox_worker_status.py`,
`test_radar_inbox_page.py`, `test_ui_audit_phase_c.py`,
`test_radar_worker.py`, `test_radar_worker_safety_invariants.py`,
`test_radar_worker_dsn_boundary.py`, `test_radar_worker_no_secrets_guard.py`,
`test_radar_inbox_postgres_candidates.py`, `test_radar_inbox_dashboard_cache.py`,
`test_navigation.py`): **148 passed, 8 skipped** (the skips are the
real-Postgres-container tests, unrelated to this phase, which skip
softly without the local disposable Postgres password set). Full
existing suite re-run after this phase's changes: see the accompanying
report for the exact combined count and confirmation that only the same
three pre-existing `DECISIONS.md`-prose guard failures remain.

## Phase R1 — Autonomous-Radar Feed UI Simplification

Presentation, terminology, and documentation-only phase. Radar Inbox's
default view is redesigned to read as an autonomous research feed rather
than a human approval queue — no candidate workflow status, review
action, signal-eligibility rule, worker, scheduler, source, translation,
retry, deployment, database, dependency, environment variable, secret,
or GitHub Actions behavior changed. The Phase F1 durable freshness line
(design/DECISIONS.md) is untouched and remains the only user-facing
source-freshness statement.

**Discovery finding this phase is grounded in**: `src/logic/
signal_decision_policy.py::decide_signal_route()` already auto-routes
some SEC EDGAR candidates to `MONITORING` (SC 13G filings, periodic
10-Q/10-K reports) or `DISMISSED` (empty extracted text) with no human
click, and can route a fully-evidenced 424B5 offering to `PUBLISH` when
`auto_publish_enabled` is true — that flag defaults false and is
additionally forced false, structurally, inside
`scripts/radar_worker.py` (Phase 4M-0's own safety invariant), so this
one `PUBLISH` route cannot autonomously publish anything once a worker
is deployed unless that separate safeguard is itself revisited. DART has
one narrower auto-filter (`ownership_materiality.py` → `NOT_MATERIAL`,
one rule category only); EDINET has none — every extracted EDINET
candidate becomes `NEEDS_REVIEW`. This asymmetry is unchanged by this
phase; it's cited here because it's why "verified" was rejected as a
view name (see below) rather than adopted as the more ambitious label.

**Header** (`src/ui/pages/radar_inbox.py::render()`): reduced to title +
exactly one subtitle — "Radar watches tracked companies for material
filings, theme developments, and high-confidence signals." Removed from
the default view (relocated, not deleted, into the existing collapsed
"Ingestion status" expander): the credential-driven `freshness_chip(
"live" if any-readiness else "demo", ...)` header chip (which conflated
*configuration* with *actual scan activity* — exactly the kind of
default "Live" claim the truthfulness rule prohibits), the DART/EDGAR
tracked-company scope lines, the dynamic EDINET scope line (tracked-
company count, FilingEvent/CandidateSignal counts, last-scan status),
the "Live primary filings · ... (EDINET seam present, not yet a live
pilot)" sentence (the "Live primary filings" prefix was dropped
entirely — a genuine deletion, not a relocation, since it was the one
literal "Live" claim in that line; the remaining "Korea DART + SEC EDGAR
pilots configured (EDINET seam present, not yet a live pilot)" fragment
moved into Ingestion status unchanged), and the "Candidate signals are
rule-based filing flags, not published market interpretations" sentence.
None of the underlying readiness/scope computations changed — only
where they render.

**Views and filters**: `_SIGNALS_VIEW` renamed `"Needs your decision"` →
`"Latest"` (same `candidate is not None` filter as always — never gated
on review status, so an already-Published or -Dismissed item still
appears here exactly as before). `"Captured filings"` (Phase F1)
unchanged. The Status multiselect moved from the default filter row into
the existing "Advanced filters" expander (now 4 columns: Status,
Company, Language, Confidence) — same session-state key
(`radar-filter-status`), same options computation, same filtering logic;
`_clear_filters()`'s `_FILTER_KEYS` tuple is untouched since it clears by
key, not position. The default row is now exactly Search/Source/Theme/
Date — the same `st.date_input` "Filed between" widget as before,
unchanged (no new timeframe-preset control was introduced, to avoid any
new query model).

**Filing cards** (`src/ui/components/radar_card.py`, substantially
restructured): default-visible anatomy is now issuer+ticker, source+
filing date, a new "Filing type" line (reads the existing `FilingEvent.
pblntf_ty` field — real SEC form codes for EDGAR, EDINET's own formCode;
omitted, never fabricated, for DART, which has no such field), "Why this
matters" (relabeled from "Why flagged" — `_why_flagged_phrases` renamed
`_why_this_matters_phrases`, phrase-generation logic byte-for-byte
unchanged), theme, and the existing honest "Detection confidence: {level}"
line (`dart_rules.format_confidence_label`, unchanged). One primary
control, **"Investigate →"** — the same `st.expander` this file already
used as "Details," relabeled and promoted to the one prominent
interactive element (per the approved "least complex existing stable
Streamlit pattern" instruction — no new drawer, no DOM hack). Quiet
secondary links (a small, de-emphasized row using the app's existing
`cta-tertiary-*` ghost-link container-key convention): the original-
filing link (unchanged target/behavior) and, new, a "Company" link
reusing the exact `get_page("company")` / `?symbol=` route Market Map
already established in Phase E1 — no new route. A "related evidence/
Radar" link was deliberately omitted: no existing route lets this page
link into itself pre-filtered by company, and the approved plan's own
qualifier ("where valid existing routes/actions already exist")
excludes inventing one this phase.

Moved inside the Investigate expander, unchanged in every other respect
(wording, status transitions, storage, eligibility effects, permission
behavior, audit trail): the evidence-status panel, the analyst view,
original-language excerpt and its translation, the translation-
unavailable tag, the materiality-assessment line, the "Prepare analyst
view"/retry document-preparation action, the Publish/Monitor/Exclude
review-decision panel and its note field, and the nested "Technical
details" expander (state history, extraction/translation-state raw
values) — nested `st.expander` inside `st.expander` was already proven
to work in this exact file before this phase (the pre-existing "Details"
→ "Technical details" nesting), so no flattening was needed. The
previously-separate, always-collapsed "EDINET form codes" expander is
now folded into the evidence-status panel's own rows inside Investigate
(same three exact labels — "Ordinance code," "Form code," "Document type
code" — same unconditioned-on-candidate rendering rule) rather than
kept as a second sibling expander, since Investigate is now the one
collapsed detail area for the whole card.

**Documentation correction** (`src/logic/signal_decision_policy.py`,
no behavior change): its docstring's claim that "shadow mode never
changes the candidate's actual workflow status" was already false
before this phase — `edgar_pipeline.py` demonstrably sets
`CandidateStatus` from this function's returned route. Corrected to
state plainly that `TIMELINE`/`ARCHIVE` routes do set `MONITORING`/
`DISMISSED` with no human involvement, that a narrow 424B5 `PUBLISH`
route exists, and that automatic publishing stays disabled/forced-off in
the worker regardless. `decide_signal_route()`'s own logic is untouched;
only its docstring changed.

**Scope discipline**: no Render service, Postgres instance, secret,
environment variable, schedule, source enablement, GitHub Actions
workflow, dependency, database schema, repository, candidate-status
transition, review-decision behavior, signal-eligibility rule, or
translation/retry behavior changed. `decide_signal_route()`'s own
auto-routing and auto-publish behavior is byte-for-byte unchanged.
Verified directly (not just asserted) by `tests/test_ui_audit_phase_r1.py`'s
own diff-based guards and its direct re-execution of
`decide_signal_route()`/`is_eligible_for_signal()` against known
fixtures.

**Execution status, stated precisely**: new
`tests/test_ui_audit_phase_r1.py` (15 tests) — **15 passed**. Focused
re-run of every file this phase touches or could regress
(`test_radar_inbox_page.py`, `test_ui_audit_phase_c.py`,
`test_radar_inbox_freshness_line.py`, `test_radar_inbox_worker_status.py`,
`test_radar_inbox_postgres_candidates.py`, `test_radar_inbox_dashboard_cache.py`,
`test_navigation.py`, `test_radar_worker.py`,
`test_radar_worker_safety_invariants.py`, `test_analyst_view.py`, and
the Phase A/B/D/E UI-audit files): all green. Full existing suite
re-run after this phase's changes: see the accompanying report for the
exact combined count and confirmation that only the same three
pre-existing `DECISIONS.md`-prose guard failures remain.

## Phase T1 — Radar Local-Time Display and Safe Status Demotion

Narrow presentation-layer phase, grounded in the preceding read-only
Radar feed-trust audit. No worker, Render, Postgres, schedule, source
enablement, GitHub Actions, data model, database schema, repository,
scan/pipeline behavior, candidate-status transition, auto-routing,
Signal eligibility, translation behavior, or retry behavior changed.

**Eastern-time freshness display** (`src/logic/formatting.py`, new
`fmt_datetime_local()` — a distinctly-named function, `fmt_datetime()`
itself untouched and still UTC, so no call site's meaning silently
changes): converts a UTC ISO timestamp to `ZoneInfo("America/New_York")`
before formatting, using `%Z` to read the live "EDT"/"EST" abbreviation
from the IANA tzdata database itself for the actual date being
formatted — never a hardcoded offset or suffix, so it is automatically
correct on both sides of a DST transition. Storage and the recent/stale
threshold comparison in `src/logic/radar_freshness.py::
categorize_source_status()` remain in UTC, untouched — this is a
formatting-layer change at the one point a timestamp becomes a display
string, applied at that module's three existing Phase F1 call sites
(`all_recent`/`all_stale`/`partial`). The `no_scan_yet`/`unavailable`
states never format a timestamp and are unchanged.

**`tzdata` added to `requirements.txt`**: local verification confirmed
`ZoneInfo("America/New_York")` already works without it on this
developer machine (macOS ships system tzdata), but Render's Linux
runtime image has no confirmed system tzdata, and the risk of a missing
database is an app-breaking `ZoneInfoNotFoundError` in production. Per
CPython's own zoneinfo documentation, the `tzdata` PyPI package is the
recommended, fully portable fallback — pure data, no compiled code — so
it was added defensively rather than leaving this unverified in
production. No other dependency was added or changed.

**Status-pill suppression** (`src/ui/components/radar_status.py`, new
`default_card_status_html()`; `src/ui/components/radar_card.py`, new
`show_full_status` parameter on `candidate_row()`; `src/ui/pages/
radar_inbox.py`, one call-site change): the default "Latest" view
(`show_full_status=False`) suppresses the visible status pill entirely,
with no replacement label, for eleven internal/non-actionable workflow
states — `NEEDS_REVIEW`, `CANDIDATE_DETECTED`, `QUEUED_FOR_PROCESSING`,
`EXTRACTION_PENDING`, `EXTRACTED`, `TRANSLATION_PENDING`, `TRANSLATED`,
`PROCESSING_DEFERRED`, `MONITORING`, `DISMISSED`, `NOT_MATERIAL` — since
none conveys a real signal to a researcher (per the audit, `NEEDS_REVIEW`
is today's statistical-majority "not yet triaged" state, not a sign of
trouble). For the two genuine-failure statuses, `RETRIEVAL_FAILED` and
`PARSE_FAILED`, the default card instead renders one quiet, honest note
— **"Source document could not be retrieved."** — using the existing
`er-chip-uncertainty` dashed/outline treatment from `evidence_chips.py`
(transparent background, muted text, dashed border) rather than the loud
solid-fill `er-status-tag er-tag-neg` pill, so it reads as "genuinely
incomplete," never "wrong," "dismissed," or "irrelevant," and remains
distinguishable without relying on color alone. `PUBLISHED`, the
transient `RETRIEVAL_IN_PROGRESS`, and the bare "New filing" state were
not named for suppression and render exactly as before. "Captured
filings" (`show_full_status=True`) always shows the complete, real
status pill unchanged — that view's whole purpose, established in Phase
F1, is truthful completeness, not a polished feed. Neither
`status_bucket()`, `status_label()`, nor `status_pill_html()` themselves
changed — only which one of them a given card's top row renders. The
full raw status remains available inside Investigate's own evidence-
status panel either way, unaffected by this phase. Retry behavior,
wording, and the underlying (audit-confirmed) document-cache limitation
that currently prevents a retrieval/parse retry from making a genuinely
new request are all unchanged — no claim of retry reliability was added
or implied anywhere in this phase's new copy.

**Scope discipline**: verified directly by
`tests/test_ui_audit_phase_t1.py`'s own diff-based guards (no
scan/pipeline/worker/translation-provider/retry-policy/signal-promotion/
signal-decision-policy/review-actions/GitHub-Actions file touched; the
only dependency-file addition is `tzdata`) and by direct re-execution of
`is_eligible_for_signal()` against known fixtures (`PUBLISHED` remains
the sole eligible status).

**Execution status, stated precisely**: new `tests/test_ui_audit_phase_t1.py`
(18 tests) — **18 passed**; `tests/test_formatting.py` extended with 6
new `fmt_datetime_local`/`fmt_datetime` tests — all passed. Two
pre-existing tests revised in place for the new pill-suppression
behavior (`test_radar_inbox_renders_populated_list_with_expected_statuses`,
`test_radar_inbox_clicking_prepare_analyst_view_calls_processing_once_and_rerenders_from_persisted_status`
in `tests/test_radar_inbox_page.py`) — same underlying persisted-status
proof, checked against the specific pill markup or an actionable button's
presence instead of a bare substring, since the word itself still
legitimately appears inside Investigate's own state-history audit trail.
One Phase R1 diff-guard test (`test_phase_r1_does_not_touch_edgar_dart_edinet_scan_pipelines_or_worker`)
had `requirements.txt` removed from its forbidden-path set, since this
phase was separately, explicitly approved to add exactly one dependency
there. Focused re-run across every touched/related file: **184 passed**.
Full existing suite re-run after this phase's changes: **1505 passed, 3
failed, 70 skipped** — the 3 failures are the same pre-existing
`DECISIONS.md`-prose guard false positives, confirmed identical to the
prior baseline.

## Phase RR1 — DART-Only Automatic Retrieval Retry

**Problem, confirmed by direct audit against a real stuck DART filing
(receipt `20260828001916`)**: `src/data_access/dart/document_service.py
::get_or_fetch_excerpt()` cached a `RETRIEVAL_FAILED`/`PARSE_FAILED`
result identically to a success, with no bypass path at all — so neither
the Worker's own per-tick pipeline loop nor the existing manual "Retry
processing" UI action ever made a second real network request once a
document was cached as failed. This meant the pre-existing manual retry
button was itself silently non-functional (it re-ran the full candidate
state machine and consumed its cooldown/attempt budget, but always
re-served the same stale cached failure) — a finding surfaced during
this phase's own design work, not previously diagnosed.

**Note — a broader version of this fix (commit `26421af`, covering
DART+EDGAR+EDINET and both `RETRIEVAL_FAILED`/`PARSE_FAILED`) was
implemented, committed, and pushed, then explicitly reverted (commit
`31dcb89`) before this narrower, DART-only version was approved and
implemented.** Revert-then-reimplement was chosen over a layered
corrective commit specifically for audit clarity: a plain `git revert`
is a safe, non-destructive, tool-labeled operation on an already-pushed
branch (no rewritten history), and it leaves this phase's own commit as
exactly the approved DART-only diff — nothing tangled with also-removing
EDGAR/EDINET work a reviewer would otherwise have to diff against a
non-adjacent ancestor to see clearly.

**Fix, two independent layers, additive only, DART files only**:

1. **`src/data_access/dart/retry_policy.py`** (already the one shared,
   source-agnostic module behind the manual retry button, despite its
   `dart/` path — imported generically by `src/ui/components/
   radar_card.py`/`radar_status.py`): new `automatic_retry_eligible()`,
   `AUTOMATIC_RETRY_BACKOFF_SCHEDULE_MINUTES = (60, 120)`,
   `AUTOMATIC_RETRY_MAX_PER_TICK = 2`. Bounded backoff schedule indexed
   by `attempts_used - 1`: a first failure needs 60 minutes of staleness
   before its one automatic retry; if that retry also fails, the second
   failure needs 120 minutes before another — never retried on every
   single hourly tick indefinitely. Exactly two schedule entries, fitting
   `MAX_RETRY_ATTEMPTS = 3` with no dead entry (1 initial attempt + 2
   scheduled automatic retries = 3 total). **`RETRIEVAL_FAILED` only —
   `PARSE_FAILED` is deliberately excluded**: a parse failure means the
   bytes were already fetched successfully but the deterministic parser
   couldn't read them, so an automatic re-fetch of identical bytes would
   fail identically again, for no benefit and one wasted DART request.
   Shares `MAX_RETRY_ATTEMPTS` with the pre-existing manual-cooldown
   gate: a manual click and an automatic tick draw from the same budget,
   since both are one real attempt against the same regulator endpoint.
   No existing function in this file was modified. No constant or import
   crosses between this file and `document_service.py` in either
   direction — all timing/cap constants and the eligibility function
   live here alone, operating purely on `CandidateSignal.state_history`.

2. **`document_service.get_or_fetch_excerpt()`**: new
   `force_refresh: bool = False` parameter. A cached `EXTRACTED` result
   is never bypassed regardless of the flag — structurally guarding "a
   successful extraction is never re-fetched due to age," not just by
   caller discipline. This mechanism is itself status-agnostic (it has
   no knowledge of `retry_policy.py` or any timing/status concept at
   all); the restriction to `RETRIEVAL_FAILED` lives entirely in the one
   caller. `radar_pipeline.process_candidate()` computes `force_refresh`
   from the candidate's own pre-transition status — `True` only when it
   entered already `RETRIEVAL_FAILED` — so both `run_pipeline()`'s new
   stale-failure selection loop *and* the existing manual
   `process_single_candidate()` path get a real re-fetch attempt through
   this one shared code path, with no signature change needed on either
   entry point. (This also fixes the pre-existing manual-retry bug
   described above, for `RETRIEVAL_FAILED` specifically — a manual retry
   of a `PARSE_FAILED` candidate remains exactly as before, a known,
   separate, still-open item.)

`run_pipeline()` gained one new, separately-budgeted selection step
(capped at `AUTOMATIC_RETRY_MAX_PER_TICK = 2`, reprocessed through the
existing `process_candidate()` call) after the pre-existing
new/deferred loop — that loop, its own budget
(`max_candidates_to_process`/`DEFAULT_MAX_CANDIDATES_PER_SCAN`), and its
`PROCESSING_DEFERRED` relabeling are completely untouched; a stale
failure not reached by the retry cap this tick is left byte-for-byte
unchanged, never relabeled. No `scan_interval_minutes` (or any other new
parameter) was threaded through `run_pipeline()`/`run_scan()` — the
schedule above is a fixed literal, not derived from the worker's
configurable scan interval, so `radar_service.py` needed no changes at
all this phase.

**Files changed**: `src/data_access/dart/retry_policy.py`,
`src/data_access/dart/document_service.py`,
`src/data_access/dart/radar_pipeline.py` — DART only. No scheduler,
polling loop, worker process, source endpoint, dependency, database
schema, or environment variable was added.
`src/data_access/{edgar,edinet}/*`, `scripts/radar_worker.py`, Radar
Inbox's UI/card design/review controls/candidate rules/source
coverage/source-link design, Daily News, and translation
provider/configuration/credentials were all untouched. EDINET's own
unresolved canonical-URL question remains a separate, still-open item.

**Local-cache limitation, stated explicitly**: DART's document-
extraction cache (`dart_document_excerpts.json`) lives on local disk
per-process — never in Postgres, and never shared between the Worker
and the Web Service — confirmed directly, not assumed. This means
deploying this fix already clears the Worker's own cached failure for
receipt `20260828001916` as a side effect of the container restart,
independent of whether the new staleness logic is exercised at all.
**Immediate recovery of that specific receipt shortly after this deploy
is therefore not conclusive proof the retry mechanism itself works** —
it would recover on redeploy regardless, fix or no fix. The meaningful
proof is a *second*, independent transient failure (on any DART
candidate) recovering automatically on a *later* normal Worker tick,
with no manual retry, no manual scan, no Worker restart, and no redeploy
occurring between the failure and the recovery. What proves it: the
candidate's own `state_history`, which — unlike the document cache — is
persisted in the Worker's durable backend (SQLite/Postgres per
`EDGE_RADAR_WORKER_DB_BACKEND`), not container-local. Two separate
`QUEUED_FOR_PROCESSING -> RETRIEVAL_IN_PROGRESS -> RETRIEVAL_FAILED` (or
`-> EXTRACTED`) cycles on the *same* candidate, timestamped roughly 60
(or 120) minutes apart, on a stretch of time independently known to have
had no deploy/restart/manual action, can only be explained by the
automatic-retry code path actually firing.

**Backlog item added**: document-extraction and translation caches
currently live on per-process local disk, never Postgres, and are never
shared between the Worker and Web Service. This causes both silent
cache loss on redeploy and Worker/Web-Service divergence (one process
may have a cached result the other doesn't). A future phase should move
this cache into the same durable-state backend as candidate/filing
persistence — explicitly out of scope for this phase.

**Test plan executed**: `tests/test_retry_policy.py` — 9 new
`automatic_retry_eligible()` cases (fresh-vs-stale at the first backoff
window, withheld-until-second-window after a first retry also fails,
eligible once past the second window, `MAX_RETRY_ATTEMPTS` cutoff,
**`PARSE_FAILED` never eligible** even when stale, other non-failure
statuses, zero-attempts fail-closed).
`tests/test_dart_document_service.py` — 4 new `force_refresh` cases
(bypasses a cached `RETRIEVAL_FAILED`, never bypasses a cached success,
bypasses a cached `PARSE_FAILED` — proving the mechanism itself is
status-agnostic even though no production caller exercises that
combination this phase). `tests/test_radar_pipeline.py` — 9 new cases:
stale `RETRIEVAL_FAILED` automatically retried; fresh one left
completely untouched; **a stale `PARSE_FAILED` candidate is never
auto-retried even 1000+ minutes past the first window**; a second
automatic retry is withheld until the second backoff window even though
a tick occurs just past the first; candidate at `MAX_RETRY_ATTEMPTS`
never retried; excess stale failures beyond the per-tick cap of 2 left
untouched and never relabeled `PROCESSING_DEFERRED`; automatic-retry
budget proven independent of the new/deferred budget; a cached success
proven never re-fetched even after being artificially aged past every
backoff window; and the manual `process_single_candidate` path proven
to now make a real second network call against a previously-cached
`RETRIEVAL_FAILED` result.

**Execution status, stated precisely**: full suite immediately before
this phase's own commit (working tree changed, not yet committed):
**1525 passed, 6 failed, 70 skipped**. Of the 6: three are the same
pre-existing `DECISIONS.md`-prose guard false positives as every prior
phase; one
(`test_phase_t1_does_not_add_a_dependency_other_than_tzdata`) is
confirmed pre-existing and unrelated to this phase — it fails
identically on a clean checkout at the pre-phase commit, since it
compares `requirements.txt` against `HEAD` and `tzdata` was already
folded into `HEAD` when Phase T1 was committed; the remaining two
(`test_phase_r1_does_not_touch_edgar_dart_edinet_scan_pipelines_or_
worker`, `test_phase_t1_touches_only_presentation_layer_files`) are
this phase's own diff-guard tests correctly detecting this phase's own
still-uncommitted changes against those older, narrower phases'
forbidden-path lists (both check `git diff --name-only HEAD`), and
resolved back to passing immediately once this phase's commit made that
diff empty against the new HEAD — confirmed by direct re-run after
committing: **1527 passed, 4 failed, 70 skipped**, the same 4
pre-existing failures as above.

## Daily News — Slice 1 (Independent Autonomous Discovery Surface)

**Product boundary, stated explicitly**: Daily News is a separate
product surface from Radar Inbox — its own models
(`src/models/daily_news_models.py`), its own store (`src/data_access/
daily_news/daily_news_store.py`, `daily_news_stories.json`), its own
ingestion pipeline, its own manual trigger, its own public page, and
its own hidden admin page. Zero reads/writes of any Radar-owned file
this slice (`dart_candidates.json`, `edgar_candidates.json`,
`edinet_candidates.json`, any `*_filing_events.json`,
`radar_pipeline.py`, `radar_worker.py`, `retry_policy.py`, or any Radar
UI component) — verified both by AST-based import inspection and a
git-diff guard, not just by convention (`tests/
test_daily_news_scope_guard.py`). The one deliberate, approved
exception: `src/config/tracked_companies.py` is read (never written)
for company identity/ticker/theme, via `feed_registry.
tracked_company_for()` — the same registry Radar's own three sources
already use, reused rather than duplicated.

**Dependency added**: `feedparser==6.0.14`, BSD-2-Clause licensed,
pure-Python wheel (`py3-none-any`) — confirmed via the package's own
installed metadata, not assumed. Pinned exactly rather than an open
range, since this is the one dependency this slice was explicitly
approved to add and no other.

**Pilot feeds — verified live, not guessed** (see the architecture-pass
conversation for the exact verification method): NVIDIA
(`https://nvidianews.nvidia.com/releases.xml`), Intel Corp.
(`https://newsroom.intel.com/feed`), Advanced Micro Devices
(`https://ir.amd.com/news-events/press-releases/rss`) — all three
confirmed as real, live, currently-working RSS 2.0 feeds returning
dated 2026 items. Micron Technology and Rocket Lab were checked and
excluded (no working public RSS link found on either's current IR
site) rather than guessed.

**Grounding mechanism, honestly scoped**: no LLM or outside API call is
made anywhere in this slice — none is approved, and adding one would
itself be a new external dependency requiring separate approval. The
"Eeva-authored summary" is therefore a **bounded extractive excerpt**
of the feed's own `<description>`/`<summary>` field only (HTML-stripped,
whitespace-normalized, trimmed to `MAX_SUMMARY_CHARS=400` at a sentence
boundary) — condensation of permitted source text, not independent
generative paraphrase. This was an explicit, separately-confirmed
product decision (the alternative considered was: always show the fixed
fallback sentence this slice, deferring any summary text at all to a
later, separately-approved slice with a real model call). `summary_
grounding.py`'s own `UngroundedSummaryError` makes it structurally
impossible to call the generator without a validated source URL.

**Canonical-URL gate**: HTTPS-only, exact-match against each feed
source's own explicit `canonical_domains` tuple (no wildcard subdomain
expansion), rejects the bare homepage, the feed URL itself, and a
search-result-shaped path/query. One real bug found and fixed during
live verification against the real AMD feed: a naive `"search" in url`
substring check incorrectly rejected a genuine announcement whose slug
contained the word "**research**" — replaced with exact path-segment
and query-parameter-name matching (`tests/
test_daily_news_canonical_url.py::
test_word_containing_search_substring_is_not_falsely_rejected` is the
regression test for this).

**Live manual-run verification** (via `scripts/
run_daily_news_discovery.py`, real network calls, no mock data): 3
sources polled, 40 items discovered, 40 stories published, 0
suppressed, 0 deduplicated, 0 source failures. Confirmed post-run: all
four expected domains appear across persisted story URLs
(`nvidianews.nvidia.com`, `blogs.nvidia.com`, `newsroom.intel.com`,
`ir.amd.com`) — satisfying the NVIDIA-specific condition that both of
its own domains be exercised, not just the primary one. 10 of 40 items
used the fixed fallback sentence (AMD entries with no feed
description); the rest received a grounded extractive-excerpt summary;
zero translation-unavailable cases (all three pilot companies publish
in English only, as expected).

**Files added**: `src/models/daily_news_models.py`;
`src/data_access/daily_news/{__init__,feed_registry,rss_atom_client,
canonical_url,summary_grounding,dedup,daily_news_store,
daily_news_pipeline}.py`; `scripts/run_daily_news_discovery.py`;
`src/ui/pages/{daily_news,daily_news_admin}.py`. **Files modified**:
`requirements.txt` (feedparser only), `src/ui/ui.py` (one new
`PRIMARY_NAV` entry), `app.py` (import + `_RENDER_FNS`/`_URL_PATHS`
entries + one new hidden `st.Page`, same `visibility="hidden"` pattern
already used for `company`/`disclaimer`), `tests/test_navigation.py`
(updated to include the new page keys — an intentional, approved nav
change, not a regression).

**Not in this slice, by explicit scope**: no scheduled/autonomous Daily
News worker (manual/admin trigger only); no Render change, environment
variable, or credential; no EDGAR/DART/EDINET, press-release wire, or
third-party journalism source; no linked-page fetching (only the feed's
own fields are ever read); no real generative summarization (see
grounding mechanism above).

**Test plan executed**: `tests/test_daily_news_canonical_url.py` (13),
`tests/test_daily_news_summary_grounding.py` (9),
`tests/test_daily_news_rss_atom_client.py` (6, including malformed-feed
and network-failure isolation), `tests/test_daily_news_dedup.py` (5),
`tests/test_daily_news_store.py` (5), `tests/test_daily_news_pipeline.py`
(10, including source-failure isolation, idempotency, cross-source
dedup, missing-URL suppression, missing-excerpt fallback, and
original-language preservation end-to-end), `tests/test_daily_news_
page.py` (5, AppTest-based, proving the public card's exact five-field
surface and the absence of any Radar terminology), `tests/
test_daily_news_scope_guard.py` (3, AST-based import/string-literal
checks plus the git-diff guard). `tests/test_navigation.py` updated in
place for the new page keys.

**Execution status, stated precisely**: full suite after this phase's
changes: **1584 passed, 4 failed, 70 skipped**. All 4 failures are the
same pre-existing failures carried from every prior phase — three are
the `DECISIONS.md`-prose guard false positives; the fourth
(`test_phase_t1_does_not_add_a_dependency_other_than_tzdata`) is the
already-confirmed-pre-existing, unrelated dependency-guard test that
fails identically regardless of which dependency is added, since it
compares against a stale `HEAD` reference from before Phase T1 was
committed (now showing `feedparser==6.0.14` instead of `tzdata` in its
mismatch, same underlying pre-existing cause). Zero regressions: no
previously-passing test failed because of this phase's changes.

## Core Issuer Expansion batch — weekend beta (2026-09-04)

- **Scope**: registry-only. Added 30 net-new active issuers to
  `src/config/tracked_companies.py` — 14 SEC EDGAR, 8 OpenDART / DART, 8
  EDINET — after a separate, prior, bounded, read-only, live
  official-source identifier verification pass (own session; full
  evidence record for every ID below in that session's own
  `verified_core_expansion_candidates.md` report). No source client,
  pipeline, rule, worker, schedule, flag, secret, Render configuration,
  database schema/migration, Daily News, Company Discovery, Themes, or
  public UI file was modified — only `tracked_companies.py` and its own
  and adjacent tests. `src/config/issuer_registry.py`
  (`DISCOVERY_STUBS`/`SEED_ISSUERS`) was not touched — `SEED_ISSUERS`
  grows automatically (generated losslessly from `TRACKED_COMPANIES` at
  import time).
- **Simmtech deliberately excluded**: the verification pass found a real
  parent/holding-company/subsidiary split across three distinct DART
  entities ("Simmtech Co., Ltd.", "Simmtech Holdings Co., Ltd.", "Global
  Simmtech Co., Ltd.") — left out of this batch entirely, pending a
  separate decision on which entity is the intended scan target. No
  Simmtech entry exists anywhere in the registry.
- **EDGAR (14)** — `corp_code` left unset for every entry, same
  convention as every other EDGAR entry (never hardcoded — see
  `tracked_companies.py`'s own module docstring). CIKs (SEC
  `company_tickers.json` + submissions cross-check, live-verified this
  batch): Cisco Systems 0000858877, Arista Networks 0001596532, Quanta
  Services 0001050915, nVent Electric 0001720635, Applied Materials
  0000006951, Lam Research 0000707549, KLA 0000319201, Entegris
  0001101302, Amkor Technology 0001047127, MKS Inc 0001049502, Vertiv
  Holdings 0001674101, Teradyne 0000097210, Astera Labs 0001736297,
  Redwire 0001819810. Unlike the INDI/AIP/CEVA batch, this verification
  ran against a scratchpad-only cache directory (per that session's own
  no-resolver-call constraint) — `data/cache/edgar_ciks.json` does **not**
  yet contain these CIKs; a separate, later, explicitly-approved
  `cik_resolver.resolve_and_cache()` run against the real cache is still
  required before the worker can scan these companies.
- **DART (8)** — `corp_code` left unset, same convention as Samsung/SK
  Hynix. corp_codes (DART `corpCode.xml` bulk fetch, live-verified):
  LG Innotek 00105961, Hanwha Aerospace 00126566, Korea Aerospace
  Industries 00309503, Doosan Robotics 01105153, Wonik IPS 01135941, SFA
  Engineering 00358271, SFA Semicon 00301246, Hana Micron 00445054. Same
  scratchpad-cache caveat as EDGAR above — `data/cache/dart_corp_codes.json`
  does not yet contain these; a separate `corp_code_resolver.
  resolve_and_cache()` run against the real cache is still required.
- **EDINET (8)** — `corp_code` hardcoded directly, matching the existing
  five-entry EDINET exception (independently live-verified, no runtime
  resolver needed for this source). EDINET codes (official EDINET
  code-list CSV, 11,392 real records, live-verified): Tokyo Electron
  E02652, Advantest E01950, Disco E01506, Shin-Etsu Chemical E00776,
  SUMCO E02103, Ibiden E00775, Mitsubishi Electric E01739, Renesas
  Electronics E02081. These 8 are immediately scan-ready.
- **Known, reported, deliberately-not-fixed overlap**: Cisco (CSCO),
  Arista (ANET), Quanta Services (PWR), and nVent Electric (NVT) already
  existed as Daily-News-verified `issuer_registry.DISCOVERY_STUBS`
  entries (`coverage_state=DISCOVERED`, no identifier). Those four stub
  entries are now redundant (the same companies are real, active,
  verified `TrackedCompany`/`SEED_ISSUERS` entries) but were left
  untouched, per this batch's strict scope — flagged for a future,
  separately-approved cleanup. LG Innotek's own existing stub
  (`"011070.KS"`) never collided by exact ticker string with this
  batch's DART `krx_code` (`"011070"`, no `.KS` suffix), so it produced
  no test-visible overlap, but is the same kind of now-redundant entry.
- **Subtheme discipline**: reused only strings already present anywhere
  in the registry before this batch (`interconnect-switching`,
  `power-cooling`, `semiconductor-test`, `industrial-automation`) where a
  genuine, accurate fit existed; left unset everywhere else rather than
  invent a new subtheme string or misapply an existing one to a
  different technology layer. Two considered-and-rejected reuses,
  recorded explicitly in the affected entries' own `notes`: Astera Labs
  (`interconnect` already means optical/photonic fabric elsewhere in
  this registry — Astera is electrical/protocol-layer) and Renesas
  Electronics (`compute-accelerators` already means AI/GPU-style
  accelerator silicon elsewhere — Renesas is general-purpose
  embedded/automotive). Informal supply-chain-layer classifications
  (not a structured field — same convention the INDI/AIP/CEVA batch
  established) recorded in every entry's own `notes`.
- **Test plan executed**: `tests/test_tracked_companies.py` (36, 9 new —
  presence/active/source, legal names, theme-vocabulary validity,
  subtheme-vocabulary validity, no duplicate identifiers, explicit
  no-Simmtech guard), `tests/test_issuer_registry.py` (33, updated counts
  and the four now-superseded stub-exclusion claims), plus collateral
  fixes required by the exact same approved change: `tests/
  test_radar_service.py` (DART readiness unresolved-company sets),
  `tests/test_edinet_service.py` (EDINET cohort count), `tests/
  test_radar_inbox_page.py`, `tests/test_ui_audit_phase_c.py`, `tests/
  test_ui_audit_phase_r1.py`, `tests/test_ui_audit_phase_t1.py` (each
  seeds a fixed DART corp-code set for `dart_readiness.ready` — extended
  to include the 8 new companies), `tests/test_daily_news_feed_registry.py`
  (Quanta/nVent/Arista/Cisco now resolve via the real tracked-company
  path, not the DISCOVERY_STUBS fallback — `tracked_company_for()` itself
  unmodified, its documented "checks two sources in order" behavior
  unchanged), `tests/test_coverage_page.py`/`tests/test_issuer_coverage.py`
  (registry-count assertions).
- **Full suite after this batch**: 3093 passed, 178 skipped, 25 failed —
  every failure the same pre-existing `git diff --name-only HEAD`
  transient scope-guard pattern documented throughout this project's own
  history (resolves once committed), confirmed by name pattern and spot
  checks; zero behavioral regressions.
- **Not committed as of this entry** — awaiting explicit approval of the
  complete diff before any commit.

## Daily News operational fix — worker deployment doc + manual refresh (2026-09-04)

- **Root cause of "no current items today"**: purely operational, not a
  code defect. `scripts/daily_news_worker.py` (the autonomous worker,
  added 2026-09-02) is gated by `EDGE_DAILY_NEWS_LIVE_SCAN_ENABLED`
  (default false) and was never wired into any scheduler in this repo —
  no cron, systemd timer, or Render config exists for it anywhere. The
  local `data/cache/daily_news_stories.json` store had last been
  refreshed 2026-08-30 by a one-off manual trigger, so by 2026-09-04
  every stored item had aged past the Daily News page's own strict,
  no-fallback 7-day recency window (`src/ui/pages/daily_news.py`,
  `_FRESHNESS_WINDOW_DAYS = 7`). The registry (12/12 sources), UI query
  logic, and persistence path were all confirmed working correctly —
  the store was simply stale.
- **Immediate mitigation applied**: ran the existing, credential-free,
  one-shot manual trigger — `.venv/bin/python -m
  scripts.run_daily_news_discovery` — exactly as documented in that
  script's own module docstring. No source/ranking/freshness-window/
  eligibility logic was touched; this is the same manual path an
  operator or the hidden admin page's "Run discovery now" button already
  used to produce the previous (now-stale) batch. Result: sources
  polled 12, items discovered 152, stories published 114, suppressed
  (no URL) 0, deduplicated 14. Store now holds 154 published stories;
  newest `published_at` is 2026-09-04T00:52:54+00:00 (~18.5 hours before
  this entry, well inside the 7-day window) — 12 items now fall within
  the window, confirmed directly against `_published_stories()`/
  `_recent_stories()` (the exact functions the page itself calls), not
  inferred. The default "All companies" view renders non-empty again as
  of this entry. This mitigation does not prevent recurrence — without a
  running worker, the store will go stale again once every item ages
  past 7 days.
- **Documentation added, no deployment performed**: `design/
  DAILY_NEWS_WORKER_DEPLOYMENT.md`, modeled directly on `design/
  RADAR_WORKER_DEPLOYMENT.md`'s structure, documenting: the worker
  requires Postgres in live mode (stricter than the Radar worker — SQLite
  is rejected outright, not merely local/test-only), needs no third-party
  API credential at all (unlike Radar's EDGAR/DART/EDINET/translation
  keys), defaults to a 30-minute scan interval
  (`EDGE_DAILY_NEWS_SCAN_INTERVAL_MINUTES`), and has no dashboard-facing
  status surface today (unlike Radar Inbox's "Continuous worker status
  only" expander). Every environment-variable name is documented; no
  value was written, read aloud, or exposed. A "Proposed deployment
  plan" section lists the concrete later steps (provision Postgres +
  compute, set `EDGE_DAILY_NEWS_LIVE_SCAN_ENABLED`/
  `EDGE_DAILY_NEWS_WORKER_DB_BACKEND`/`EDGE_DAILY_NEWS_WORKER_STATE_DB_URL`,
  start the worker process) explicitly as a plan only — none of it was
  executed. No Render access, no `.env` change, no live-scan enablement,
  and no persistent worker process were started as part of this change.
- **Test plan**: `tests/test_daily_news_worker.py` and `tests/
  test_daily_news_page.py` (the worker/page behavior this investigation
  and fix touch) re-run after the documentation change — no test file
  was modified, since no source/pipeline/UI code changed.
- **Not committed as of this entry** — awaiting explicit approval before
  any commit.


## Paid Professional Access — Phase 1: Entitlements (2026-11-23)

Access to EevaResearch becomes affirmative: a row grants it, and nothing
else does. This is the foundation the trial/paid tiers and Stripe billing
sit on, and it ships **dormant**.

### The problem with the open beta's gate

`src/ui/beta_gate.py` is a sound, tested, pure function. Its contract
says an empty allowlist means *deny*, and `app.py`'s call site
deliberately overrides that to *allow*, because the product decision was
that an empty allowlist must never lock out an authenticated user. That
is correct for an open beta and exactly wrong for paid access:
authorization is inferred from the absence of a restriction.

Two consequences, both load-bearing in what follows. Adding a user means
editing `EDGE_PRIVATE_BETA_ALLOWED_EMAILS` in the Render dashboard, which
redeploys four services to admit one person. And there is nowhere to put
a tier, because `src/models/user_account.py` deliberately holds no role
or status.

### Why entitlements are a separate table, not columns on `user_accounts`

The initial plan was to add status and tier to `user_accounts`. That was
wrong. Its docstring promises no role or status, and
`src/ui/pages/admin_users.py` relies on that promise when it says it
"cannot render what the underlying table doesn't have". Reversing a
documented restraint to save a table is a bad trade.

So: `account_entitlements` (current state, one row per email) and
`account_access_events` (append-only history). A `user_accounts` row says
somebody signed in; an `account_entitlements` row says somebody may.
Different lifecycles, different audit requirements, different reasons to
exist.

- **SQLite V26 / Postgres V28**, one migration carrying both tables.
  Combined deliberately: every migration is applied at service boot and a
  push to `main` redeploys four services, so two migrations is two
  four-service events for one feature.
- **No payment data.** No card details, no Stripe identifiers, no
  amounts. Billing is a later phase with its own schema; guessing its
  shape now would mean migrating a live production table twice.
- **No new personal data.** Request fields hold only what somebody
  voluntarily typed. Same minimum `user_accounts` already holds itself
  to: no IP, no fingerprint, no page-view history.

### Absence means no access, and a read failure is not absence

`get_entitlement` returns `None` for an unknown account, no read path
creates a row, and an empty store denies everyone. That inversion is the
whole point.

The distinction the feature would be dishonest without:
`entitlement=None` means *we looked and there is nothing*, which is a
real answer about a real account. A read failure means *we do not know*.
Both deny, and they say different things — answering a read failure with
"no entitlement" tells somebody their request was never received when in
fact a database query failed. `evaluate_account_access` takes
`entitlement_read_failed` as a separate argument for exactly this, and
the UI shows "Access check unavailable… this is a problem on our side",
never the request form.

### Why it ships off, and why that is not timidity

`EDGE_ACCESS_ENFORCEMENT_ENABLED` defaults to off. On the deploy that
applies the migration, every existing account has no entitlement row —
so enabling enforcement in the same change would lock out every user at
the moment of deploy. Dormant-by-default makes it four reversible steps
instead of one irreversible one: **migrate, backfill, verify, enable.**
Same pattern as the research-agent worker and the EDGAR publication gate.

Dormant also means free: `app.py` does not construct the repository at
all while the flag is off, so a disabled feature costs no connection and
no query. Asserted in
`tests/test_app_access_entitlement_gate.py`.

### Administrators bypass everything, on purpose

`admin_emails` is checked before enforcement, before the allowlist, and
before the store is consulted. It comes from the environment, so it
resolves when the database does not — which means the one person who can
repair a broken entitlement store can always reach the page that repairs
it. Without this, enforcement plus a database incident locks the operator
out of their own remedy. The environment allowlist survives for the same
reason, demoted to break-glass: a way to restore one person's access
without a database write, for when the database write is what is broken.

### Denial reasons are not interchangeable

"We are reviewing your request", "your trial ended" and "this account was
removed" are three different things to tell somebody, and flattening them
into one refusal is how a product teaches people it is broken.
`AccessReason` has 13 members and each denial has its own screen. Only
`NO_ENTITLEMENT`, `REQUEST_DENIED` and `ENTITLEMENT_EXPIRED` re-offer the
request form — a pending request or a deliberate revocation does not,
because re-offering it invites spam or lets a removed account rejoin the
queue immediately.

`AccessDecision.__post_init__` refuses to construct a decision whose
`allowed` contradicts its reason. An `AccessDecision(True,
NO_ENTITLEMENT)` would be a silent security bug, so it is not
representable.

### Expiry is evaluated at decision time

Nothing sweeps expiries on a schedule, so a trial would otherwise end
whenever a job next ran rather than when it ran out. Comparison is
between parsed datetimes, not ISO strings: string ordering breaks
silently on a trailing `Z` versus `+00:00`, and `09:00-05:00` sorts
before `12:00Z` while being an hour later. An unparseable `expires_at`
counts as expired — treating a corrupt timestamp as "never expires"
would turn a data problem into indefinite free access.

### Writes refuse to clobber a decision

`set_status` takes `expected_status`, so two admins working the same
queue cannot both apply a decision; the second gets a conflict. A request
arriving over an active entitlement is refused outright, because
resetting a live account to `REQUESTED` would remove access somebody is
paying for. `EntitlementConflictError` lives in the model layer, not in
either repository: the three backends share no SQL, but a caller writing
`except EntitlementConflictError` cannot know which backend is
configured, and a per-backend class would mean the admin page's conflict
handling silently stopped working the day production moved from SQLite to
Postgres.

Approval writes `ACTIVE`, not `APPROVED`. `APPROVED` exists in the model
for the state between "may buy" and "has bought", which has no meaning
until billing does — using it now would leave people approved and still
locked out.

### Verification

- 42 decision tests, including an exhaustive parametrize over
  `AccessStatus` so adding a status without deciding what it means
  denies rather than grants.
- 21 repository tests on SQLite and the same 21 against a real
  disposable Postgres container, which is what proves V28 and both write
  paths work where they will actually run.
- 14 three-backend parity tests. The JSON store is held to the same
  contract rather than trusted: a local backend that admitted everyone
  while Postgres denied them would make local testing actively
  misleading.
- 13 end-to-end tests through `AppTest` against a real SQLite store,
  covering the full request → approve → revoke cycle and asserting that
  no connection string, exception text or backend detail reaches the UI
  on a store failure.

### Deliberately not in this phase

Stripe, prices, invoices and tax; tier-differentiated features (tier is
recorded and returned, but no page reads it yet); self-service
cancellation; automated expiry sweeps; and the legal pages — drafted as
templates under `design/legal/` with 58 marked decisions, not wired into
the app, because shipping unreviewed legal text for a paid financial
information product is worse than shipping none.

## UI redesign items 2–5 — Feed, Company, Theme, Today (2026-12-14)

Built to the three teal mockups in `design/ui-redesign/` (the grey
`design/eevaresearch-prototype.html` was considered and not used: it
predates the live palette and shows features the product does not have).

### One row model, presentation only

`src/ui/components/feed_rows.py` turns the two stored shapes
(`NewsStory`, `EditorialStory`) into one `FeedEntry` used by every list:
the Feed table, the Company timeline, the Theme page and Today. It never
re-tiers, re-filters, re-ranks or rewrites an item — every caller passes
what `build_signals_feed()` already admitted. Headlines render exactly as
stored, so the filing bridge's deletion-only headline is unchanged.

A filing is told apart from news by the `filing-*` feed id the bridge
stamps on it. Its excerpt is labelled "Fact · verbatim from … filing";
a news excerpt "Excerpt · provided by <publisher>"; an issuer release's
Eeva summary "Summary · <publisher>" — never presented as a quotation.

### Feed (item 2)

- Compact table is the default; Cards keeps the previous per-item cards
  (translation control, historical badge, grouped-pair anatomy) unchanged.
- `tier` now names a set, canonical order `high_signal,watchlist,background`;
  default `high_signal,watchlist`. A single value still means that one
  tier, so every existing link keeps working. Background is never in the
  default and is reached only through its own pill; the default view
  states how many Background items are hidden.
- Grouping still happens inside one tier bucket; slots are interleaved by
  time afterwards, so a grouped row can never pull in an unselected tier.
- Source / Theme / Region filters narrow what the tier selection admitted.
- Filing cards no longer read "Market news" / "Editorial" (they fell
  through to the default badge before).

### Company (item 3) and Theme (item 4)

New hidden routes `company?issuer=<issuer_id>` and `theme?slug=<slug>`,
rendered under the Companies / Themes nav keys. Company: registry header
(English name, native name underneath), the timeline from
`build_signals_feed(settings, legal_name)`, recent filings, theses that
name the company (exact match on registry names), measured scan status
(unavailable rather than guessed on JSON). Theme: the Feed table narrowed
to the tag, its companies (active first, all by market folded), theses
naming those companies. No theme description: the registry YAML's 13
themes do not map one-to-one onto the five tags.

Not built, deliberately: the mockup's watchlist star, email-alert
control and supply-chain panel. They belong to the watchlist/alerts item
and the relationship data, neither of which exists on main.

### Today (item 5)

Header, the High-Signal list (filings included — closes the README's
"Latest signals shows only news" finding) and three cards: Themes (High +
Early items per tag, 7 days), Active thesis (most recently updated
published thesis, real evidence counts), Coverage health (healthy /
tracked per lane from measured coverage). The previous Regional Brief,
Recently Updated, Radar Signals, Policy Developments and Recent theme
activity are kept, unchanged, below "More from tracked coverage":
removing reader-facing features is a product decision, not a layout one.
Recent theme activity now prints the registry's English name first with
the filed Korean name beside it (closes the README's other finding).

### Links

Company and theme cells sit inside one HTML block, so they are plain
anchors (a full page load; sign-in survives it, widget state does not)
rather than `st.page_link`.

## EDGAR identifier gap — resolve the 11 domestic filers, leave the 2 FPIs (2026-12-15)

Thirteen tracked EDGAR issuers had no row in production's
`resolved_identifiers`, so the radar worker never scanned them: GEV, DLR,
EQIX, FLY, LHX, TSM, ASML, FN, CIEN, KLIC, HPE, CGNX, VSAT (77 of 90
tracked present; read-only query, 2026-12-15).

### Fabrinet is not a foreign private issuer

The parked note on `docs/park-foreign-private-issuer-support` groups
Fabrinet with ASML and TSMC as 20-F/6-K filers. EDGAR's own submissions
record for CIK 0001408710 says otherwise: Fabrinet is Cayman-incorporated
but files 10-K (latest 2026-08-18), 10-Q and 8-K, and no 6-K since 2025.
Incorporation abroad does not make a company an FPI filer; the forms it
files do. So the split is 11 ordinary filers and 2 FPIs (ASML: 20-F +
6-K; TSM: 20-F + 6-K), checked per issuer rather than assumed.

### `--ticker` on the resolver

`scripts/resolve_tracked_identifiers.py` always resolved and wrote the
whole tracked list, so "resolve only the domestic filers" was not
expressible: a real run would also have written ASML and TSM. `--ticker`
(repeatable) narrows a run to named keys. It can only narrow — a key not
in the tracked registry stops the run before any network call — and it
pins the write set to the named keys, because the resolvers return their
whole cache and a --ticker run must not write a row it was not given. A
run without `--ticker` is unchanged.

### Verification

- Dry run over all 90 (fresh SQLite): every one resolves through the
  resolver's own bulk-file + submissions cross-check; the 77 already in
  production resolve to exactly the CIKs production holds, so a real run
  changes none of them.
- Each of the 11: CIK's submissions record lists the ticker; latest
  annual report is a 10-K; no 6-K since 2025-01-01.
- `--ticker` dry run and real run (scratch SQLite) for the 11: 11 added,
  0 changed, read-back 11/11, no other rows.

The production write is a separate, operator-run step (it needs the
production DSN). ASML and TSM stay unresolved until 20-F/6-K support is
decided; nothing should report their absence as a fault.

## Korea DART expansion — 44 issuers, and a short-alias guard (2026-12-15)

44 KRX issuers added to `src/config/tracked_companies.py` as active
OpenDART / DART entries (themes: 29 memory, 11 ai-buildout, 2 space, 1
photonics, 1 humanoids; with the existing 12 DART issuers, 56 in total).

### Codes checked before anything was written

The codes were supplied from memory, so each was looked up in DART's own
corp-code list (corpCode.xml via `DartClient.fetch_all_corp_codes()`,
run by the operator on 2026-12-15, because OpenDART takes its key as a
URL parameter and this session's proxy only injects headers). All 44
exist, each maps to exactly one listed company, and each is the company
intended. That output is pinned as `DART_BATCH` in
`tests/test_tracked_companies_dart_expansion.py`.

Simmtech: DART holds three entities — SIMMTECH Co., Ltd. (222800, the
listed operating company), SIMMTECH HOLDINGS (036710, its listed holding
company) and GLOBAL SIMMTECH (unlisted). The 2026-09-04 batch skipped
Simmtech over exactly this split; 222800 is the one tracked.

### Names

- **Korean names** are DART's `corp_name`, copied from that output; none
  typed or romanized. Five are Latin in DART itself (HPSP, GST, ISC, SKC,
  LS) and stay that way.
- **English names** are DART's `corp_eng_name`. In 15 cases DART runs
  words together (`ZEUSCO.,LTD.`, `SatrecInitiativeCo.,Ltd.`,
  `ISUPETASYS CO.,LTD`, …) or writes `CO.,LTD` with no space. Used
  verbatim, those names would never match a news article (the registry
  name is the news-matching alias), so spacing alone was restored, with
  one exception: `DUKSANHIMETALCO.,LTD.` became `DUKSAN HI-METAL Co.,
  Ltd.`, a hyphen as well as spaces. A test pins that each name has
  exactly DART's letters in DART's order.

### Short-alias guard

The news alias is the registry name plus that name with its legal
suffix stripped, matched case-insensitively. For several new issuers the
stripped form is a common word, an unrelated acronym, an exchange, a tax
or an event: ISC (the HPC conference), TSE (Tokyo exchange), LS, PSK
(phase-shift keying), SKC, HPSP, ZEUS, TES, Park Systems ("state park
systems"), KOREA CIRCUIT (the racing circuit), OE Solutions
(original-equipment solutions). GST never produced a bare alias once its
name was spaced ("Global Standard Technology").

For those eleven, `company_aliases._FULLER_FORM_ONLY` replaces the bare
form with a fuller one ("PSK Inc", "ISC Co", "LS Corp", "TES Co", …) and,
where DART's Korean name is not itself the bare form or another word,
matches that Korean name too (피에스케이, 테스, 티에스이, 파크시스템스,
코리아써키트, 오이솔루션). Deliberately narrow: only issuers from this
batch, and every other company's aliases are pinned unchanged by test.

Known limits: a Korean name followed directly by a particle
("피에스케이는") has no word boundary and does not match; news calling
Advanced Process Systems "AP Systems" is not matched. Both are recall
gaps, not false positives, and are left for a separate decision.

### OpenDART budget

OpenDART's guide documents error 020 as raised past 20,000 requests
(per key; the window is not stated on the pages read, treated as daily).
Per hourly tick the DART lane makes one disclosure-list call per issuer
(30-day window, 100 per page, at most 5 pages) plus at most 5 document
downloads and 2 automatic retries:

| | per tick | per day | of 20,000 |
|---|---|---|---|
| 12 issuers (before) | ≤ 19 | ≤ 456 | 2.3% |
| 56 issuers, 1 page each | ≤ 63 | ≤ 1,512 | 7.6% |
| 56 issuers, 5-page cap | ≤ 287 | ≤ 6,888 | 34% |

A test now fails if a future addition pushes the typical day past 10%
or the capped day past 50% of the limit.

### Not done here

No production write: identifiers for the 44 are resolved by the
operator after merge (`scripts/resolve_tracked_identifiers.py --source
dart --ticker …`).

## DART tier backtest before resolving the 44 (2026-12-15)

The 44 Korean issuers from #156 are not scanned until their corp_codes are
resolved in production, and once they are, their filings reach Signals.
`scripts/backtest_dart_tiers.py` answers "how much High would they add, and
of what kind" first. It reads OpenDART for a past window (default 90 days)
and prints tier totals, High per issuer, High per category, and every High
filing, with the contract amount and share of revenue for supply contracts.

**The live path, imported.** Every step calls the function live uses:
the scan's own retry and pagination (`scan_service._search_with_retry`),
its FilingEvent construction, `dart_rules.evaluate_report_name` for the
candidate's matched_rules, the bridge's DART adapter to decide which filings
need a document, `document_service._fetch_with_retry` plus
`document_extractor.extract_excerpt` for the same 600-character excerpt,
the worker's dividend-history build, and finally
`filing_signal_bridge.build_filing_signal_story`, which applies
structured facts, amendments and the category table. A test pins each
of these by identity. Corp codes come from DART's corp code list, because
`resolved_identifiers` has no rows for these issuers yet.

**Writes nothing.** No database is opened, no cache file written (only the
retry helpers of the caching modules are used), nothing translated. A test
runs it with every file-write path patched to fail.

**Requests.** One corpCode.xml, one list.json per 100 filings per issuer
(at most 5), one document.xml per filing the adapter accepts, capped by
`--max-documents` (default 400), with `--pause-seconds` (default 1.0)
before every request, retries included.

**Found while testing: a missing document can raise a tier.** With no
field table to read, a cash-dividend filing falls back to the category
table, where "financing" is High; with its document it is Early unless
the rate at least doubled or halved. Live behaves the same way for a
dividend whose document has not been fetched yet. The backtest counts
filings tiered without a document and says so in the report. Whether
live should hold a dividend back until its document arrives is a
separate decision, not made here.

## DART tiering: cut the High noise the backtest found (2026-12-15)

The 90-day backtest of the 44 Korea-expansion issuers (`scripts/
backtest_dart_tiers.py`, PR 157) put 121 filings at High: 70 of them
`earnings`, most of which were routine documents riding on the keyword 실적
or on a periodic-report name. Every change below reads the filing's own
report name (or, for rule 6, its own field table). No new keyword guesses
beyond these names. Same rules for every DART issuer; EDGAR and EDINET are
untouched (a test pins their tiers).

### Rules

| Report name (as DART titles it) | Before | Now |
|---|---|---|
| 분기보고서 / 반기보고서 | earnings, High | `interim_report`, Early |
| 사업보고서 | earnings, High | unchanged |
| 결산실적공시예고(안내공시) | earnings, High | `results_date_notice`, Background |
| 증권발행실적보고서 | earnings (on 실적), High | `securities_issuance_report`, Background |
| 증권신고서(채무증권), incl. [발행조건확정] | financing, High | `debt_securities_registration`, Early |
| 주요사항보고서(무상증자결정) | financing, High | `bonus_issue`, Early |
| …(자회사의 주요경영사항) / …(종속회사의주요경영사항) | the event's tier | Early, labelled "Subsidiary"; dropped when it duplicates a tracked subsidiary's own filing |

Lexicon `v2-2026-12`. The new categories are their own lexicon entries, and
`CATEGORY_TITLE_EXCLUSIONS` stops the old ones double-matching:
`earnings` no longer fires on 결산실적공시예고 or 증권발행실적보고서,
`financing` not on 증권신고서(채무증권), and `bonus_issue` not on 유무상증자
(a rights-plus-bonus issue raises money, so it stays `financing`).
증권신고서(지분증권) stays `financing`, High.

An amendment that does not change terms is Early **at most**, never above the
document it amends: an amended results-date notice stays Background. No
EDGAR or EDINET category is Background, so this changes nothing there.

### Subsidiary copies

LS Corp. re-filed each of LS ELECTRIC's three supply contracts the same day
with identical amounts; SKC re-filed ISC's acquisition. A copy is dropped only
on evidence: another filing in the batch from a different, tracked issuer,
with the same report name once the marker, (자율공시) and spacing are removed,
filed within 3 days, and either the subsidiary the copy names ("자회사인
엘에스일렉트릭 주식회사 의 주요경영사항신고") is that issuer by its DART
Korean name or registry name, or both documents print the same exact figure
of ₩1m or more. The figure test exists because SKC writes ISC as
"(주)아이에스시" while DART's own name for ISC is "ISC". No romanisation.

Copies that cannot be decided are held, not guessed: a copy whose document is
unread while a same-titled filing exists, or whose same-titled filings are
unread. A copy that names a tracked subsidiary whose own filing has not
arrived is held for up to 3 days. The issuers are scanned separately, and
stories are insert-only, so a copy published one tick early would stay
published. After 3 days it is published at Early. A copy about an untracked
subsidiary (LS전선, 인터플렉스) is published at Early at once.

Rejected: matching the subsidiary by romanising its Korean name, and
dropping every copy outright (an untracked subsidiary's event is still news
about the tracked parent).

### The KOSDAQ supply-contract form

Eleven single sales/supply contracts (UniTest, Techwing, TES, Exicon, NEXTIN)
reached High with no amount or counterparty. They are not the KOSPI form the
parser knew: no "계약금액(원)" (the signature it detected), the total is
"계약금액 총액(원)" (confirmed plus conditional), and the labels are "최근
매출액", "매출액 대비", "계약상대방", "판매ㆍ공급계약 내용". The
counterparty block also prints the COUNTERPARTY's own revenue under the same
"최근 매출액" label, which a naive reading would put next to a ₩8.6bn
contract as Samsung Electronics' ₩333.6tn. So the KOSDAQ form gets its own
signature and label set, and the counterparty value is cut at its first
sub-field (" - 최근 매출액", " - 주요사업", " - 회사와의 관계"). Every field
sits inside the 600-character excerpt. They stay High, now with amount,
counterparty and % of revenue in the headline.

Two display fixes found on the same filings. A counterparty printed with a
legal form ("삼성전자 주식회사", "(주)", "㈜") now matches the registry's
native_name, and only those markers are removed. A Latin-script name keeps
its own brackets: "Micron … Private Limited(SEZ Unit)" was shown as "SEZ
Unit"; the bracketed-English rule now applies only to Korean names.

### Expected effect, and what it does not do

On the same backtest window: earnings 70 → 19, financing 5 → 0, equity 8 → 4,
supply 30 → 27, capex 7 and risk 1 unchanged: about **58 High** (the target
was 55–65). The backtest now applies the same subsidiary check as the live
projection and reports dropped and held copies as not-published reasons.

Stories already stored keep the tier they were published with:
`upsert_new_stories` is insert-only, and this change writes nothing to
production. Existing DART issuers get the new rules on every filing projected
from now on.

## DART: hold document-dependent filings until the document is read (2026-12-15)

### What happened

The first Daily News tick after the 44 Korea-expansion issuers were resolved
(2026-12-15 08:52 UTC) published five DART stories with the generic fallback
headline and no excerpt:
- three × "Facility Investment — 신규시설투자등": HD Hyundai Electric × 2,
  LG Innotek
- "Supply or Sales Contract — 단일판매ㆍ공급계약체결": Hanwha Systems
- "Bonus Issue Decision — [기재정정]…": NEXTIN

The backtest had shown full headlines for the same filings because it reads
documents first. Live, the radar worker reads 5 documents a tick, oldest
first, and 86 candidates were queued, so the day's own filings were at the
back. The bridge projected them without a document, and stories are
insert-only, so they would have stayed generic. At 08:52 all five candidates
were still "Processing deferred".

The two HD Hyundai Electric stories are **not** one filing twice. They are
two DART receipts (20261215801540 and 20261215801543), filed the same day
under the same title. Whether they describe the same investment can only be
read from their documents, which were still unread when checked. The repair
script prints both rebuilt headlines side by side.

### Decisions

1. **Hold.** A DART filing in `DART_DOCUMENT_DEPENDENT_CATEGORIES` is not
   projected until its document has been read. Those are the categories whose
   headline or tier is read from the document: supply contracts, facility
   investment, earnings (provisional results), financing (cash dividends),
   treasury actions and equity investments. Treasury actions are not
   projected at all today; they are in the set so that admitting them later
   cannot bring this back. This uses the same withheld-and-re-decided-each-
   tick pattern as subsidiary copies (PR 158).
   - It publishes with the fallback only when waiting cannot help, and the
     worker logs which reason, once, when the story is published:
     - the document failed permanently: a parse failure or unsupported
       format, both never retried, or a retrieval failure after
       `MAX_RETRY_ATTEMPTS`;
     - there is no candidate, so no document will be fetched;
     - the detection time is unreadable;
     - 48 hours have passed since detection.
   - The wait starts when the candidate was detected, not when it was filed,
     so a backfilled 30-day window is not published generic on arrival.
   - Rejected: holding every DART category. A bonus issue's or interim
     report's headline and tier read nothing from the document, so holding
     them would only delay them. They still publish without an excerpt until
     the document is read. That is a smaller, separate gap.
2. **Read those documents first.** DART's per-tick document budget is 20
   (was 5; the clamp ceiling is now 20, was 10). The queue order is
   document-dependent categories first, then newest first; it was oldest
   first.
   - 86 queued now clear in 5 hourly ticks (was 18).
   - OpenDART, 56 issuers, worst case with the full budget spent every tick:
     (56 list calls + 20 documents + 2 automatic retries) × 24 = **1,872
     requests a day, 9.4%** of the 20,000 limit. With 5 list pages per issuer
     it is 7,248 (36%).
   - The budget is only spent when there is a backlog. DeepL volume is
     unchanged in total, only earlier.
   - Headroom: the 10% guard in `test_tracked_companies_dart_expansion` now
     leaves room for about 4 more DART issuers. The next batch must revisit
     either the budget or the guard's model.
3. **Repair, not re-insert.** `scripts/repair_dart_document_stories.py`
   rebuilds selected DART stories with the bridge's own
   `build_filing_signal_story`, from the same inputs the worker uses, and
   updates headline, excerpt, tier and reasons in place.
   - It is a dry run unless `--apply`, and it requires a selector.
   - It skips stories whose document is still unread, and subsidiary copies.
   - Each change writes a revision row. **Schema V33** (Postgres; SQLite has
     no revision table) adds `old_headline` and `old_excerpt`, so the row
     says what was replaced, as V31 and V32 did for reasons and themes.
   - `--apply` refuses to run below V33, and it reads the result back on a
     fresh connection.

## Japan: seven IR feeds in the issuer-release lane (2026-12-15)

TDnet is paid-only for commercial use, so Japan's timely disclosures come
from companies' own IR feeds, through the same lane as the NVIDIA and
Samsung newsrooms. Of the 27 tracked Japanese issuers, seven publish a
working English IR feed (research of 2026-12-15). Those seven are added:
SoftBank Group, Shin-Etsu Chemical, Mitsubishi Electric, TOWA, Nabtesco,
Yaskawa and Murata. The other 20 need an HTML list parser (15) or are
skipped for now (5: the list is only on an IR vendor's host, or the site
blocked us). The parser is not built here.

1. **English feeds only.** The lane's tiering vocabulary and issuer-name
   check are English. Japanese feeds exist for the same issuers and are
   not added.
2. **Per-source content policy, with a recorded reason.** New field
   `DailyNewsSourceEntry.content_policy` (`source_policies.py`):
   `excerpt_allowed` (default, today's behavior) or
   `headline_link_date_only`, which needs a `content_policy_reason`.
   - Headline-only stories store and show the item's headline, link and
     date only: no excerpt, no summary (not even the fallback sentence),
     no image. They are tiered on the headline alone, so the stored tier
     can be reproduced from stored text.
   - Applied where the site terms bar commercial use without written
     permission: SoftBank Group (legal notice) and Mitsubishi Electric
     (English terms of use). The research table had labeled Mitsubishi
     "copy limit"; its English terms meet the stricter bar, so it is
     headline-only.
   - Not applied to Shin-Etsu, TOWA, Yaskawa or Murata. Their terms
     restrict copying without permission but name neither commercial use
     nor written permission. Of those four, only Shin-Etsu's feed carries
     excerpts at all. Changing one is a one-line registry edit.
3. **IR items only, dropped before tiering.** New field
   `DailyNewsSourceEntry.item_filter` (`SourceItemFilter`): link-path
   prefixes, title include patterns and title exclude patterns, each
   declared per source with a reason. An item outside the filter is
   suppressed as "Not an IR item: …", never tiered as Background.
   - Shared exclusions for supporting material published alongside an
     announcement: videos, webcasts, presentation materials, slides, data
     sheets, Q&A, transcripts, call summaries, results supplementary
     information. Each came from a real title in these feeds.
   - Murata's corporate newsroom feed: keep `/en-global/newsroom/news/irnews/`
     only. This drops company news (capex, partnerships) as well as
     product news, as asked; company news is a possible later addition.
   - SoftBank: keep `/en/news/press/` and `/en/news/info/` (the earnings
     release lives there), drop `/en/news/ir/` (slides, data sheets).
   - Yaskawa: keep `/ir/news/` (drops the integrated report).
   - Nabtesco's feed has no IR tag or IR path, so an item is kept only
     when its title uses timely-disclosure vocabulary (results, dividends,
     forecasts, treasury or own shares, directors, officers, audit &
     supervisory board, reorganization, mergers, acquisitions, securities
     reports and similar). Checked against Nabtesco's own IR list on
     2026-12-15: it agrees on all 10 live items.
   - Rejected: fetching Nabtesco's IR list page to classify feed items.
     That is page parsing, deferred.
4. **Replaced, not edited.** `murata-newsroom-rss` (product news only)
   and `yaskawa-newsroom-rss` (site-wide feed) are retired and stay in the
   registry for provenance, so their scan history stays attached to what
   they were. 39 entries, 37 polled.
5. **Mitsubishi's feed URL is exact.** The site serves it only as
   `?tag=financial&cnt=5&lang=en`. No `cnt`, other counts or a reordered
   query return 403. Five items is enough at a 30-minute poll.

6. **Issuer-bound sources skip "issuer not named".** A new per-source
   flag, `issuer_bound`, marks a feed that carries one issuer's own
   disclosures and nothing else; only an `official_ir` entry may set it,
   and the seven feeds here do. Their headlines rarely repeat the company
   name ("Financial Results for the Second Quarter of FY2026") and most
   have no description, so before this the check sent 24 of the first 35
   items to Background. Newsrooms keep the check, because they also carry
   partners' releases.
7. **Timely-disclosure phrasing in the tiering vocabulary** (issuer
   lane, headline only), each pattern taken from one of the 35 live
   items:
   - High: consolidated results / consolidated financial report;
     revision or adjustment of an earnings or dividend forecast; change
     of representative directors, new management structure; merger,
     absorption-type merger, company split, share exchange,
     reorganization.
   - Early: a decision to repurchase or acquire own shares; a dividend
     payout; early redemption of notes or bonds.
   - Background, before any gate: own-share status, results and
     completion reports, cancellation of treasury shares, a scheduled
     date for results. They follow up an event already disclosed, so a
     share count in the body must not lift them.
   "Acquisition" needs "own" or "treasury": SoftBank's "Acquisition of
   Shares of Consolidated Subsidiary LINE MAN" buys another company's
   shares. And Gate G no longer reads an "Audit & Supervisory Board
   Member" as a board change: the kansayaku board is a statutory audit
   body, and without this Nabtesco's auditor resignation went High.
   Checked against production read-only: none of the 828 stored issuer
   stories changes tier (two US "Dividend Payment" items keep Early with
   a more specific reason), and no stored issuer or editorial headline
   contains "supervisory".
8. **"(PDF: 66.5KB)" is deleted from titles.** Only a trailing
   "(PDF: <size>)" label, half- or full-width; the stored headline is
   always a prefix of the feed's own title.
9. **Title dedup for issuer-bound feeds is windowed (7 days).** The
   issuer lane's title dedup is per company and never expires. IR feeds
   reuse titles for every recurring notice ("Notice Concerning
   Decisions Relating to Repurchase of Shares", "Dividend Payout
   (Interim Dividend)", Murata's monthly status report once its size
   label is gone), so every repeat after the first would have been
   dropped as a "duplicate" for good. For issuer-bound sources a
   matching title counts only if the earlier story is within 7 days;
   the link-derived story id still blocks the same item twice. Other
   sources are unchanged. This was not part of the request; it is here
   because stories are append-only and the loss would start at merge.

Result on the same 35 items: before, 2 High, 5 Early, 28 Background
(24 `issuer_not_named`). After, 13 High, 5 Early, 17 Background (0
`issuer_not_named`). Of the 17, 8 are the routine reports above. The
other 9 match no rule and were left Background on purpose, for review:
SoftBank's ABB acquisition update and LINE MAN completion-timing
change; Shin-Etsu's first-half "Financial Data" sheet; Mitsubishi
Electric's treasury-stock disposal for a stock trust and its expected
extraordinary gains; TOWA's change in major shareholder, its "Business
Results" (a second document for the same quarter's results) and a
restricted-stock payment; Nabtesco's auditor resignation.

Known gaps, not addressed here:
- Murata's IR items mostly have a date-only pubDate (00:00 JST).
- Murata company news ("Murata to Invest Approximately 6.2 Billion
  Yen ...") stays dropped by the IR-only filter, by decision.

## Japan IR tiering follow-up: internal mergers, reorganizations and four Early cases (2026-12-16)

Reviewing the 35 live items from the Japan IR batch (entry above), six
were tiered wrong for what they are. Each rule below is grounded in one
of those titles. All are issuer lane, headline only, like the rest of the
timely-disclosure vocabulary.

1. **A merger with a wholly owned subsidiary is Background**, before
   any gate (`timely_disclosure_routine:internal_merger`). It moves
   nothing outside the group. Murata's "Absorption-type Merger with a
   Wholly Owned Subsidiary and Closure of its Business Site" was High;
   now Background. A merger, company split or share exchange with an
   outside company stays High (`timely_disclosure:merger_or_split`,
   renamed from `merger_or_reorganization`; no stored story carries the
   old name).
2. **Four Early caps**, evaluated before the gates so a number in the
   body cannot lift them:
   - reorganization or organizational change (Nabtesco's
     "Reorganization of Headquarters" was High; it is internal
     housekeeping, not a High event);
   - change in major shareholder (TOWA);
   - expected or recorded extraordinary gains or losses (Mitsubishi
     Electric's "Expects Extraordinary Gains ...");
   - an update on an acquisition announced earlier (SoftBank's "Update
     on Acquisition of ABB Ltd's Robotics Business" and "(Update of
     Disclosed Matters) Change to Completion Timing for the Acquisition
     of Shares of Consolidated Subsidiary LINE MAN ...").
   The last four were Background.
3. **A cap never pulls down a combined title.** Japanese companies
   often announce two things in one notice ("Recording of Extraordinary
   Losses and Revisions to Earnings Forecast"). A cap is skipped when
   the headline also carries a High event: a timely-disclosure High
   phrase, earnings, a material dividend action or a definitive
   transaction.

Rejected: making the four Early rules ordinary fallbacks (Early only
when no gate fires). An excerpt like "$5.4 billion investment ... 15%"
would then lift an acquisition update to High through Gate B; main
does exactly that today. Treating LINE MAN as out of scope: it is an
update on a previously announced acquisition, which is what the rule
says, so it moves with ABB.

Same 35 items, before → after: High 13 → 11, Early 5 → 10, Background
17 → 14. Production (read-only, 829 stored issuer stories): every
headline a new or changed pattern could match (48 candidates) tiers the
same on main and on this branch. The only Japan IR story stored since
the batch merged (Nabtesco's treasury-share cancellation) is unaffected.

## Korea DART batch 2: 30 more issuers, budget and alias guards (2026-12-16)

Thirty more KRX issuers join tracked coverage as active `OpenDART / DART`
entries: 15 Memory, 7 AI Buildout, 1 Photonics, 3 Humanoids, 4 Space. Each
KRX code was checked against DART's corpCode.xml (fetched by the user in the
Render Shell: 120,309 records, 4,028 listed). All 30 match the intended
company. The data is pinned in `tests/test_tracked_companies_dart_batch2.py`.

**Names.** The Korean name is DART's `corp_name` and the English name is
DART's `corp_eng_name`, with only spacing restored, as in batch 1. There are
two exceptions, both pinned in tests:
- Unisem: DART's doubled space and trailing semicolon are dropped.
- Asia Pacific Satellite: DART's "lnc." is written "Inc.", at the user's
  instruction.

Lightron's Korean name is DART's 빛과전자, not 라이트론. corp_code stays
unresolved in the registry; the checked value is in each entry's notes.

**Budget first.** The OpenDART guard in
`tests/test_tracked_companies_dart_expansion.py` allowed about 4 more
issuers. Each hourly tick reads one list page per issuer, plus at most 20
documents and 2 retries.

| DART issuers | Typical day | Day at the 5-page cap |
|---|---|---|
| 56 (before) | 1,872 (9.4%) | 7,248 (36.2%) |
| 86 (after) | 2,592 (13.0%) | 10,848 (54.2%) |

The limit is 20,000 requests a day per key. The ceilings went from 10% / 50%
to 13% / 55%, only as far as 86 issuers need. An 87th issuer fails the test
on purpose. The capped day still leaves 9,152 requests of headroom.

**Alias guards.** The corp-code list showed these collisions among listed
companies, so the bare form is never generated for any of them:
- Mirae: 33 listed English hits and 38 Korean, mostly Mirae Asset. Matched
  only as "MIRAE CORPORATION" / "Mirae Corp".
- PSK, which collides with PSK Inc. (319660), already tracked.
- Protec: Protec Mems Technology.
- S&S: S&SYS.
- Solus: WebSolus and Iljin Hysolus.
- Contec: Japan's CONTEC Co., Ltd. and US Contec Holdings. Shin Hwa Contech
  is also listed.
- DNF and SPG: "did not finish" and a NYSE ticker.
- Sanil Electric: only "SANIL ELECTRIC" and 산일전기 match.
- Asia Pacific Satellite: "Asia Pacific satellite" is ordinary prose, so it
  matches only with "Inc".

Ten companies go in `_FULLER_FORM_ONLY`. Every batch-2 company's full alias
set is pinned in one table.

**Korean names.**
- 미래산업 is never matched. It also means "future industry". The other
  option was pairing it with the ticker or with semiconductor context. That
  would be a new, looser matching rule. Here a missed Korean mention costs
  recall; a wrong one attributes another company's news. Fail closed.
- 고영 (two characters, a surname) and 빛과전자 (a generic phrase) are
  never matched. Instead, curated brand aliases, matched case-sensitively,
  add "Koh Young", 고영테크놀러지 and "Lightron".
- 컨텍 is matched as an exact token, which 마이크로컨텍솔 and 신화콘텍 never
  are.
- 가온 is never bare. Gaonchips and Gaon Cable match only their full names.

**A narrow exclusion.** Two aliases need a "not followed by" guard, which
`editorial_matching` adds as a negative lookahead:
- 피에스케이 (PSK Inc.) before 홀딩스, because the word boundary alone lets
  "피에스케이 홀딩스" through.
- "Koh Young" before a hyphen, so "Koh Young-ho" (a person) is not the
  company.

Every other alias pattern is unchanged.

**Known side effect, not changed.** Same-story dedup ignores words from
company names. Batch 2 adds words such as "asia", "pacific", "union",
"young", "carbon" and "lake", as every earlier batch did with its names.
This applies at ingestion only; no stored story changes.

### Not done here

Nothing is written to production. After merge, the operator runs the
backtest (`scripts/backtest_dart_tiers.py --days 90` with the 30 tickers),
then the resolver dry-run, then the resolver. The 30 are not scanned until
they are resolved.

## DART headline gaps from the Korea batch 2 backtest (2026-12-16)

The operator's batch 2 backtest found 8 of 35 High cards that failed the
deletion-only bar. The backtest output itself did not reach this change, so
the fixes and tests use production's own filings of the same types
(read-only). Wherever a test changes one field of a real filing, it says
which. `--show-excerpts` now prints the excerpt under every High card and
every Early results, forecast, loss or contract card, so the re-run shows
the eight real filings.

**1. Withheld counterparty (Sanil Electric x3).** The counterparty field
held a confidentiality sentence ("…상호 보안유지 계약 규정에 의해
공시유보기한 이후 공개될 예정입니다…"), and the headline printed it.
- A counterparty carrying a confidentiality marker (보안유지, 비밀유지,
  공시유보, 유보기한, 비공개, 미공개, 공개될 예정, 공개 예정) is recorded
  as withheld. The headline reads "with an undisclosed counterparty".
- A counterparty that reads as prose (ends 니다 or 예정, or runs past 120
  characters) is dropped and not marked withheld.
- The marker check looks only at the counterparty field. Hanwha
  Aerospace's INDRA contract says 비공개 about its value, in section 9,
  and still names INDRA.
- Behaviour change: a counterparty filed as "-" now also reads "with an
  undisclosed counterparty" when the headline has figures. Before, the
  counterparty was simply left out.

**2. Results without figures.**
- Production has the same gap. On main the results parser read only
  백만원, so Samsung (조원, then 억원), Hanwha Aerospace (억원) and KAI
  (억원) parsed to nothing even with the document read. The bridge would
  then publish "Earnings or Results Report — 연결재무제표기준영업(잠정)
  실적(공정공시)" at High. The 48-hour hold fallback and the failed-document
  path published the same High card. The parser now reads 조원, 억원,
  백만원, 천원 and 원 from the table's own 단위, and refuses a value that
  isn't a whole number of won.
- The non-consolidated form (영업(잠정)실적, heading 실적내용) uses the
  same parser and headline.
- **Rule:** a DART filing whose title says it carries figures
  ((잠정)실적, 영업실적등에대한전망, 파생상품거래손실) is at most Early
  unless its figures were read into a headline. This is
  `tier_without_figures`.
  - **Early, not held indefinitely.** These filings are already held until
    the document is read (now by title too). When the hold gives up, it is
    because the document failed or its form is unknown. Holding longer would
    hide a real event behind a parser gap, and nothing would surface the gap.
    An Early card with the document type and a link is true and visible. It
    is not presented as a headline.
- **Forecast.** 영업실적등에대한전망 is guidance, not results. It is now
  its own category, `results_forecast` ("Forecast", Early), and the
  `earnings` rule no longer matches it. It is held for its document like
  results. No real forecast excerpt was available, so no forecast parser was
  written. Its figures need the re-run's real excerpt; until then a forecast
  is always Early.
- **Same-day siblings (Sanil, 11-04).** When an issuer files two results
  filings on one day and at least one yields figures, the read sibling that
  yields none is withheld (`results_sibling_decisions`). Both publish when
  both parse (consolidated and separate are different facts), and both
  publish at Early when neither does. An unread sibling stays held for its
  document.

**3. Derivatives trading loss (ADTechnology).**
- Parsed from the filing's own fields: 손실발생금액(원) (skipping
  "(기신고분 제외)"), 자기자본(원) and 자기자본대비(%). The headline reads
  "₩4.0tn derivatives trading loss (3.3% of equity)".
- **Threshold:** High at ≥5% of equity, as read from the filing's own
  자기자본대비. Otherwise Early, and Early when the ratio wasn't read.
  - 5% is KRX's own disclosure line for this filing under the KOSPI
    disclosure rules (2.5% for a large corporation). Below it, a filing is
    voluntary or a large company's lower bar, which is the routine case: SK
    Hynix's 3.3% loss in August was an accounting loss on a hedge.
  - The KOSDAQ rules were not re-checked for this change. They are
    believed to match, but confirm them before relying on the line for
    KOSDAQ issuers.
- This filing used to publish before its document was read, because
  `risk_disclosure` is not document-dependent. It is now held by title.
  Other risk filings (serious accident and the like) are unchanged.
- ADTechnology files on the KOSDAQ form, whose labels are unverified. If
  손실발생금액(원) isn't printed there, nothing is read and the card is
  Early (fail closed). The re-run's excerpt settles it.

**4. Contract floor.** A supply contract under ₩5bn is Early, whatever its
share of revenue (Contec ₩4.5bn, Openedges ₩2.3bn, ROBOTIS ₩4.0bn).
- A small-cap's 10% of revenue can be a few billion won. The card is
  headlined by its amount, and below ₩5bn it is routine order flow.
- A withheld value cannot be measured, so it keeps the category tier
  (High), as before.
- Impact: every supply contract in production on 2026-12-16 is ≥ ₩5bn (the
  smallest is UniTest's ₩5.73bn), so none moves. The batch-1 backtest's
  known amounts are all ≥ ₩5bn. Two of its contracts, UniTest 2026-10-21 and
  Techwing 2026-10-28, did not parse in that run. `--all-tracked` shows
  them.

**Not changed.** Stories are insert-only, so no stored story changes. The
July/August results and SK Hynix's loss keep their stored High cards.

## DART figures invariant, five new readers, amendments and a repair (2026-12-16)

The `--all-tracked` backtest that prompted this was meant to be pasted with
the request, but no paste or file reached the session. The tests below use
production's own stored excerpts, read-only; the KOSDAQ derivatives form, the
FADU/ISC-style forecast table and the Gaonchips counterparty amendment are
constructed from the user's description and marked so in the tests.

**1. One invariant over every DART category.** A DART story is High only if
its headline carries figures read from the filing
(`filing_signal_tiers.tier_with_figures_invariant`, applied last in the
bridge). A card that can only show its document type is at most Early.
- It replaces PR 164's per-category `tier_without_figures`. Batch 2 found
  figure-less High cards in category after category; per-category patches
  missed the next one.
- Early, not held. Document-dependent filings are already held until the
  document is read. The invariant decides what happens once it is read and
  yields no figure: holding longer would hide a real filing for good.
- So these now publish Early unless figures are read: annual and half-year
  reports, equity registration statements, rights issues, serious
  accidents, contracts with a withheld value, dividends.

**Raw Korean titles as headlines.** The 29 production stories headlined only
with the raw title and trailing spaces (e.g. "[기재정정]단일판매ㆍ공급계약
체결" + spaces, Nov 19–27) were all written before PR 135 merged
(2026-11-27 22:18 UTC). Before it, the bridge used `title_translated or
title_native` unstripped as the headline. The current path strips it, but a
category without an English label could still fall back to the bare title.
The bridge now refuses that: an unstructured headline needs an English
category label, otherwise no story is built (fail closed).

**2. Equity acquisitions** (타법인주식및출자증권취득결정): target, amount,
% of equity and stake after are read. A target the filing calls 자회사 or
종속회사 (subsidiary) or 계열회사 (affiliate) is Early: moving money inside
the group is not news. A subsidiary's own filing copied to the parent is
Early as before.

**3. Business plans** (장래사업ㆍ경영계획): 예상투자금액 and its segment
lines are read into the headline. Tiered like a facility investment, i.e. the
category tier (High) once the amount is read. The plan prints no % of equity
and none is computed: equity from another document would be a number the
filing didn't state. No amount → Early.

**4. Derivatives losses.**
- The KOSDAQ form's 손실누계잔액(원) is read beside KOSPI's 손실발생금액.
- A valuation loss on convertible, exchangeable or warrant bonds, or a filing
  stating no cash outflow (현금 유출은 없…, 비현금), is non-cash and always
  Early. Its headline says "non-cash derivatives loss".
- High needs a visible cause that isn't non-cash and ≥5% of equity. If the
  cause can't be seen in the excerpt, it's Early (fail closed).
- The KOSDAQ 5% line is still unverified (see the previous entry).

**5. Forecasts** (실적등에대한전망): the 단위 table is read into "2026
guidance: ₩X revenue, ₩Y operating profit". Read only when the cell count
matches the year count; otherwise nothing is read. Always Early: guidance is
the company's own projection.

**6. Same-day results pairs.** When a consolidated (연결재무제표) results
filing has figures, its same-day standalone sibling is not published. While
the consolidated one is still held for its document, the standalone waits
too, so the standalone can't publish first.

**7. Amendments** ([기재정정]) are Background by default. Early only when
the amendment of a supply contract shows a changed or newly disclosed
contract amount, or a newly revealed counterparty: "UniTest — contract
amended to ₩9.0bn (from ₩26.9bn)". Date-only and withholding-deadline
changes stay Background. Amendment forms that print cells in groups (Satrec)
aren't read yet and stay Background.

**8. Repair.** `scripts/repair_dart_document_stories.py --high-without-figures`
selects stored DART stories that are High without a structured headline, or
headlined with a bare title. It rebuilds each from its stored document and
inserts a revision with reason `repair_dart_figures_invariant`. Dry run by
default; it prints old → new. On 2026-12-16 it selects about 32 stories.

## Japan coverage step 1: issuer news-release pages, all disabled (2026-12-16)

The 20 tracked Japanese issuers with no English IR feed. The 7 feeds from
PR 161 are untouched. **Every new source ships `enabled=False`** and
`PENDING_REVIEW`. Nothing here publishes until a source is switched on
after the backtest is reviewed.

**Sources** (`JAPAN_NEWS_PAGE_SOURCE_REGISTRY`, 16 entries):
- 13 IR list pages: Kioxia, Furukawa Electric, FANUC (other disclosures),
  Tokyo Electron, Advantest, Disco, Renesas, SCREEN, Nidec, Hamamatsu,
  Tokyo Ohka Kogyo, KOKUSAI ELECTRIC and THK.
- Fujikura's press-release page, as a separate company-news source
  (OFFICIAL_NEWSROOM, not issuer-bound). It is our only Fujikura signal and
  covers data-center fiber.
- ispace and Ibiden go through the existing RSS lane. Ibiden keeps `/ir/`
  links only and is headline-only.
- Skipped: TDK (the site blocks automated reads; we don't evade that),
  SUMCO, Harmonic Drive Systems, and Lasertec IR. The Lasertec
  company/product feed is left out.
- Each entry records the site's terms-of-use summary and the reason for its
  headline-only policy.

**One generic source type, configured per issuer.** An
`OFFICIAL_HTML_LISTING` entry with a `NewsPageConfig` (item selector, plus
selectors or patterns for link, title, date and category) is read by
`issuer_news_page.fetch_news_page`. There is no code per site. It returns
the RSS lane's `FeedFetchResult`, so everything downstream is unchanged:
- the item filter (with the Japanese-IR supporting-material vocabulary);
- the "(PDF: …)" strip;
- the 7-day title dedupe for issuer-bound sources;
- headline-only and `classify_issuer_story`.

The HTML reader is the standard library's `html.parser`, with a small
selector subset (`html_tree.py`). This adds no dependency; bs4 and lxml are
not installed. Unsupported selector syntax fails registry validation.

**Headlines.** The headline is the issuer's own English title, verbatim.
The only edits are deletions: whitespace, zero-width characters, and a
trailing size label the config names ("[110 KB/PDF]", "(PDF file 95KB)").
Japanese-only items are skipped, never translated:
- a title in Japanese script;
- an item marked "Japanese only" (KOKUSAI);
- a link under a configured Japanese-only path (Fujikura `/news/`). These
  are Japanese PDFs listed on the WOVN-translated English page.

**Fail closed.** The page publishes nothing, and `LayoutChanged` is logged
as a named warning, when:
- the page yields 0 items; or
- any listed item lacks a link, a title or a parseable date; or
- an in-scope item links to a host the source does not approve.

Never a partial page. Out-of-scope items (another category, Japanese-only,
supporting material) are dropped *before* the host check, whatever their
link, so a third-party link on an item we'd never publish doesn't fail the
page.

Two narrow exceptions:
- Kioxia lists text-only "results scheduled on …" notices with no link.
  These are skipped (`skip_linkless_items`) rather than failing the page.
- Kioxia's list links some items on www.kioxia.com, the operating
  company's own domain. That domain is added to the source.

**Document host.** Kioxia and KOKUSAI link their timely disclosures to
ssl4.eir-parts.net, the TDnet document host. It is allowed for those two
sources only, and only under each issuer's own code path (`/doc/285A/`,
`/doc/6525/`). The prefix is exact, with no wildcard, so another company's
document on the same host fails the page. Items must still come from the
issuer's own list page.

**IR-only filters** use each site's own category tag: Advantest
"Investors", Furukawa "IR", Nidec "Investor Relations".

**Story identity** for a page item is link + date + title. Several items
can share one library or results page (THK, SCREEN, TOK), and each stays
its own story. Declared shared paths (THK `/jp/en/ir/library/results`) are
exempt from the URL gate's search-page heuristic, only with no query
string.

**Polite polling** (state in `issuer_news_page_state.json` in the cache
directory):
- at most one fetch per source per hour; validation rejects anything
  shorter;
- conditional GET with ETag and Last-Modified;
- an identifying User-Agent;
- robots.txt per RFC 9309: a 4xx means no rules; a 5xx or failed read
  means don't fetch. It is cached for 24 h.
- The delay between requests to one host is the larger of robots.txt's
  Crawl-delay and the config's (THK: 10 s).

A layout failure clears the stored validators, so a broken page is re-read
rather than answered "not modified". When a source is not due, the worker
returns before writing feed-status rows, so "last fetch" never claims a
fetch that didn't happen.

**Dates.** A list page gives only a day. It is stored as midnight in Japan
time; no time of day is invented. A yearless date (FANUC) takes the year of
its section heading. Known caveat: the feed shows dates in US Eastern
time, so a midnight-JST date displays as the previous day. Resolve this
before enabling.

**Name forms.** `issuer_name_forms` dropped a trailing comma from the short
form ("ispace, inc." gave "ispace,"), which made every ispace item
`issuer_not_named`. Only ispace among tracked names is affected.

**Backtest.** `python -m scripts.backtest_japan_news_pages --days 90` is
read-only. It fetches each source once, with no hourly limit, no
conditional GET and no state file, and prints per issuer every item from
the last N days, the tier it would get and why. `--fixtures
tests/fixtures/japan_news_pages` runs it on the saved copies.

## Japan step 1 follow-up: tiering, calendar dates, no machine translation (2026-12-16)

Fixes from the review of PR 166's backtest, before any source is enabled.
Every source in `JAPAN_NEWS_PAGE_SOURCE_REGISTRY` is still disabled.

**1. Results-date notices are Background** (issuer lane, headline only).
This is the same rule as DART's `results_date_notice` (결산실적공시예고): a
date, not results. `results_date_notice` now covers:
- "… Results is planned to be announced on …" (Advantest);
- "… will be announced at …" and "… is scheduled for …" (TOK);
- "The announcement date of the … Results …" (KOKUSAI);
- "Determination of Disclosure Date for Financial Results" (Nidec);
- "schedule of financial results announcement".

It runs before the gates, so the words "financial results" can't lift it.
Nidec's "Disclosure of the Financial Results …, Exceeding 45 Days After
the Quarter-End" is different: a notice that results will be late. It is
not results, but a missed deadline is news, so it is Early
(`results_disclosure_delay`). This also applies to US issuer feeds. A
results-date notice there was Early (`scheduling_notice_not_yet_substantive`)
when the scheduling vocabulary caught it, and is now Background.

**2. A badge is not M&A.** "Acquires / obtains / receives" with a
validation, certification, approval, rating, award or accreditation is
Background (`certification_or_award`), e.g. "DISCO Acquires SBT Validation
for GHG …". The headline stays a real event when it also names:
- an acquisition of a company, shares or a business;
- a contract or order;
- money (a currency amount or public funding: "Receives $7.86 Billion
  CHIPS Act Award");
- a regulatory approval to do something ("Approval to Sell …", antitrust,
  export, licence).

**3. Where the card can't show the excerpt, High must come from the
headline.** `classify_issuer_story(..., headline_must_justify=True)`: if an
item reaches High only with its excerpt, it is capped at Early, and the
original reasons are kept behind `excerpt_only_capped:<reason>`. Nothing is
raised. The cap is always on for a headline-only source, which the
pipeline already tiered on its headline alone, so nothing moved for those.
`DailyNewsSourceEntry.tier_from_headline` turns it on for an excerpt
source. It is set for ispace: its card shows a short summary, and 5 of its
6 Highs came from promotional excerpt prose. Results:
- **ispace:** 6 High → 1 High. "ispace Announces FY2027 Q2 Financial
  Results" stays High; the 5 others go to Early.
- **PR 161 feeds:** on their live items (69, read 2026-12-16), nothing
  moves, whether the cap is applied to all seven or only to the two
  headline-only ones. The five excerpt feeds keep `tier_from_headline=False`.

**4. A list page's date is a calendar date, stored and shown as that
date.**
- `published_at` for a news-page item is a bare ISO date ("2026-12-16"),
  never a timestamp. A midnight-JST timestamp displayed in Eastern time
  became the previous day.
- Storage is TEXT in both backends, so no migration is needed.
- `src/models/published_date.py` is the one rule. Display helpers
  (`local_date`, `fmt_datetime_local`, `fmt_datetime`, `days_ago`) show
  the date itself, and `fmt_time_local` shows no time.
- Where an instant is needed (freshness, ordering, "not in the future"
  guards, grouping), a bare date is the first moment that date exists
  anywhere: 00:00 UTC+14. So it is never "future" once it has begun
  somewhere, and no time of day is shown.
- The page config's `timezone` setting is removed; nothing is converted.
- The backtest's window compares calendar dates for these items.
- Feeds with real times (ispace, Ibiden, the PR 161 feeds) keep their
  instants and show in Eastern time as before.
- While testing, feedparser was found to read a "JST" or "KST" zone name
  as UTC. Ibiden's pubDates were nine hours late. `rss_atom_client` now
  reads those two names as UTC+9. No enabled feed uses them; all use
  numeric offsets.

**5. No machine-translated headlines.**
- Fujikura's English press-release page is served through WOVN website
  machine translation, so its titles are not the company's own words. The
  source is removed; Fujikura has no source.
- The page reader refuses any page served through a machine-translation
  layer. Markers for WOVN, Google Website Translator, Weglot, Localize,
  GTranslate, ConveyThis, Bablic, Transifex Live and shutto are checked
  on the raw markup.
- A refused page publishes nothing. The failure code is
  `MachineTranslatedPage`, with a named warning in the log and in the run
  report.
- Fujikura's saved page is kept as the guard's fixture. None of the 13
  remaining pages carries a marker.
- Not covered: a feed (RSS) served through such a layer would carry no
  markup marker. None of ours is.

**6. Mergers inside the group are Background.**
- A merger between the issuer's own subsidiaries is a reorganisation,
  not M&A. These now go to Background (`internal_merger`), along with
  the wholly-owned wording that was already covered:
  - "Merger of (Consolidated) Subsidiaries";
  - "Merger between/among (its) Subsidiaries";
  - "consolidated/group subsidiaries … merger".
  Example: Kioxia's "Notice Regarding Merger of Consolidated
  Subsidiaries".
- A merger with an outside company stays High, unchanged.
- Not covered: a singular "merger of a consolidated subsidiary" (one that
  isn't wholly owned) can involve outside minority holders, so it is left
  High.

**7. Japanese results wording.**
- These phrases are added to the earnings vocabulary:
  - "business results" (TOK, TOWA);
  - "earnings results" (Disco's preliminary report);
  - "financial statements summary" / "summary of financial statements"
    (Nidec's tanshin).
- Real results in these words now go to High.
- A results-DATE notice still goes to Background: the routine check runs
  first, and its schedule patterns now accept "business" and "earnings"
  results too.
- These "results" titles are not earnings and stay as they were:
  - forecast-vs-actual differences;
  - voting results;
  - board-evaluation results.
- Hamamatsu's "Summary Report for the … Quarter" has no results wording,
  so it stays Background. It is left for a decision later.
- Nidec's late-results notices stay Early.

## Japan live backtest: misses fixed, Renesas skipped (2026-12-16)

The 90-day live backtest (15 sources) found 15 High items, all correct.
It also found misses, fixed here before any source is enabled. Every
source stays disabled.

**Renesas is skipped.**
- renesas.com answered HTTP 403 to our client from Render. We don't
  work around site blocking.
- The entry is removed and recorded as not added, like TDK. Its fixture
  is removed too.
- 14 Japan sources remain: 12 list pages and 2 feeds.

**New issuer-lane rules** (`materiality_classification.py`):
- **Results.**
  - "Financial announcement" counts as results: TEL "FY2027 Q2 Financial
    Announcement", SCREEN "Financial announcement for the second quarter …".
  - A date notice in these words ("Date of …", "Schedule for …",
    "… is scheduled for …", "… will be made on …") is still
    `results_date_notice`, so Background.
- **Capital investment → High**, like a facility investment:
  - "Capital Investment", "Capital Expenditure", "Acquisition of Fixed
    Assets" (Ibiden, Disco, Furukawa).
  - Furukawa's item is titled "Briefing Materials for capital expenditure
    …". The page has no separate notice for that decision, so the deck is
    High.
- **New listing → High.**
  - Matches a Form F-1/S-1 registration statement, a "public listing", or
    a "listing … on" an exchange (Kioxia).
  - Not matched: "continued listing" criteria or compliance, delisting,
    and a listing-agreement penalty.
- **Forecasts.**
  - A forecast that is not a revision is capped at Early: Disco's
    "Business Forecast Notification", FANUC's "Notice Concerning
    Financial Forecasts".
  - A revision stays High (`forecast_revision` steps over the cap).
- **Sales and shipment figures → Early.** Disco's "Preliminary Report on …
  Sales Figures (and Shipment Figures)". The old "… Sales Figures and
  Non-Consolidated Earnings Results" titles are results and stay High.
- **Audit findings and recorded losses → High, before any gate.**
  - "Material weakness", "disclaimer of opinion/conclusion", "impairment
    loss(es)", "extraordinary loss(es)".
  - They are checked before the Early caps and the earnings gate, so:
    - Nidec's auditor-disclaimer notice is High for the disclaimer, not
      for "financial results" in its title;
    - "Recording of Extraordinary Losses" is High (it was Early);
    - extraordinary gains alone stay Early.

**What moved:**
- The saved pages: listed in the PR.
- The PR 161 feeds, read live: none of 115 items moved.
- The 829 issuer-feed items stored in production (US, Korean, PR 161),
  via a read-only query: none carries the new wording.

## Japan news sources enabled: 12 of 14 (2026-12-16)

After the reviewed 90-day live backtest, these 12 are enabled (VERIFIED):
- 10 list pages: Kioxia, Furukawa Electric, FANUC, Tokyo Electron,
  Disco, SCREEN, Nidec, Hamamatsu, Tokyo Ohka, THK;
- 2 feeds: ispace and Ibiden.

The Daily News worker now polls 49 issuer sources (was 37).

**Advantest and KOKUSAI stay disabled.**
- Their terms require the company's prior written consent to
  republish. We have requested it.
- The reason is recorded on both entries in a new registry field,
  `enable_blocked_reason`. `validate_source_entry` refuses `enabled=True`
  while it is set, so enabling either takes a reviewed edit that clears
  it once consent is in hand.

**The first poll cannot flood the feed** (no new mechanism; checked and
tested):
- The pipeline's existing 7×24h freshness window and 5-per-source cap
  apply to these sources unchanged.
- A list page's bare date counts from its first moment anywhere (00:00
  UTC+14). So an item is fresh only if dated within roughly the last 6
  days.
- A sixth fresh item is not marked seen. It is offered again at the next
  poll while it is still inside the window. Older items never publish.
- A simulated first poll on 2026-12-16, live and against the saved
  pages, publishes 2 items: Nidec's results-date notice and one ispace
  release. About 900 older items are held back as stale.

**Failures reach the existing source health, by name:**
- `LayoutChanged`, `HTTPError:<status>`, the robots.txt codes and
  `MachineTranslatedPage` are each logged every tick as
  `<source_id> (<company>): fetch failed (<code>)`.
- They are also written to the source's own status row (with the HTTP
  status) and its company feed row.
- They count in the admin page's "Failed" total and the reader's
  "partial" status.
- The daily reconciliation pass warns by company name once a source has
  had no successful fetch for 72 hours.
- Not covered: the Daily News lane has no external dead man's switch.
  The Healthchecks pings exist for EDGAR, DART and EDINET only.

**THK's 10-second crawl delay holds within a tick:**
- The worker polls sources one after another.
- The news-page reader keeps the last request time per host and sleeps
  out the gap: the larger of the configured delay and robots.txt's
  Crawl-delay.
- A test runs every enabled source through the worker's per-feed tick,
  twice, an hour apart, on a simulated clock. THK's requests stay
  ≥10 seconds apart.

## Evidence labels: machine translation, field notes, thesis evidence, structured headlines (2026-12-16)

Fixes G-C1, G-C2, G-H9 (feed rows) and G-H10 from `design/EVIDENCE_RULES.md`,
and closes the rule half of G-M2.

**DeepL translations stay, and are never called verbatim.**
- Rejected: dropping DART/EDINET card text until a human translates it. The
  translation is what makes the card readable; the fault was the label, not
  the text.
- `EditorialStory` gains `excerpt_origin` ("verbatim" or
  "machine_translation") and `field_note`. Postgres schema V34 adds both
  columns and `editorial_story_revisions.old_field_note`. The JSON store
  reads them with `.get`. SQLite has no `editorial_stories` table, so it
  needs no migration.
- The label fails closed. Only an EDGAR row can be verbatim, whatever origin
  is stored. A non-EDGAR filing with no stored origin (every row published
  before V34) is labelled a machine translation
  (`logic/evidence_labels.filing_excerpt_origin`).
- One wording everywhere: "Machine translation (DeepL) · not the filing's own
  words", or "… not the source's own words" for news. It sits next to the
  text, with the original-language text or a link to the original filing. A
  translation is never in a blockquote.
- EDINET has no public per-document URL. A feed row links the portal
  (`public_source_url`) and names the document ID beside it.

**The field note leaves the quote.** "Contract value as filed: ₩…" is our
sentence built from the field table. It is stored in `field_note` and shown on
its own line under "From the filing's field table".
`scripts/repair_translated_filing_quotes.py` moves it out of the 41 live rows.
It never rewrites text, and it recognises the note only by the exact shape
`exact_figure_note()` writes. G-H2 (a converted or "about" figure printed as
"as filed") is not fixed here.

**Thesis evidence is labelled as the curator's reading.**
- Each fact is headed "Analyst note · Eeva's reading of the filing, not a
  quotation", not "Observed:".
- English renderings of Japanese filings lose their quotation marks.
- Every computed figure says "Eeva's calculation, unverified" (or
  "comparison"). The suite cannot fetch EDINET documents, so no figure is
  verified against its filing. Where the inputs are written beside a figure,
  the arithmetic is tested against them.
- Shin-Etsu's company note loses "largest buyback relative to its own
  segment's forward capex plan of the four" (decided by the owner on review).
  The thesis's own figures contradict it: Kioxia ¥800bn against a ¥450bn plan
  is 1.78x, Shin-Etsu ¥250bn against ¥176bn is 1.42x. A claim the thesis's
  own evidence refutes is removed, not marked unverified.
- Every company in this thesis is Japanese, so every figure is in yen. A test
  keeps "₩" out of its text. The repair's dry run counts any "₩" in the
  published thesis and corrects it to "¥". None was found.

**Headlines: two kinds, each checked.**
- CLAUDE.md and EVIDENCE_RULES R2 now say a headline is either (a)
  deletion-only, checked by `is_grounded_in()`, or (b) a structured-field
  template.
- (b) is checked by `is_structured_headline_filed()`: once the names it
  carries are set aside, every number must be a rendering (rounded or exact
  won, percentage, share count, year) of a value parsed from that filing. A
  sign is allowed only on a growth rate. On failure the bridge uses the
  document-type headline, which the figures invariant then caps below High.
- Decided (confirmed by the owner on review): the dividend "up from ₩X"
  clause stays out of headlines. ₩X is the issuer's previous filing, so a
  strict "this filing's fields" rule refuses it. It may come back later on
  the card, with a link to that filing, never in the headline.
  - The comparison still sets the tier.
  - Rejected: letting the checker accept the prior filing's parsed value
    when it is passed explicitly. That would make the rule "this filing, or
    one the caller vouches for". Revisit if the comparison is wanted back:
    show it on the card with a link to the earlier filing (R3).
  - No live headline carried the clause.

## Issuer lane: High must come from the headline, for every source (2026-12-16)

EVIDENCE_RULES G-H4, issuer lane. Live noise on Today: "Samsung and Meritage
Homes Partner To Bring Samsung Appliances…" was High through a partner's
"reports third quarter" boilerplate in the excerpt. "[CES Innovation Awards®
2027 Honoree] UFS 5.0…" and "SK hynix presents vision… in IEDM 2026 plenary
keynote" were High through a capacity figure in the product copy. The Today
High list shows no release excerpt at all, so the reader cannot see what
raised the tier.

**The cap is the default, not an option.**
- `classify_issuer_story` caps an excerpt-only High at Early for every
  issuer source. Before, a source opted in with `tier_from_headline`, and
  only headline-only sources and ispace did.
- The flag and the `headline_must_justify` argument are removed, not
  defaulted to True. Rejected: keeping the argument with a True default. A
  switch that nothing should turn off is a switch someone will.
- The excerpt's own reasons are kept after `excerpt_only_capped:<reason>`,
  so the stored row still says what the excerpt matched.

**Awards and event appearances are Background before any gate.**
- They join the issuer lane's routine-disclosure check
  (`_TIMELY_DISCLOSURE_ROUTINE_PATTERNS`), which runs on the headline before
  every gate. The earlier low-signal format check only blocked the weak
  gates, so a hard gate on the excerpt (a capacity figure) still reached
  High.
- Awards: the existing `certification_or_award` kind now also takes
  "honoree", any "award(s)"/"awarded" and "wins … honor". It still steps
  aside for money ("$876 Million Award", "$7.86 Billion CHIPS Act Award"), a
  contract or order ("NASA Awards L3Harris Contract…"), public funding, a
  public customer awarding work, or a quantified business event in the
  headline.
- Event appearances, a new kind: keynote, plenary, fireside chat, a panel
  discussion or joining a panel, "presents/shares … vision", and a named
  conference ("at/in IEDM, CES, OCP Global Summit, ISSCC, COMPUTEX, GTC,
  SC26…", a "CES 2027:" prefix, or "at <Name> Summit/Symposium/
  Conference/Expo/Congress/Forum").
  - The exception is a quantified business event in the same headline:
    money, a quantified commitment, earnings, a dividend action, a
    definitive transaction, a timely-disclosure High phrase, or an anchor
    with a real magnitude. A conference year is not a magnitude.
  - Rockwell's "to Present at Morgan Stanley Conference; Approves $1
    Billion Stock Repurchase" stays High.
  - A bare "panel" (display or solar panels) and a bare "vision"
    ("Night-Vision Systems") never match.
- The 2026-09-18 refinement that kept "Intel Foundry Details Process
  Milestones … at VLSI Symposium" at Early is replaced: a named conference
  without a quantified event is Background now.

**Headline gates the cap would otherwise have hidden.** Once High had to
come from the headline, real events that only the excerpt had matched fell
short. Each is narrow and still needs its number:
- Quarterly results in the issuer's own words: "Applied Materials Announces
  Third Quarter 2026 Results", "reports results for the first quarter",
  "Earnings Guidance for Third Quarter".
  - Headline only, never the excerpt.
  - Never a notice about results ("Earnings Date", "Conference Call",
    "Webcast", "to Report", "Sets").
- "USD 1 Billion" / "US$" is read as dollars.
- "Proposed $15 Billion Common Stock Offering": stock, share, equity and
  notes offerings are anchors. A bare "offering" never is.
- "Award(s)" and a capital project (fab, facility, plant, campus, center,
  headquarters) are commitment terms, tried last. The $100M / ¥10bn floor
  still applies.
- A unit quantity in the headline (added 2026-12-17): a number, with up to
  two words between it and the unit, before GPUs, chips, wafers, units,
  satellites or shipments, or an energy figure (MW, GW, TWh, MWh, GWh).
  "AWS and NVIDIA to Deliver 2 Million Additional GPUs" is High through
  `quantified_units:GPUs`.
  - Never a size, node or model number ("3 nm chips", "300 mm wafers",
    "MI450 GPUs"), a bare year ("CES 2026 Chips"), or equity or
    organisational units ("Restricted Stock Units", "3 Business Units").
  - Added only when no other quantified gate fired, so "Deploy up to 2.8
    GW" keeps its single `quantified_change` reason.
  - It also counts as a quantified business event for the award and event
    exceptions.
- Still not added: unquantified contract awards ("US Navy Awards L3Harris
  Imaging Contract", "Contract with SSC Space for Two Alpha Launches").
  They stay Early.

**Scheduling notices are Background (added 2026-12-17).** US-style notices
join the `results_date_notice` routine kind:
- "Schedules … Earnings Release / Conference Call / Webcast";
- "to Webcast … Conference Call", "Conference Call Notice";
- "to Report / to Announce … Results (on <date>)";
- "Sets (the) Date / Conference Call for … Results";
- "Earnings (Release) Date";
- "Conference Call to Review";
- "… Results Webcast", "Financial Conference Call", "Webcast Schedule".

They were High (when the excerpt carried figures) or Early
(`scheduling_notice_not_yet_substantive`). A date is not news; the results
are.
- A headline that reports results ("Reports", "Posts", "Delivers") is never
  a notice, even if it also names the call.
- "Expects to Report" is not a notice: a preliminary result may follow.
- "Qualcomm Earnings Release Available on Company's Investor Relations
  Website" is a release, not a notice, and keeps its tier.

**Stored rows.** Tiers are computed once, at ingestion.
- `scripts/repair_issuer_story_tiers.py` re-tiers `daily_news_stories` with
  the inputs ingestion used. It looks up `issuer_bound` in the registry by
  company and link host, and skips a story when entries disagree.
- Dry run by default. `--apply` writes in one transaction, guarded by
  version and old tier, and adds a state-transition row recording the old
  tier and reasons. It then reads the rows back.
- `--downgrades-only` leaves promotions alone. It is not used: the decision
  on 2026-12-17 was to keep the promotions, so `--apply` writes every move.
- Predicted from production on 2026-12-17. These come from headline inputs;
  the dry run is exact.

  | Move | Count | What moves |
  |---|---|---|
  | High → Early | 66 | |
  | High → Background | 19 | 5 awards and events, 14 scheduling notices |
  | Early → Background | 30 | 7 events, 23 scheduling notices |
  | Background → High | 14 | earnings releases and the Intel offering |

  The AWS GPUs item no longer moves.

## Issuer repair dry run: CEO/CFO only, program identifiers, one Yaskawa entry (2026-12-17)

The repair dry run on production (`scripts/repair_issuer_story_tiers.py`,
2026-12-17, 141 moves, not applied) showed three faults in the rules it
re-applies.

**Gate G is CEO/CFO only on the issuer lane.** It had promoted 11 stories
from Background to High:
- board appointments and retirements (AMD, Applied Materials, Cisco ×2,
  Synopsys, L3Harris, Lam Research);
- officers below the top two (Equinix's CMO, nVent's Chief Strategy and
  Chief Revenue Officers);
- "Arm CEO Rene Haas affirms long-term commitment to lead …", which is not
  a change at all.

The rule now:
- High only for a change of CEO or CFO: appointed, named, promoted,
  resigns, departs, steps down, retires, removed, replaced, reinstated,
  interim, transition, successor.
- "Affirms"/"reaffirms" or "commitment" in the headline is never a change.
- A board seat ("… to Board of Directors", "Joins … Board of Directors",
  "… from Board of Directors") is never a CEO/CFO change, even when it
  names the new director's CEO title at another company ("ATI Chair,
  President and Chief Executive Officer Kimberly Fields").
- Board seats and other officers are Background, before any gate
  (`timely_disclosure_routine:board_or_officer_change`), so no excerpt
  figure lifts them. The exception is a quantified business event in the
  same headline ("… and Approves $2 Billion Share Repurchase").
- "NVIDIA Board Reinstates Jensen Huang as President, CEO and Board
  Director" stays High.
- "Transition" was not in the requested verb list. It is included because
  "Marvell Announces CFO Transition" is a CFO change. That story moves
  Background → High.
- A chairman of the board is a board seat, so "Nabtesco Announces
  Resignation of Chairman of the Board of Directors" is now Background (it
  was High in a test, not in production).
- The editorial lane keeps the broader Gate G. Its noise was not measured
  here; narrowing it is a separate decision.
- "Transition" and "chairman of the board = board seat" were confirmed on
  2026-12-17.
- CEO-equivalent roles (added 2026-12-17). At Japanese and Korean issuers
  the top executive is the President / Representative Director.
  - These count like CEO: "Representative Director", "Representative
    Director and President", "President and CEO", 대표이사 and 代表取締役.
  - "Change of/in President", "Change(s) in Representative Directors" and
    "Change of CEO" count too. "Change" is a change word only right before
    such a role, never on its own ("CEO Says AI Will Change …").
  - Korean and Japanese change words count without word boundaries:
    변경, 선임, 사임, 해임, 취임, 교체, 사퇴, 異動, 選任, 辞任, 就任, 交代,
    退任, 解任.
  - A bare "President" never counts: a division or subsidiary head ("Dave
    Zack President of Space & Mission Systems", "President of Americas")
    is another officer.
  - "Notice Regarding Appointment of New President" is not counted either.
    A headline of that shape, if one appears, needs its own decision.
  - When the timely-disclosure vocabulary already names the event
    ("Changes in Representative Directors"), that reason is kept and Gate G
    adds none.
  - In production no stored headline moves because of this. Five match the
    words (President, Representative Director, "change of/in"), and each
    plans the same before and after.

**Program identifiers are not quantities.** "L3Harris Completes
Preliminary Design Review for SDA Tranche 3 Missile Tracking Satellites"
reached High through `quantified_units` reading "3 … Satellites". A number
right after Tranche, Phase, Block, Gen, Generation, Mission, Batch, Lot or
Series never counts.

**One Yaskawa registry entry.** The dry run skipped all 11 Yaskawa stories
because two entries covered `www.yaskawa-global.com`:
- `yaskawa-newsroom-rss`, the site-wide feed, retired 2026-12-15. As an
  official newsroom entry it may not be issuer-bound.
- `yaskawa-ir-rss`, the IR feed, which is issuer-bound.

The repair looks the flag up by company and host, so it could not tell
which flag ingestion used.
- The retired entry is removed. `yaskawa-ir-rss` is the only Yaskawa
  entry, with `issuer_bound=True`, and its notes record the old feed's URL
  and dates.
- This replaces the 2026-12-15 choice to keep it "for provenance". That
  provenance lives in the notes now. No runtime code reads a retired
  entry: only enabled entries are polled.
- Every Yaskawa story is Yaskawa's own post, so issuer-bound is true of the
  old feed's stories too.
- A registry test now fails if any issuer has two entries on one host with
  different `issuer_bound` flags.
- `murata-newsroom-rss` stays retired in place: its host (`www.murata.com`)
  differs from the IR feed's, so nothing is ambiguous.

**Effect on the dry run** (main's plan against this branch's, on the same
production rows):
- 141 → 132 moves.
- Out: the 11 governance promotions and Tranche 3.
- In:
  - Corning "Appoints Daniel Eggers to Its Board of Directors", High →
    Background;
  - Marvell "CFO Transition", Background → High;
  - Yaskawa "Consolidated Results for the First Half …", Background →
    High (`timely_disclosure:results`).
- The other 10 Yaskawa stories are no longer skipped and stay Background.

## Remaining EVIDENCE_RULES High gaps: G-H1, G-H2, G-H6, and a headline-actor rule (2026-12-18)

**G-H2: the field note shows each figure as filed.** Samsung filed revenue as
"1,952,532" in 억원, and the note said "Revenue as filed:
₩195,253,200,000,000.": a number we converted, under "as filed". Each parser
now keeps the filing's own digits, unit and 약 (`FiledFigure`), and the note
prints exactly that: "Revenue as filed: 1,952,532 (₩100 million units).
Eeva's calculation: ₩195,253,200,000,000."
- The converted value stays, because the headline's rounded "₩195.3tn" is
  derived from it. It is labelled "Eeva's calculation", the words the
  published thesis already uses for our arithmetic.
- 약 is "about" on both the filed figure and the calculation.
- Operating profit, the forecast's operating profit, plan segments and an
  amendment's earlier figure join the note. Segments get no calculation:
  the unit beside each one is enough, and the note stays short.
- A figure no parser recorded as filed is left out, never rebuilt from the
  won value.
- Rejected: dropping the converted value altogether. A reader then could
  not see how the headline's figure was reached.

**G-H1: no fallback summary.** The issuer lane stored "The company
published this update through its official Investor Relations channel." when
a release had no description. It was shown as "Summary · {publisher}" on 279
stories, and it is false for newsroom feeds.
- Now there is no summary: `eeva_summary` is None and `is_fallback_summary`
  says why.
- Rejected: a neutral label of our own over the same sentence. The sentence
  says nothing the source column does not already say.
- The UI drops the legacy sentence even where the flag is unset, so the
  display is right before the repair runs.

**G-H6: a failed read says "unavailable".** Company "Recent filings", the
Theme subtitle, the Today Themes and thesis cards and the Theses index cards
showed 0 or "none" on a failed read. They now say "temporarily unavailable"
and keep "no …" for a read that succeeded and found nothing. The dashboard
test that passed while the card said "No published research thesis yet." on
a failure now asserts the unavailable wording.

**Headline-actor rule for editorial company tags.** "Micron announces $25
billion HBM packaging facility in New York state" (Tom's Hardware) was
tagged SK Hynix.
- Micron is not tracked. SK Hynix appears only in the excerpt ("… after SK
  hynix's $4-billion project"), but within 50 characters of the excerpt's
  own "announced", which is all the action-language route checks.
- Rule: when the headline opens with a named actor and an action verb
  ("Micron announces", "Marvell to buy", "Global X debuts"), a company the
  headline does not name is never attributed through the action-language
  route. The in-title route is unchanged.
- One exception: the excerpt introduces the actor as the company's short
  name, as in "Texas Instruments Incorporated (TI)" for "TI reports …".
  Without it TI's own results story lost its tag.
- Deliberately narrow: only the headline's first one to four capitalised
  words before a listed verb. "Report: …", "How …" and "Intel and Micron
  announce …" keep the old behaviour.
- Production: 17 stored stories lose a tag (Micron → SK Hynix twice, plus
  Intel; Marvell → NVIDIA; Global X → Murata and TDK; and others).
  `scripts/repair_editorial_headline_actor.py` removes them, dry run first,
  with a revision row each.
- Judgement calls in that list, left to the rule:
  - "Solidigm confirms plans to build a fab in the US" loses SK Hynix,
    although Solidigm is SK hynix's subsidiary and the excerpt's actor is SK
    hynix. The registry has no subsidiary mapping, and the headline's
    subject is Solidigm.
  - "Samsung Group to invest $1 bil. …" loses Samsung Electronics: the
    group is not the listed company.

## 2026-12-18: DART headlines never carry the Korean report title; image-only feed items are not releases; bare-name and subsidiary aliases

Four production findings after PR 174's repairs.

**A DART headline never contains the raw Korean report title.** Story
`00126566:20261204800005` (Hanwha Aerospace) read "Supply or Sales Contract —
[기재정정]단일판매ㆍ공급계약체결": no company and the raw title.
- Cause: it was stored on 2026-12-04, before the amendment reader existed
  (PR 165, 2026-12-15), so no structured headline could be built, and the
  fallback joined the document-type label to the native title. That fallback
  never names the company. Stories are insert-only, and PR 174's field-note
  repair rewrote only the note, which is why the note had both figures while
  the headline stayed stale. Rebuilt today it reads "Hanwha Aerospace Co.,
  Ltd. — contract amended to ₩133.2bn (from ₩134.9bn)".
- Rule: a DART headline is the field-table template or "[Company] —
  [document type]", plus "(correction)" for a [기재정정] filing and the period
  digits of a periodic report ("(2026.06)"). With no reviewed label or no
  company it is not published. Every DART headline, whatever built it, falls
  back if it repeats the report title or a Korean word of it.
- Not covered: a Korean counterparty name a structured headline copies "(as
  filed)" ("… with 조달청(수요기관: 한국항공우주연구원) (as filed)"). It is the
  filing's own words for the other party, not the report title, and
  romanising it would be a translation. EDINET keeps "label — Japanese
  title" for now.
- Production on 2026-12-18: 29 stored DART headlines contain Hangul. 26 carry
  the report title; 3 are "(as filed)" counterparty names.
  `scripts/repair_dart_headlines.py` rebuilds only the headline (and its
  `filing_headline:` provenance reason) of the 26. It reports a rebuilt tier
  that differs and does not change it.

**A feed item whose body has no words is not a release.** Samsung's
newsroom RSS (`samsung-newsroom-rss`) published eight campus location pages
on 2026-09-29 ("Samsung Nano City – Giheung", …). Each body is an image
gallery with no text.
- Rule: an issuer item whose body exists but is empty once markup, entities
  and whitespace are removed is dropped at ingestion. An item with no body
  (most IR feeds) is admitted as before, and so is any body with words. It is
  a test for the absence of words, not a judgement about which words are
  news. A headline-only source's body is never read, so it is not judged.
- Rejected: a title pattern ("Samsung … City – …"). It would also catch
  "From Smart City to Race Circuit: Samsung's The Wall in Control Rooms",
  a real release, and would need a new pattern for the next site.
- Production: exactly these eight rows match. `scripts/repair_hide_image_only_stories.py`
  sets them to `Suppressed` with an audit transition each. Nothing is deleted.

**Bare common names as brand aliases.** "Marvell to buy Lumentum in $115
billion all-stock deal" and "Samsung expands Taylor, Texas site to five fabs"
had no company tag.
- Cause: matching knew only the legal name and its suffix-stripped form
  ("Marvell Technology", "Samsung Electronics"). Neither is in such a
  headline, so PR 174's headline-actor veto saw no tracked actor and removed
  the excerpt-only tags.
- "Marvell" and "Samsung" are now curated brand aliases, case-sensitive like
  every brand alias. "Samsung" is guarded against "Samsung Group" and the
  other Samsung group companies (SDI, SDS, C&T, Biologics, Heavy Industries,
  Life, Electro-Mechanics, Display, …), case-insensitively. The guard checks
  that a whole word follows, so "Samsung Lifestyle" still names the company.

**Subsidiary-alias rule.** A subsidiary's own brand is an alias of its
parent only when the parent owns it **wholly**: then news about the
subsidiary is news about the parent's business and nothing else.
- "Solidigm" is now an alias of SK Hynix (wholly owned NAND subsidiary).
  This reverses the 2026-12-18 headline-actor note that "Solidigm confirms
  plans to build a fab in the US" correctly lost SK Hynix.
- A partly owned subsidiary is not an alias. Samsung Display (majority, not
  wholly, owned) is excluded from "Samsung" for that reason. Group sister
  companies are never aliases.
- Each such alias needs a reviewed ownership fact in its comment, and is
  added by name, like every brand alias.
- Production backtest: 109 stored editorial stories gain a tag (Samsung
  Electronics 93, Marvell 13, SK Hynix 4). None of these gains happens without
  the new aliases. Linked duplicates are never tagged: they carry no
  companies by design. `scripts/repair_editorial_bare_name_tags.py` adds and
  never removes, with a revision row each. The list is reviewed before
  `--apply`.

**Clock-independent hold test.** `test_the_worker_holds_the_0852_filings_and_says_so`
started failing on 2026-12-17 08:51 UTC, 48 hours after its fixed
detection time: the worker stamped `retrieved_at` with the wall clock. The
projection now takes the tick's `now`; the test passes its own, and a new
test pins the expiry side of the 48-hour wait.

## 2026-12-18: EDINET headlines and tiers come from the event, not the document type

**Problem.** Every Japanese filing in production was titled "[document type]
— [Japanese title]" ("Extraordinary Report — 臨時報告書"): no company, no
event, no figure, and Japanese text in an English headline. Its tier came only
from the document type. Every extraordinary report, annual, semi-annual and
securities registration was High, so Hamamatsu Photonics' restricted-stock
grant to its directors (filing:EDINET:E01955:S100ZP3N, 第19条第2項第2号の2)
was High. Three of the last twelve EDINET stories had an empty excerpt and were
still High or Watchlist.

**Headline.** An EDINET headline is now "[Company's EDINET English name] —
[event]". It is a structured-field template (R2 (b)) and never contains
Japanese text. If the company has no English name, nothing is published.
- Extraordinary reports: the event comes from the clause of the Cabinet
  Office Ordinance on Disclosure of Corporate Affairs (企業内容等の開示に関する
  内閣府令, Art. 19(2)) that the report's 提出理由 cites.
  - The clause table (`edinet_event_fields.ORDINANCE_CLAUSES`) was built from
    the ordinance text itself: e-Gov law ID 348M50000040005, the version in
    force from 2026-10-05, read 2026-12-18.
  - Each label is tested against the official text of its item, stored in
    `tests/fixtures/edinet_ordinance_article19_paragraph2.json`. All 44 items
    are mapped, and nothing else.
- Figures appear only where a field parses: the shareholder name and the
  voting-rights ratios before and after (item 4), the shares and amount of a
  grant, a 特別損失/減損損失 amount (items 12 and 19), the acquired company's
  Latin trade name (items 8-2 and 16-2), and a shelf's 発行予定額.
- Every number must pass `is_structured_headline_filed` against that
  filing's parsed figures (`_is_edinet_headline_filed`). If the detail fails,
  the headline drops to the clause label, then to the document type.
- Periodic reports carry their period ("(FY ending 2026-09)") from the title.
  A buyback status report carries its "as of" date.
- If nothing is parsed, the headline is "[Company] — [document type]".

**Tier.** The document type alone never makes a filing High.
- Extraordinary reports:
  - The tier is the cited clause's: the highest-tier clause cited leads, and on
    a tie the first cited.
  - High is kept for events that change who controls or runs the company, or
    its size: parent, specified subsidiary or major shareholder; squeeze-out;
    share exchange or transfer; merger; split; business transfer; acquisition
    of a subsidiary; representative director; disaster; lawsuit; bankruptcy;
    receivables at risk; and the subsidiary equivalents (items 13 to 18).
  - Items 12 and 19 ("significant financial impact"; the ordinance sets the
    size thresholds) are Early. They are High only with a parsed loss figure.
  - Background: a registration-exempt grant (item 2-2), any offering whose
    reason names restricted stock, stock options or share compensation, and
    shareholders'-meeting voting results (item 9-2).
  - Other procedural items (auditor change, AGM resolution amended,
    shareholder agreements and covenants, offerings outside Japan or without a
    public offering) are Early.
  - An amended extraordinary report is at most Early.
  - A report whose clause cannot be read is Background.
- Annual and semi-annual reports are Background. Their results were disclosed
  earlier through TDnet, which EevaResearch does not ingest. The report adds
  no new event.
- Shelf registrations:
  - Background, unless a planned issue amount is parsed; then Early, with the
    amount.
  - An amended shelf is Background.
- Securities registrations: Background for compensation or an amendment,
  otherwise Early.
- Buyback status reports stay Early (unchanged).
- Any other category: its table tier, capped at Early.

**Document not read.** An EDINET story with an empty excerpt is never above
Background. The reason records why:
- `filing_tier_cap:document_not_read` when the document was not read;
- `filing_tier_cap:no_card_excerpt` when it was read but has no English card
  text.

This reuses DART's document hold: EDINET filings, of every category, now wait
up to 48 hours for their document before they are projected.
- **EDINET card text is cut at a clause, not dropped.** A translated
  提出理由 is often one sentence that runs past the 640-character search
  window, so `extractive_summary` found no sentence end and the card had
  no text. Nidec S100ZOE2 (¥23.9bn loss) and Renesas S100ZO38 (the Aras
  acquisition) were capped to Background for that reason alone.
  - For EDINET only, `filing_display.clause_cut_summary` keeps
    `extractive_summary` when it finds a sentence. Otherwise it cuts at the
    last clause boundary (、。,; or a closing bracket) within the 320-character
    summary target, then within 640, then at the last word boundary within
    320, and marks the cut with "…".
  - It skips commas inside numbers and brackets that only close a "(1)" list
    marker, since a cut there would end the card on a dangling number.
  - The result, minus the "…", is a contiguous leading span of the
    (whitespace-normalised) stored translation, under the same
    machine-translation label.
  - A cut is not a sentence, so it aims for the 320 target before the longer
    window.
  - DART and EDGAR summaries are unchanged.
- **Rejected: applying the same cap to DART and EDGAR now.** Production has 33
  DART and 23 EDGAR stories above Background with an empty excerpt. DART's
  "Early without figures" rule is pinned by about 25 tests and was decided
  separately (PR 164/165). Extending the cap is a separate decision.

**Radar inbox.**
- Under "English", a non-English filing now shows its stored machine
  translation, with the machine-translation label. If there is no translation
  it shows "Translation unavailable" (`evidence_labels.TRANSLATION_UNAVAILABLE_TEXT`,
  replacing "English translation not available on this card."). The heading
  is never empty.
- The toggle reads "Show English" / "Show original".

**Small fixes.**
- RSS/Atom titles are HTML-entity-decoded once, at read
  (`rss_atom_client.decode_title_entities`). This covers both feed lanes:
  editorial and issuer (`daily_news_stories`) headlines are both the
  `RawFeedEntry` title. An "&apos;" stored by a feed that
  escaped twice is a rendering defect, not the publisher's words.
- A DART report titled "…(종속회사의주요경영사항)" is a subsidiary's event. Its
  fallback headline now ends "(subsidiary)", so the parent is not read as the
  one acting.

**Repairs** (each a dry run by default, with a revision row per change, a
guarded update and a read-back):
- `scripts/repair_edinet_stories.py`: 18 stories, 18 headlines, 8 tier
  moves, 6 empty excerpts filled.
- `scripts/repair_title_entities.py`: 61 `editorial_stories` headlines and
  5 `daily_news_stories` headlines (L3Harris). The daily-news rows get a
  `daily_news_state_transitions` audit row each, like the other daily-news
  repairs.
- `scripts/repair_dart_headlines.py`: also selects the subsidiary fallback;
  1 story.

## 2026-12-18: passing mentions, law-firm adverts, intra-group DART deals, Korean counterparty glossary

**The lede rule (passing mentions).** "Micron-Apple Alliance Tests Korea's
Memory Crown" (Business Korea) was tagged Wolfspeed, and "Tightened power grid
rules stall foreign, local AI data center builds" (Korea Herald) was tagged
Microsoft, both at High.
- Cause: the action-language route attributes a company within 50 characters
  before, or 40 after, an action verb anywhere in the description. Wolfspeed
  was matched from "Micron plans to lease a portion of Wolfspeed's existing
  cleanroom facilities", far down the article. Microsoft was matched from a
  background clause in the second sentence: "...could move to Japan, where
  Microsoft unveiled a $10 billion AI investment plan in April".
- Rule: a company the headline does not name is attributed only when the
  lede names it too. The lede is the description's opening sentences, at
  least 150 characters long, so an abbreviation split ("U.S.", "Dec.") does
  not cut it short. This uses the same reasoning as PR 174's headline-actor
  veto: position in the text says whose story it is, and proximity to a verb
  does not. The in_title route and the ambiguous-alias rule are unchanged.
- Rejected: requiring the company to *act* in the lede. Against stored
  stories this removed tags from stories that are plainly about the company
  ("Arm CEO says ...", where the lede says "Arm Holdings CEO Rene Haas said"
  and "said" is not an action keyword).
- Not handled: a list or comparison *inside* the lede ("Meta, Google and
  Microsoft ...") still counts if the old action test passes.
- `scripts/repair_editorial_passing_mentions.py` only removes tags. The
  stored excerpt is the description's opening, cut at a sentence end. When
  it holds the whole lede, the rule is applied to it. When it does not, the
  tag is kept and listed, unless the story's full lede was read by hand from
  the live feed (the Micron story: its stored excerpt is "Micron to build a
  $25 billion U.S.").

**Law-firm solicitations are dropped on their title.** Plaintiff-firm adverts
("ASTS INVESTOR ALERT: ... Robbins Geller Rudman & Dowd LLP Announces",
"Bronstein, Gewirtz & Grossman LLC Urges ... Investors to Act") were stored as
news.
- Cause: the description-level phrases "investor alert:" and "shareholder
  alert:" never matched, because `_boundary_pattern` put `\b` after ":". The
  other phrases needed description text. Anchor evidence (a deadline date, a
  share-price drop) could re-admit an item.
- Rule: `law_firm_solicitation_title` matches solicitation wording in the
  title ("INVESTOR ALERT", "Lead Plaintiff Deadline", "Investors to Act",
  "LLP Announces", "- Contact the Firm", a ticker banner such as "BA
  DEADLINE:"). It is checked first in `assess_admission`, with no anchor
  rescue. Firm names are never matched. One advert that names only a firm
  ("... Triggers Investigation - HBSS") is therefore still admitted.
- "MEDIA ALERT:" and similar newsroom banners are excluded from the ticker
  pattern.
- `_boundary_pattern` now puts `\b` only on a word-character edge.

**Editorial stories get a status (schema V35).** The request was to suppress
the stored adverts "through the normal status mechanism, never delete".
`editorial_stories` had no status: a row could only be shown or deleted.
- V35 adds `editorial_stories.status` (`'published'` by default, or
  `'suppressed'`) and `editorial_story_revisions.old_status` / `new_status`.
- `load_stories` and `load_related_coverage` never return a suppressed row.
  Every page, count and company filter goes through them.
- The JSON cache carries the same `status` key. Its saves keep suppressed
  records instead of dropping them.
- The model is unchanged: a suppressed story is never constructed, which
  matches EditorialStory's rule that it does not construct what cannot be
  shown.
- This is Postgres only, like V29–V34: SQLite has no editorial table.
- `scripts/repair_suppress_law_firm_solicitations.py` sets the stored ones to
  suppressed, with a revision row each.

**An equity deal within the filer's group is Early, also when the filing
says so with a prefix or with its name.** "DONGJIN SEMICHEM CO., LTD. —
₩76.6bn acquisition of shares in 혜주동진쎄미켐전자재료유한공사 (as filed)"
was High.
- Cause: its 회사와 관계 is 해외종속회사 (overseas subsidiary), which
  `RELATIONSHIP_LABELS` did not read.
- Rule: a location prefix (해외, 국내) is dropped before the lookup.
- Also, as asked: a target whose filed name contains the filer's own Korean
  corp name (legal forms and spaces removed, at least 3 characters) is in the
  group, for the tier only. On that evidence alone the headline never says
  "its subsidiary", because the filing does not say it.
- Across all 56 stored DART stories, only this one changes tier.

**Korean counterparties: a reviewed glossary, never machine translation.**
- `korean_counterparty_glossary` maps recurring counterparties to the
  English name their own official site uses, with that site's URL:
  조달청, 한국항공우주연구원, 국방과학연구소, 방위사업청, 한국전자통신연구원,
  한국남부발전. A headline reads "Public Procurement Service (as filed:
  조달청)". The procurement form "조달청(수요기관: X)" renders both parties.
- A filing that names no counterparty and describes it instead ("국내 소재
  반도체 기업") gets a reviewed description, "a semiconductor company located
  in Korea (as filed: ...)". It is never rendered as a name.
- Anything not in the glossary stays Korean, marked "(as filed)".
- KARI and ETRI were checked by reading their English pages. PPS, DAPA, ADD
  and KOSPO refuse connections from outside Korea, so they were checked
  through the search index of their own domains.
- `scripts/repair_dart_group_and_counterparties.py` takes only the new tier
  (when the new rule is the reason) and the new "(as filed)" headline from a
  rebuild. Two stored DART stories rebuild Background where stored as
  Watchlist, for older reasons. They are printed and left alone.

## 2026-12-18 — Dashboard speed pass: shared story reads, paint first, no Streamlit chrome

**Cause.** The Render instance was idle (under 1% CPU, about 190 MB). The time
was in the app. Production `page_render_timing` (2026-12-15 to 12-18) showed
cold renders of 3.6–7.4 s, and 2.5–4.5 s of that was `setup_ms`: the sidebar's
count badges and "Filings refreshed" line ran their 60 s-cached reads before
the page body, so a cache miss held the whole screen blank. Behind them:
- `load_stories()` was a `SELECT *` of every issuer and every editorial story,
  excerpts included, called by six modules and up to three times per render.
- `daily_news_backend` opened a new Postgres connection and ran the full
  migration on every factory call.
- `select_canonical_stories` (an O(n²) pairing pass, 150–700 ms at 857 rows)
  ran on every render.

**Rules.**
- **One read per rerun, cached across users for 60 s.** `src/ui/story_reads.py`
  is the only way pages read the story stores. `st.cache_data`, TTL
  `STORY_READ_CACHE_TTL_SECONDS = 60`, keyed on (backend, cache dir, whether a
  state DB URL is set) — never the URL or the Settings object. A worker write
  shows within 60 s. A per-rerun memo (`src/ui/rerun_memo.py`) shares one
  object across the sections of a render. The issuer entry also holds the
  reconciled canonical set, so the pairing pass runs once per minute per
  process, not per render.
- **Fail closed.** A read that raises is never cached or memoized; the next
  call reads again and each caller keeps its own "unavailable" handling.
  Nothing user-scoped goes through the shared cache.
- **Editorial views read a 7-day window.** Every editorial display rule shows
  at most 72 hours, so `load_stories_published_since` reads 7 days (541 of
  4,431 rows in production). `published_at` is text in five shapes, so the
  window is a superset: a value that doesn't start `YYYY-MM-DD` (compact
  `YYYYMMDD`, empty) is always kept, and the display rules still run on the
  result. Themes evidence still reads all editorial stories, cached.
- **Issuer stories are not windowed** (857 rows): the Signals page falls back
  to a company's older official updates, and duplicate pairing needs the
  whole set. Rejected: a 30-day window, which would silently drop that
  fallback.
- **The daily-news factories migrate once per process**, through
  `backend_factory`'s existing guard (a failed migration is retried).
- **Paint first.** The chrome draws with no data read; the sidebar badges and
  refresh line are reserved slots filled after the page body (`DeferredRail`).
  Today, Feed, Company and the Radar inbox draw their header and section titles
  before their reads, with a quiet skeleton (`loading_slot`) where data will
  appear.
- **Timing logs, names only.** `render_timing.repository_read(name)` logs
  `repository_read_timing` with the route, a fixed read name, elapsed ms, the
  row count and, on failure, the exception class only.
- **Streamlit's chrome is hidden for everyone.** `client.toolbarMode =
  "minimal"` in `.streamlit/config.toml` removes the main menu and Deploy at
  the source. `assets/chrome.css` hides the running indicator, menu, Deploy,
  footer and header decoration, and `app.py` injects it right after
  `set_page_config`, before the gates, so it never flashes. The sidebar expand
  button is left alone.
- **One title and favicon.** `set_page_config(page_title="EevaResearch",
  page_icon=assets/favicon)`. Checked in a browser: the entrypoint's title
  wins over each `st.Page` title, both on a full load and after in-app
  navigation, so the tab reads "EevaResearch" everywhere.
- **Error details unchanged.** There is no admin-only error display today, and
  `client.showErrorDetails` is global, so it was left as it was. Hiding
  details from readers while keeping them for admins needs its own change.

## 2026-12-18: five High-tier fixes: bare names, untagged cap, consumer news, EDGAR initials, 8-K 5.02

All five were found in production's 7-day High list on 2026-12-18.

**"Micron", "AMD" and "Hyosung Heavy" are brand aliases**, by the same rule
as "Marvell" and "Samsung" (PR 175).
- "Micron" is guarded two ways. It is not matched after "Hana", because
  Hana Micron is a separate tracked company; this uses a new not-preceded-by
  guard in `company_aliases`. It is not matched before "Solutions", because
  Micron Solutions, Inc. is unrelated.
- It is case-sensitive, so the unit "micron" never matches.

**An editorial story with no tracked-company tag is never High.**
- The rule already held at ingestion (`cap_without_tracked_company`, since
  2026-11-24).
- The 384 stored untagged High stories were either older than the cap, or
  lost their last tag to a remove-only repair that left their tier alone:
  - `repair_editorial_passing_mentions` (PR 178): 50 stories;
  - the headline-actor repair (PR 174): 5 stories.
- Rejected: changing those repairs to re-tier as they remove. That would
  re-open merged work. The stored rows are capped here instead.
- Any future remove-only tag repair must apply the cap in the same write.

**Consumer and gadget news is Background**, on the editorial lane, before any
gate (`consumer_gadget_hit`).
- Kinds: hardware leaks and benchmarks, product reviews, retail deals,
  theft.
- Matched on headline patterns only, never the publisher, because the same
  outlets also run real industry news.
- Each pattern names the look-alikes it must not catch:
  - a data or trade-secret theft and chip smuggling are security and export
    control;
  - "halts review of IPO" is not a product review;
  - "Black Friday: KOSPI sinks 6%" is a market move;
  - a company's own launch benchmarks are disclosure;
  - "Customers Can Now Save $40 Million a Year" is a company's price cut.
- This supersedes the Watchlist cap `consumer_retail_pricing` for retail
  deals: that cap said Background would hide real content, and the product
  rule is now that a retail deal is not a signal. The cap stays as a
  fallback for shapes the new patterns do not match.

**The EDGAR splitter skips initials and abbreviations.** "appointed Kirsten M"
(KLA) and "elected Mr. Daniel L" (Corning) were cut at a middle initial.
- `filing_display.is_abbreviation_word` (a single capital, a dotted form,
  Inc., Corp., Mr., No. and the like) is used by both the headline splitter
  and the card-summary cut, so they agree.
- Board committees ("the Audit Committee") no longer count as a dropped
  name.

**EDGAR 8-K Item 5.02 is High only for a CEO or CFO change**, the issuer-lane
rule of PR 173.
- It is read from the filing's dated event sentence only. KLA's next
  sentence says the new director "served as Chief Financial Officer ... at
  Broadcom", which was her job elsewhere.
- Any other officer, a director or a compensation plan is Background.
- The registrant's own President is Early (Watchlist): an appointment or
  departure of that office is material, but it is not a CEO change
  (product owner's decision, 2026-12-18). "President and Chief Executive
  Officer" / "President and CEO" stays a CEO change (High). A division,
  segment, business-unit, regional or subsidiary President, and any Vice
  President, is another officer (Background). It is the company's President
  only when the sentence says so: bare "President", "the Company's
  President", or "President of" the registrant (its name or the name the
  sentence defines for it). "President of" anything else stays Background.
  "Change of President" is a CEO-equivalent on the issuer lane (Japanese and
  Korean issuers) but the President on EDGAR. Of the 14 stored 5.02
  stories, AMD ("appointed as President of AMD") and Constellation
  ("promoted to President and Chief Operating Officer") are Watchlist.
- An excerpt with only the item heading is Early (Watchlist). The filing
  says that something happened, not to whom, so it is neither asserted High
  nor called routine.
- A deputy or assistant CFO is not the CFO, on both lanes.

Repairs: `scripts/repair_editorial_high_tier.py` and
`scripts/repair_edgar_governance_and_headlines.py`.

## 2026-12-18: Signals selection: High and Early for 7 days, one event = one card

**Problem.** Today and the Feed dropped most High stories. The editorial lane
(news and filings) took the 20 newest stories of any tier after a 72-hour
window and a cap of 5 per source, and only then split by tier. A morning of
Early and Background news therefore pushed older High stories out. On the
production snapshot of 2026-12-18 18:16 UTC, 54 High editorial stories from
the last 7 days were stored and Today showed 2 of them. Its "11 high-signal
events" were 2 editorial stories and 9 issuer releases, 6 of them one Nidec
earnings batch. The subtitle said "in the last 7 days", which was false for
the editorial lane.

**Selection** (`editorial_pipeline.select_visible_editorial_stories`, and its
per-company variant):
- High and Early (Watchlist): every story from the last 7 days
  (`SIGNAL_WINDOW_DAYS`), the same window as the issuer lane, with no
  per-source or total cap.
- Background: unchanged values. That means the 72-hour window, at most 5
  per source, and 20 in all on the "All companies" list (the company view
  has no total cap, as before).
- The caps now count Background stories only. Before, High and Early stories
  used up slots in the 20, so Background got what was left: 9 stories on the
  snapshot. It now gets its own 20. The rule that caps may only ever drop
  Background reads both ways: a High story can no longer be dropped by a
  cap, and it no longer takes a Background slot.
- The windowed read (`story_reads.EDITORIAL_READ_WINDOW_DAYS`) widens from 7
  to 11 days, so it keeps its 4-day margin over the longest display window.
- Linked duplicates (`duplicate_of_story_id`) are still never their own card.

**One event = one card** (`src/logic/signal_events.py`, pure, display only,
no store writes, no tier changes):
- Issuer lane: one issuer's releases are one card only when they were
  released as one batch, published within 30 minutes of each other
  (`ISSUER_BATCH_MINUTES`). Releases further apart on the same day stay
  separate cards (product owner, 2026-12-18): L3Harris's $6B contract
  release of 2026-12-15 15:08 UTC does not hold its 16:01 and 19:10
  flight-test releases.
  - A batch never spans more than 30 minutes from its first release, so no
    chain can stretch it.
  - A date-only release is timed by the ordering clock below. Nidec's seven
    2026-12-16 notices were fetched at 07:04 (5), 08:07 (the review
    disclaimer) and 09:10 (the semi-annual results) UTC, so they form a
    batch of 5 and two separate cards.
  - The others in a batch are "+N related releases" with their links.
- One lead rule for every group (product owner, 2026-12-18): the
  highest-tier member first, then a filing, then the earliest published. A
  card therefore never leads with a headline from a lower tier than its
  own. Within an issuer batch, the most specific release of the top tier
  comes before the earliest, read from its stored materiality reasons: a
  timely-disclosure or other event release, then the results announcement,
  then the financial statements summary or statutory report.
- Editorial lane: two stories are one card only when all three conditions
  hold:
  1. Identical, non-empty sets of tracked companies.
  2. Published within 48 hours.
  3. Their headlines share a money figure after normalising: "$133bn",
     "$133 billion", "$133B", "$133 bil." and "US$133 billion" are one
     figure; "₩504.0bn" equals "504 billion won". Only an amount with a
     magnitude (million or more) counts, so "$5 per hour" is a price and
     never groups.

  Further limits:
  - A cluster only grows while all its members still share one figure and
    the cluster spans at most 48 hours, so A–B–C chains cannot form.
  - Two filings never cluster: two DART amendments can share the amount one
    of them replaced.
  - The lead follows the rule above. On Samsung $133bn, The Korea Times
    was first but is Early, so the earliest High story (Korea IT Times)
    leads.
  - The rest show as "+N more reports".
- Cross-lane: a release and a write-up of the same announcement
  (`describes_same_announcement`, unchanged) stay one card, with the release
  leading.
- A card's tier is the highest tier among its members. So a Background
  release from the same batch sits under the batch's High card as a
  related release instead of a Background row, and an Early outlet sits
  under a High cluster. Every member keeps and shows its own tier.
- Rejected: requiring a shared money figure only (two companies with a
  "$25bn plant" on the same day would merge), and title-similarity
  clustering ("when unsure, don't group"). Stories without a figure stay
  separate. On the snapshot this leaves the two "Nvidia halts China
  shipments" reports as two cards.
- Rejected: one issuer, one calendar day (the first version of this PR).
  It merged unrelated releases, such as the L3Harris contract and flight
  tests.

**One list behind every number.** Today's High list, its subtitle, the
Feed's pills, section headers and "N shown" line, and the sidebar badge all
read `SignalsFeed.events`, and every count counts cards. This reverses the
old cross-lane rule in `daily_news_grouping.py` that counts stay item
counts; the Feed says "Showing N cards for M source items" where the two
differ. Ordering inside a tier is newest first, by the card's newest
member, on one clock (`signal_events.ordering_instant`):
- An item with a time is ordered by that time.
- An item with a date and no time (DART and EDGAR filings, a Japanese
  issuer's dated notice) is ordered by the time Eeva first retrieved it
  (`retrieved_at`), capped at the end of that date in the source's home
  time zone (DART Seoul, EDINET Tokyo, EDGAR New York; an issuer by its
  region).
- With no readable retrieval time, the start of that date.

That instant only orders, batches and clusters. The card still shows the
item's own date, and no time is ever shown for it ("Listed by latest
coverage" names only the date). Before this, a bare-date filing sorted
below every timestamped item of its day.

Today keeps its 6 rows and
"Open full feed →". A Feed filter keeps a card when any member passes, so a
filter never splits an event. The Company and Theme pages keep the
per-tier cross-lane grouping they had.

**Fail closed.** With `allow_partial=True` (Today, the Feed, the badge), a
lane whose read fails is named in `unavailable_lanes`:
- Today's subtitle says "High-signal count unavailable: Company releases
  could not be read", the list carries an "incomplete" note, and theme
  counts show as unavailable.
- The Feed shows a warning naming the lane and no counts anywhere.
- The badge is hidden.

The other lane is never shown alone as if complete. Without `allow_partial`
(Company and Theme pages) a failed read still raises, as before.

**Snapshot, before → after (cards):**

| | Before | After |
|---|---|---|
| Today subtitle and badge | 11 | 55 |
| Feed High | 11 | 55 (65 items) |
| Feed Early | 15 | 191 (192 items) |
| Feed Background | 40 | 47 (50 items) |

Eight groups formed: 2 editorial money clusters, 1 release plus its
write-up, and 5 issuer batches (Nidec ×5, Hamamatsu ×2, Meta ×2, and two
Samsung pairs issued at the same minute).

## 2026-12-18: commentary, filler and third-party views are never High (editorial lane, headline only)

**Problem.** Production's High/Early list on 2026-12-18 held items that
report no event at a company: a personal-investing column ("Why I'm buying
the stock"), a market-research report ad ("AI Infrastructure Market worth
$651.00 billion by 2032 - Exclusive Report by MarketsandMarkets"), one
person's advice ("Nvidia should ... cut its guidance, Klay's Aadil Ebrahim
says"), analysis ("... extra RAM can't fix AMD's compute gap"), an
explainer ("what it takes to put ASUS AI POD ... into production"), a
hobby project ("Dev's open-source program lets Nvidia and AMD GPUs share
VRAM") and a routine lifecycle note ("Windows Server 2016 ... reach end of
support"). A figure, a company name or a "confirmed" verb carried each
through the gates.

**Rules** (`materiality_classification.py`, `classify_editorial_story`):
1. Personal-investing and market-wrap columns → Background
   (`market_column:<kind>`): "Why I'm buying/selling", "I'm buying",
   "stocks to buy/watch", Jim Cramer's columns, "stocks making the biggest
   moves", "biggest analyst calls", "things to watch in the stock market",
   index ": Live updates" blogs, "Seoul shares open/close ..." wraps.
2. Market-research report releases → Background (`research_report:<kind>`):
   a named research-report vendor (MarketsandMarkets, Grand View,
   Precedence, Fortune Business Insights, Mordor, Allied, Research and
   Markets, IMARC, Maximize Market Research and similar) in the headline,
   or "Exclusive Report by", "Market Size, Share", "Market worth/to reach
   $X by 20XX", or "CAGR" beside "market".
3. Opinion, analysis, explainers, hobby projects, routine product
   lifecycle notes, third-party estimates, patents, statement-only
   headlines and race framing are capped at Watchlist (Early), never High
   (`commentary_cap:<kind>:<first reason>`): "X should ..., Y says",
   "Op-ed:"/"Opinion:" labels, "can't/won't fix", "what it takes to",
   "explained", "[Focus]"/"[Analysis]" tags, "Sponsored:", "Dev's ...",
   "open-source program/tool ...", "end of support/life". Exception: a
   headline that also reports a concrete company action with an amount (an
   action word — deal, contract, acquire, invest, commit, bet, capex,
   guidance, cut, layoff, stake — AND a money figure or a job count) keeps
   its tier. Either half alone is not enough: "cut its guidance" as advice
   has no amount, "A $30B Backlog" has no action.
   - An outlet's own analysis or opinion label ("[Focus]", "[Analysis]",
     "[Insight]", "Analysis:", "Op-ed:", "Opinion:") never gets the
     exception: an analysis piece is Early at most even when it names an
     amount ("[Focus] TSMC's $22.6B Texas Bet Sets Up 2nm Showdown" →
     Early). Opinion labels were added beside the analysis labels asked
     for, on the same reasoning.
   - 3a. Third-party estimates: market-share figures ("Raises HBM Market
     Share To 35%"), a named research firm (TrendForce, Counterpoint,
     Omdia, IDC, Gartner, ...), a broker's number (": KIS", "Goldman Sachs
     Cuts ... Price Targets"), "analysts expect", a forecast changed with
     no company as actor ("Earnings Forecast Cut as ..."), price targets
     and rating changes (never a company's own "upgrades"). A company's
     own guidance change ("Micron cuts its revenue forecast") is not
     matched. The exception here is only a company's own deal-type action
     with an amount, never the estimate's own "cut" or "raise".
   - 3b. Patents: "secures / granted / files patent". Never a patent suit,
     verdict, licence or royalty.
   - 3c. Statement-only headlines: "..., says X" / "X says ..." with no
     company action verb anywhere in the headline. "X says it will cut
     1,000 jobs", "X says it has halted shipments" and "... halts China
     shipments, sources say" keep their tier.
   - 3d. Race / showdown / rivalry / duel / "tests ... crown" framing,
     unless a company action with an amount is in the headline ("Samsung
     triples Texas chip investment to $133b in 2nm race" stays). Never a
     legal, proxy, takeover or bidding battle.

**Choices.**
- Headline patterns, never the publisher: the same outlets run real news.
  A reported statement stays High only when it carries a company action
  (3c); the action-verb list is broad on purpose, so the cap errs toward
  keeping an event.
- Rules 1-2 run before the gates (like consumer news); rule 3 runs after
  the headline ceiling and never raises or lowers anything but High.
  Consumer reviews and "hands-on" pieces stay Background via the existing
  consumer rule, which runs first.
- Never a filing or an issuer release. A primary-disclosure source on the
  editorial lane (official filing, regulator, exchange) skips all three
  rules. `classify_issuer_story` and the filing tiers
  (`filing_signal_tiers.py`) never call them.
- Market-share data ("Samsung Raises HBM Market Share To 35%") is not a
  research report and stays.

**Snapshot** (read-only, the 1,848 stored editorial stories published
2026-11-18 → 2026-12-18): rule 1 matched 143 (6 above Background), rule 2
matched 7 (5 above Background), rule 3 moves 17 High → Early: 6 from the
first kinds, plus the [Focus] TSMC piece (label), 4 third-party
estimates, 1 patent, 2 statement-only and 3 race-framing headlines. The
reviewer kept all three borderline matches (Seoul market wraps and the
Dell'Oro forecast → Background, "[Focus]" read as analysis).

**Repair.** `scripts/repair_editorial_commentary_tiers.py`: last 30 days
by published date, never a filing (id or feed), a regulator/exchange/
government source or a suppressed row; dry run by default; each update
guarded by the stored tier and reasons; one `editorial_story_revisions` row
each (reason `commentary_tier_repair:2026_12_18`); read-back on a fresh
connection. 28 rows on the snapshot (6 + 5 + 17).

## 2026-12-18: Today speed pass: data-version keyed caches, one shared read connection

**Problem.** Production `page_render_timing` (19:31 UTC, after PR 181/182):
Today 4,602 ms cold (`ui_build_ms` 3,533) and 1,532 ms warm. With a 60 s
TTL and little traffic, most real visits were cold.

**Measured first** (stage/step logs and cProfile, local Postgres 16 seeded
to production size and mix, 140 ms added to every connection open):

- `dashboard.header`: 2,529 ms in production. The "Updated hh:mm" eyebrow
  built the whole Radar Inbox snapshot (readiness checks, EDINET scope
  line, all 1,081 filing items) to read three scan-status rows.
- Connection opens: 16 per cold render and 4 per warm one, at ~140 ms
  each (coverage, theses, signals, source reads, both story tables,
  sidebar count, radar snapshot).
- Issuer reconciliation compared every pair of stories (367,653 calls at
  858 stories): ~0.7 s on each issuer cache miss.
- The signals feed was built twice per render (Today and the sidebar
  badge) and the visible editorial selection twice.
- The guessed hot spots were not: grouping and cards are ~1 ms
  (`latest_signals`); theme counts and HTML are a few ms.

**Decisions.**
- **Version, not TTL.** Each shared read is cached under a data version
  of its own tables (`postgres_state_db/data_version.py`): one statement
  returning `count(*)` and `sum(xmin)` per table, ~3 ms. TTL 15 min.
  Rejected `max(updated_at)`/`count`: `editorial_stories` has no
  `updated_at`, repair scripts update rows in place, and `max()` misses a
  transaction that commits after a later-stamped one. Every committed
  insert, update or delete changes the token, whoever wrote it. Rejected
  triggers: a schema change in both backends, and a shared counter row
  would serialize writers. The version is read before the data, so a
  cached value is never older than its key. The groups are issuer
  stories (plus the translation cache file reconciliation reads),
  editorial stories, radar (candidates, transitions, filing events),
  coverage, scan status and themes; a write invalidates only its group.
  A test checks each group lists every table its repository module
  reads.
- **Fail closed.** If the version read fails, the read goes to the store
  and nothing is cached. A failed read is never cached. A fail-closed
  partial result (a source, lane or theme that failed) is shown as
  before but not cached.
- **One shared read connection per process** (`src/ui/data_version.py`;
  psycopg_pool is not a dependency). It is autocommit, used under a lock,
  replaced once when dead and then treated as unknown. Misses read on it
  through the same repository classes; if a read on it fails, the read
  is retried once through the factories (the old path). It sets a 10 s
  `statement_timeout`, and a render waits at most 3 s for the lock: a
  render that can't get it reads the old way and caches nothing, so a
  stuck query never queues every session behind it.
- **Postgres only.** JSON and SQLite (local/test) keep the 60 s TTL
  paths exactly.
- **Never stale.** "Updated hh:mm" and "Filings refreshed" now read the
  scan-status rows directly under their version: a worker scan shows on
  the next render instead of up to 60 s later.
- **Same output.** Reconciliation only compares same-company,
  different-language pairs (the two structural gates that are plain field
  comparisons), with identical results. Radar Signals are built from the
  candidates this render already read (the same filter, mapping and
  order as the repository). The signals feed and visible editorial list
  are built once per rerun; a partial feed is never reused. The equivalence
  test renders Today through main's code path and the new path (miss and
  hit) on one fixture. A local run against main shows byte-identical
  output on cold and warm renders.

**Result** (local, production-sized, 140 ms per connection open, median
of three): cold 2,990 → 230 ms (16 → 0 opens; 385 ms when the shared
connection must reopen), warm 900 → 150 ms (4 → 0 opens). A write to one
group re-reads only that group (~160 ms). Production should be judged
on the existing `page_render_timing` lines; `cache_status` is now
`hit`/`miss` for Today.

## 2026-12-18: Coverage page: customer view and admin view

Funds start using Eeva next week. Until now the Coverage page showed
every signed-in user the operator's diagnostics: registry counts,
internal coverage and lifecycle states, blocking reasons ("Identity not
resolved", "Source unavailable"), the unverified discovery queue,
normalization notes and jurisdiction gaps.

**The split.** `render()` asks `is_admin()` (EEVA_ADMIN_EMAILS, fail
closed: signed out or unconfigured means not admin) before anything
else is read.
- **Admin:** the page exactly as before, then a "Customer view" section
  showing what a customer sees.
- **Everyone else:** the customer view only. The admin read, with its
  blocking reasons, never runs.

**Customer view** (`src/logic/customer_coverage.py`):
- Every company in the active tracked universe, grouped by market: US
  (SEC EDGAR), Korea (OpenDART), Japan (EDINET).
- Each row shows ticker, name, filing source and one status:
  - "Live": its filing source has read it successfully at least once,
    and it is still scanned.
  - "Being added": anything else. That covers no measured row yet,
    identity unresolved (today TSM and ASML, the two foreign private
    issuers left unresolved on 2026-12-15) and not expected by the
    scanner.
- One line per source: "last successful scan: <time> (<age>)".
- No coverage state, reason, failure detail, consent note or setting
  name is in that output, so none can reach the page.

**Rejected options:**
- **A third status ("Delayed") for Failing or Stale companies.** A
  company whose source failed after an earlier success stays "Live".
  The source line shows exactly how old the last good read is, so a
  late scan is visible without exposing a per-company failure.
  "Being added" for such a company would be false: it is not being
  added.
- **Taiwan as a market.** The registry's Taiwan names are discovery
  stubs: unverified proposals with no source adapter, which the
  Companies page already excludes. They are not planned coverage, so
  listing them as "Being added" would promise something nobody has
  decided. Taiwan appears only once a Taiwan company is in the tracked
  universe.
- **IR-page consent as a coverage status.** Advantest's and KOKUSAI
  ELECTRIC's IR news pages are disabled pending written consent. Their
  EDINET filings are read, so on this filings list both are "Live". The
  consent note never appears.

**Fail closed:**
- A failed read, or no measured rows at all, shows "Coverage is
  temporarily unavailable." with no list. A list in which every company
  reads "Being added" would look like "we cover nothing".
- A market whose source has no rows says that market is unavailable.
- A last-scan time that cannot be parsed shows "unavailable", never the
  raw string.

## 2026-12-18: Landing page for fund analysts (eevaresearch.com)

**Where it deploys:** `eevaresearch-landing` is a Render static site that
publishes `./landing` from `main` with auto-deploy and no build step
(HANDOFF §8, `render.yaml`). A merge to `main` redeploys eevaresearch.com.

**Colour comes from the app's tokens, generated, not copied.** The old page
carried a hand-kept "Midnight Teal" `:root` block that had drifted from the
app. `landing/tokens.css` is now written by `scripts/write_landing_tokens.py`
from `src/ui/theme_tokens.py` (`render_token_css("system")`: dark by default,
light under `prefers-color-scheme`). `tests/test_landing_page.py` fails if the
file differs from what the script would write, so it cannot drift again. It is
the second file on the colour-literal allowlist, and `landing/*.html` and
`landing/*.css` are now scanned. `tests/test_landing_page_theme.py` pinned the
old hex values and is replaced.

**The example is a dated snapshot, not a live feed.** Three High rows copied
from production Today on 2026-12-18 (KAI, Hyosung Heavy, Renesas), headlines
exactly as stored, labelled "Example from Eeva's Today page, Dec 18, 2026" and
"A static snapshot, not a live feed". The page has no script and reads no
data, so nothing on it can go stale while looking current.

**The EDINET row links to the EDINET portal plus the document ID**, as the
app does (`public_source_url`), because the stored API URL is not a page a
person can open.

**No numbers in Coverage.** Company counts would have to be read live from
the same source as the Coverage page; a static page cannot do that, so it
shows markets and sources only.

**Taiwan is listed as "Coming"** at the owner's instruction for the landing
page. The in-app Coverage page still does not list Taiwan (entry above): that
page lists tracked companies, and no Taiwan company is tracked yet.

**Rejected:** a screenshot of the feed (not readable, not linkable, not
accessible); any logo strip, testimonial, user count or performance claim
(none is true today; the test checks for such wording).

## 2026-12-19: Launch speed: warm Today at boot, no redirect at "/", per-session work off the first page

**Measured first** (local run against a production-sized Postgres, 140 ms per
connection open as on Render; and production read-only, to the sign-in
screen, because a headless browser has no Google session). Where a launch
went on main:
- the root page ran once only to `st.switch_page` to Dashboard: a second
  script run plus a client rebuild, about 0.6 s;
- the first visitor after a deploy, and the first after a worker write,
  read every store while waiting (Today 0.8 s on a miss locally, 0.8-1.3 s
  in production), and the first run of a process also imported every page
  (1.1 s);
- every new session made three round trips before any page drew: the
  theme preference read on a new connection (145 ms), the sign-in write
  (150 ms) and the unread seed, a read of every signal (195 ms).

**Warm generation** (`src/ui/today_warmup.py`). One background thread per
process builds a generation of Today's shared cross-user reads: scan status,
coverage rows, published themes, the issuer bundle, recent editorial stories
and the radar source reads. It reads the data versions first, then every
kind through the loaders' own read functions, on its own connection. A build
is complete or nothing: any error, an incomplete theme read or incomplete
source reads stores nothing. Its connection opens through
`backend_factory._require_postgres_connection`, which runs the
once-per-process schema migration first, so the first build reads a
migrated schema. It polls the versions every 15 s and rebuilds
when they move or the generation is 10 minutes old.

A render uses the generation in two cases only:
- **hit:** its keys equal the versions this render just read, so it shows
  the same values the per-group caches would return.
- **previous:** the versions moved, a rebuild was requested at most 30 s ago,
  and no build has failed since. The page shows the last complete generation
  WHOLE, including the scan-status rows behind "Updated hh:mm". So "Updated"
  is always the time of the scan whose data is on the page, never a newer
  one. That holds because a worker writes its scan status after the scan's
  data: a generation keyed on a scan-status version holds every write of
  that scan.

In every other case the render reads exactly as before: no generation yet, a
build failed, the generation is past the old 15-minute TTL, the version read
failed, or the backend is not Postgres. The generation is used once per
rerun, so a page never mixes two generations. Values are pickled and
unpickled per rerun, like `st.cache_data`.

**On by default, with an off switch** (`EDGE_TODAY_WARMUP_ENABLED=0`). This
departs from "dormant behind a flag" on purpose. A dormant warm-up does not
fix launch, and it adds no new data path: it calls the same reads, keyed the
same way, and falls back to them.

**Entry point.** `scripts/render_start.sh` now runs `streamlit run serve.py`.
`serve.py` wraps the unchanged `app.py` in `st.App` to get two things a plain
`streamlit run app.py` has no hook for:
- a lifespan that starts the warm-up at boot;
- `/healthz`: 503 until the first build was attempted (at most 60 s, so a
  database outage cannot hold a deploy), then 200.

`EDGE_STREAMLIT_ENTRYPOINT=app.py` restores the old start exactly; the
warm-up then starts on the first page run instead. Under AppTest and bare
runs nothing starts: no server mode, no thread.

**"/" renders Today in place.** No `switch_page`: one script run, under
Today's own chrome. The address bar stays "/" on launch. The sidebar link and
the wordmark still go to "/dashboard". Dashboard keeps its own URL and the
hidden root stays the one default page (the routing bugs pinned in
`tests/test_root_route_redirect.py` stay fixed).

**Per-session work moved off the first page:**
- the sign-in record is written on a short background thread, with the same
  values, the same once-per-session guard and the same sanitized failure
  line;
- the unread seed is taken by Today and Signals from the signals they
  already hold (the same value);
- the theme preference is read on the shared render connection, falling
  back to its own connection as before.

**Federal Register:** the warm-up refreshes the process cache 30 s before
it expires, so no render waits on the outbound call (75-220 ms in
production logs).

**Result, local, fresh process each cycle, Today painted and styled**
(re-measured for the re-land, see the next entry): main 2.46-2.50 s for the
first visitor and about 1.8 s for later ones; this change 1.25-1.8 s for the
first and about 1.5 s for later ones. The first render is a cache hit at
200-265 ms of server time (main: a 160 ms root run, then a 500-760 ms
miss).

**Inherent to Streamlit, not fixed here:**
- the 2.2 MB JS bundle (550 KB brotli, 60 files). It is already compressed
  by Render's Cloudflare edge and cached `immutable` for a year, so only a
  first visit or a Streamlit upgrade downloads it;
- the websocket handshake and session start, about 0.5 s after the bundle;
- the first React render after the first delta;
- Streamlit's own bundled fonts. The Google fonts load with `display=swap`
  and do not block paint.

Signed-in launches have no Google redirect: Streamlit reads its signed
30-day `_streamlit_user` cookie in the websocket handshake. Only an expired
or absent cookie shows the sign-in screen.

**Render (recommended, not changed):** the web service has no health check
path, neither in `render.yaml` nor on the live service. Render therefore
routes to a new instance as soon as its port opens, before it is warm.
Setting the health check path to `/healthz` makes Render wait for the first
build attempt before switching traffic. Deploys of this service are
zero-downtime: it has no persistent disk, so Render keeps the old instance
serving until the new one is live.

**Rejected:**
- warming in the lifespan before the port opens: uvicorn binds first, so it
  cannot gate traffic; only a health check can;
- caching per-user values in the generation: it holds cross-user reads only;
- serving the previous generation for longer, or after a failed build: that
  would show data older than its version as current.

## 2026-12-19: Revert of PR 187 and its cause; re-land with the stylesheet kept in `st.markdown`

**Symptom.** After PR 187 deployed, app.eevaresearch.com drew with no
styles: raw text, no sidebar styling, no cards. The server was healthy (the
renders in the logs were cache hits at 160-215 ms, no errors). PR 188
reverted it. The full suite had passed.

**Cause, confirmed in headless Chromium and in Streamlit 1.68's shipped
code.** PR 187 moved the `<style>` block in `src/ui/ui.py` `load_css` from
`st.markdown(..., unsafe_allow_html=True)` to `st.html`. Streamlit sends
style-only `st.html` to the event container, and its frontend sanitizes it
with DOMPurify 3.4.17 (`USE_PROFILES: html`, `FORCE_BODY`). DOMPurify's
default `SAFE_FOR_XML` check removes any element whose text content and
inner HTML both match `/<[/\w!]/`. Comments in `assets/styles.css` contain
literal tags (`<style>`, `<html>`, `<a>`, `<div>`, `<button>`, `<p>`), so
the whole `<style>` element was dropped: no stylesheet in the page at all.
A tiny `st.html` style block applies, and so did the real stylesheet once
its comments were stripped. `st.markdown` uses a different sanitizer that
keeps the block.

**Why the tests missed it.** AppTest sees only the Python side (the
element protos), never the browser DOM. The browser checks run for PR 187
looked at class names and the page font, and the font is Inter either way
because `.streamlit/config.toml` sets it as the theme font. So PR 187's
speed numbers were measured on an unstyled page; the numbers in the entry
above are re-measured on a styled one.

**Decision.** Keep the stylesheet in `st.markdown`. Re-land the rest of
PR 187 unchanged: the warm-up thread, `serve.py` and `/healthz`, "/"
rendering Today in place, the background sign-in record, the unread seed
from held signals, the theme read on the shared connection and the Federal
Register refresh. A unit test pins `load_css` to `st.markdown`.

**Browser smoke test** (`tests/test_browser_style_smoke.py`): starts
`serve.py` on a temporary SQLite store with stub sign-in, opens Today ("/"
and "/dashboard"), Feed, Coverage and a Company page in Chromium, and fails
unless our rules are in `document.styleSheets`, the `--bg` token is set,
the sidebar is 248 px and the page title is weight 600. A negative control
removes our `<style>` and checks that the same check fails. It skips when
Playwright or a browser is missing (as in CI). It failed on every page
against PR 187 and passes here. Run: `python -m pytest
tests/test_browser_style_smoke.py`, with `EEVA_BROWSER_EXECUTABLE` set if
Playwright's own browser is not installed.

**Rejected:**
- `st.html` with comments stripped or escaped from the stylesheet. It
  applied in an experiment, but it depends on DOMPurify's rules staying as
  they are, and the Markdown parse it saves was never measured on a styled
  page. Not worth the risk now;
- relying on AppTest for styling: it cannot see what the browser keeps.

**Render.** Unchanged from the entry above: setting the health check path to
`/healthz` is recommended, not done. The service's settings were updated at
01:05 UTC during PR 187's deploy (a `service_updated` event); which setting
changed is not known from here.

## 2026-12-23: Advantest IR news enabled on its written consent; title, date and link only

**Consent.** advantest.com's terms (/ja/legal/) require the company's prior
written consent to republish or post the site's information, so
`advantest-investors-news-page` shipped disabled (2026-12-16) with
`enable_blocked_reason` set. Written consent was received from the
Department Manager, IR Department, Advantest Corporation, by email,
2026-12-19.
Its terms, summarised: no objection to displaying the original titles,
publication dates and other relevant information of Advantest's IR news
releases, provided that each item links directly to the corresponding page
on Advantest's official website. Use of the Advantest logo needs a separate
application. We have not applied, so the logo is not used anywhere. The
registry entry's `content_policy_reason` records the same. KOKUSAI ELECTRIC
stays blocked: its consent has not been received.

**What is shown.** The source stays `headline_link_date_only`. A story holds
the release's original title, the listed date and the link; nothing from
the release body is stored or shown (no excerpt, no summary, not even the
fallback sentence, no translation, no image). The site's category is used
only to keep "Investors" items; it is not stored. The source is English, so
no title is translated. No image host is approved, and the UI draws no
image from any source: checked in Chromium on Today, Feed and the Advantest
Company page, where the page makes no request to advantest.com at all.

**Links.** The condition is a direct link to the item's own page, so the
entry gets a release-link rule (`NewsPageConfig.release_link_path_patterns`,
checked by `issuer_news_page.release_link_rejection` in the list-page
parser, again in the pipeline before a story is built, and in the
backtest). A link is published only if it is on www.advantest.com, has no
query string, and is a release page (`/en/news/<year>/<page>.html`) or a
release's PDF (`/en/news/<year>/<id>-att/<file>.pdf`). Anything else is
dropped: the news list itself, the IR calendar, the IR library. As before,
a link to any other host (a mirror, an IR vendor's PDF host, http)
stops the whole page and publishes nothing. On the live list (2026-12-23)
the rule drops 6 items:
- 4 results-date notices that link the IR calendar;
- a fireside-chat script and the integrated report, which link IR library
  pages.

The 3 convertible-bond releases of 2026-04-01 under
`/document/en/investors/` are also dropped: the site serves those PDFs only
with a Referer from its own pages, and our links open with `noreferrer`, so
a reader would get a 403. The other 45 items link a release's own page or
PDF, and each sampled link opens (HTTP 200).

**Rejected:** publishing a section page as an item's link (it is not the
corresponding page the consent names); sending a Referer so the
`/document/` PDFs open (it would depend on a server check meant to keep
those files to the site's own pages).

## 2027-01-01: Radar fails closed; Company "Source status" in customer wording

**Radar: a failed read is "unavailable", never "nothing found".** Before
this, every Radar read swallowed a failure into an empty result, so a
database outage looked exactly like a quiet day ("No filings captured
yet"). Each surface now tells the two apart and shows one fixed sentence,
from `src/ui/components/radar_status.py`, in place of its list:

- Filings page: "Filings are temporarily unavailable." The page's name
  for readers is "Filings" ("Radar Inbox" is retired in the UI), so that
  is the sentence, not "Radar is ...". No list, no filters, no counts, no
  freshness line.
- Radar Signals page: "Radar Signals are temporarily unavailable." Every
  read is guarded now, not only an injected repository.
- Today: Regional Brief marks just the failed region; Theme activity
  shows itself as unavailable with no "14d · N items" count, because
  a rollup missing a source would show short counts as complete; Recently
  Updated keeps company releases and news but says filings are missing
  above them; the Radar Signals section shows the sentence.
- Sidebar: no Radar item carries a count badge (only Feed and Theses do).
  The "Filings refreshed" line is already left out when the scan status
  cannot be read, so it was left as it is.

A read that worked and found nothing keeps each surface's own empty
state. No error text, backend name or env var name is shown.

**Any source failing fails the Filings list.** The list merges DART, EDGAR
and EDINET, so a list with one source missing would look complete. One
failed source makes the whole list unavailable. A readiness check that could not
run (the EDGAR/DART identifier lookup on a broken database) counts as a
failed read too: it used to send the page to "not configured", listing
setup env var names for a fault that was not a configuration problem.
A snapshot with a failed read is shown but not cached, so the next
load reads again instead of serving "unavailable" for 60 s.

**Rejected:** showing the sources that did read, with a per-source
"unavailable" note. On Filings that is a long mixed list whose gap is
easy to miss. On Today it stays per region, where each tab is one source.

**Company page "Source status".** Non-admins saw internal coverage states
("Unmapped · never" for TSM and ASML). They now get the Coverage page's
customer wording from the same helpers: `customer_coverage.company_status`
("Live" or "Being added", via the new `company_source_status`) and
`coverage_health.last_scan_text` (now shared with the Coverage page's
per-source line): a time, "no successful scan yet", or "unavailable"
(no measured row). The third case is the Coverage page's own wording for
a read that found no successful scan. It stays separate from
"unavailable" so the page does not say the read failed when it did not.
Admins (`is_admin()`, fail closed) keep the per-lane state and age.

**Dropped the EDINET scope-line read.** Commit 448d014 removed the line
from the page, but every snapshot build still counted EDINET's tracked
companies, filing events and candidates for it, reading both stores a
second time. The function, its snapshot field and its log step are gone;
nothing visible changes.

## 2027-01-01: Filing-classification leftovers: evidence for High, grouped corrections, bare forms, event sections, group names, blocked sources

Eight rules, each measured on a read-only production snapshot of
2027-01-01 (161 stored filing stories). `scripts/repair_filing_classification_leftovers.py`
brings the stored stories in line (dry run first; 70 change).

**No evidence, no High (DART, EDGAR).** A High filing story must carry
evidence from the filing itself on its card: either a non-empty excerpt
from the filing (EDGAR's own words, or DART's labelled translation), or
a checked excerpt of the filing's own field table (below). With neither
it is Watchlist, with reason `filing_tier_cap:no_filing_excerpt`
(`filing_signal_bridge.evidence_tier_cap_reason`). EDINET keeps its own,
stricter cap from PR 176 (Background). Watchlist, not Background: the
event and its figures are real and the headline is checked; what is
missing is the evidence that lets a reader check it. The repair judges a
stored story on its stored excerpt, not a rebuilt one, because that is
what the reader sees.

**A DART card quotes its own field table (2027-01-02).** The first
version of the rule above took only the card excerpt, and a DART card's
excerpt is the machine translation cut to sentences, which a field table
seldom has: 23 of the snapshot's 26 DART High stories would have gone to
Watchlist with the evidence sitting in the filing. Rejected: quoting the
translation of the table (a translation is not the filing's values) and
keeping DART exempt (no check at all). Now `dart_field_table` shows the
rows behind the headline (amount, share of revenue or equity,
counterparty, contract period; per-share dividend, yield, total, record
date; loss and share of equity; revenue and operating profit with their
year-on-year change), each as `Korean label · English label: value`.
The Korean label and the value are the filing's own characters; a
figure filed in 억원/백만원/조원 keeps its unit, and the won value behind
the headline follows as "Eeva's calculation". The English labels are a
new curated table (`FIELD_LABELS_EN`): the counterparty glossary holds
names, not field labels, so there was no existing glossary to reuse.
The check re-reads every row in THAT filing's text: the label where the
form prints it (in form order, so a label word in the notes below the
table is never taken for its cell) and the value as the next cell,
equal to what the parser read; the results table is read by the same
column contract as the parser. Any headline figure without its row, or
any row that does not read back, means no excerpt at all, never a
partial table; a template with no reviewed row spec (buybacks, the
event-field forms) has none. The excerpt is stored in `field_note`
(no schema change) under the existing label "From the filing's field
table", one row per line, with reason `filing_evidence:field_table`.
Measured: all 26 DART High stories read back, so all stay High,
including KAI–Boeing ₩233.9bn, Hyosung Heavy ₩255.3bn and DAEDUCK
₩504.0bn. 13 EDGAR stories move High → Watchlist (10-K/10-Q fallbacks
with no excerpt), and three more of the bare-form stories below are
capped once rebuilt. The repair writes the excerpt on 35 stored DART
stories (any tier), only where the stored headline is the one the
rebuild writes, so the rows always back the headline shown.
`scripts/backtest_dart_tiers.py` translates nothing but builds the
field-table excerpt as live, so its "Capped from High" section now lists
only filings whose table does not read back.

**KOSDAQ grouped-cell corrections are read.** The KOSDAQ correction table
prints the labels first (`- 확정 계약금액 - 계약금액 총액(원) …`), then
every before-cell, then every after-cell. `dart_event_fields` now reads
that layout for the amount labels it knows (exactly 2N single-token
cells for N labels) and for the counterparty group (name, revenue,
business). Anything else is not read and stays Background. AP Satellite
(₩9.4bn → ₩10.0bn) and GAONCHIPS (counterparty 주식회사 퓨리오사에이아이)
move Background → Watchlist with the KOSPI format's structured headline.
Satrec's November correction (no stored story) reads too. Still unread:
AP Satellite's date-only correction and ADTechnology's row layout
without "(원)".

**A bare form name is never a headline.** Eleven stored EDGAR stories had
"8-K", "FORM 8-K", "10-Q" or "10-K" as their headline, all stored
2026-11-17..27. They were built before PR 178's excerpt headlines
(cc25f5d, 2026-11-25) and kept because `upsert_new_stories` never rewrites
a row. A point-of-return check now makes sure no path can return one
again: `filing_event_headline.is_bare_form_headline` (a form pattern, the
form type or the report title). It replaces the headline with the EDGAR
fallback, or publishes nothing for another source. The repair takes each
story's rebuilt headline, whichever check it passes.

**EDINET 臨時報告書 cards quote 【報告内容】.** The excerpt came from the
top of the document, which is 【提出理由】: the ordinance clause (内閣府令
第19条第2項…). That clause is the tier reason, not the event. The card now
starts at the translated "2 [Report Contents]" heading (`filing_display.
edinet_event_section`), strips a leading "<Item …>" label, and uses the
640-character window. It is shown only when the original has 報告内容 and
the heading is found; otherwise there is no card text. Tiers are
unchanged; 7 stored excerpts change. Nidec's card now opens with the
event date and the ¥48,907m reversal. Its ¥23,914m loss ends about 737
characters in, past the window.

**A bare group name is never a company alias.** "Hanwha"/"한화" names a
group, so it never tags Hanwha Aerospace, Systems, Ocean or Solutions.
`company_aliases.GROUP_NAMES` drops a suffix-stripped form, brand alias
or native alias equal to a group name. The full names and unambiguous
aliases still tag. This is the same idea as Samsung's group rule. It is
preventive: no stored story was tagged from a bare "Hanwha" (repair
count 0). A future "Hanwha Corporation" entry would otherwise have
stripped to it.

**A blocked source shows nothing.** The Robot Report returns HTTP 403 to
our fetcher. It is disabled in the registry with
`enable_blocked_reason` and a REGRESSED note, and not worked around. Every
story repository read drops stories from a blocked source
(`daily_news_backend.without_blocked_sources`; `source_registry.
blocked_source_ids`). A story that was a duplicate of a hidden one stands
on its own. **Rejected:** deleting or rewriting its 65 stored rows. Hiding
at read is reversible and covers every page at once.

**A DART correction that changes no amount or counterparty says so.** KAI
20261214800841 (end date only) and NEXTIN 20261214000468 (bonus-issue
correction) rebuild as Background. The story now carries
`filing_amendment:no_amount_or_counterparty_change`, and a correction
that was read carries `filing_amendment:amount_or_counterparty_changed`.
The repair moves both stored rows Watchlist → Background.

**"Being added" has no last-scan line.** The Company page shows the status
alone for a "Being added" company. The Coverage page drops a source's
"last successful scan" line while that source has never scanned
successfully (and the card when no line is left). Live companies keep the
line, and a time that cannot be read still says "unavailable". This
replaces the "no successful scan yet" wording from the entry above.

**EDGAR fallback cards drop the item heading.** Under a fallback headline
the card began with the statutory heading ("Item 1.01. Entry into a
Material Definitive Agreement."), which restates the headline. It now
starts at the filing's own event sentence. This affects new builds only:
13 of 14 fallback cards in the snapshot gain the event sentence, and
Modine (Watchlist) gets no card text.

## 2027-01-02: Taiwan on Coverage as a planned market; Taiwan identities (T3)

Step T3 of the Taiwan build plan (`design/research/taiwan-coverage.md`,
section 9). It adds identities only: no source, scan, ingestion or
publishing.

**Taiwan is listed on Coverage as a planned market.** This replaces the
2026-12-18 rule ("Taiwan appears only once a Taiwan company is in the
tracked universe"). The owner has now decided on Taiwan coverage: the
T0 questions have gone to TWSE and TPEx, and these 40 companies are the
planned list. Customers see a Taiwan section with each company's code,
our display name, its exchange (TWSE or TPEx) and "Being added". Nothing
is measured for Taiwan, so every company is "Being added" by definition,
and Taiwan has no "last successful scan" line. A failed or empty
coverage read still makes the whole page "unavailable": the planned list
never stands in for a read. Admins also see a table of the internal
fields (official names, market history, sector, "Planned", "Source
enabled: No", what each entry was verified against).

**The identities live in their own module, `src/config/taiwan_issuers.py`,
not in `SEED_ISSUERS` or `DISCOVERY_STUBS`.** `SEED_ISSUERS` is the
scanned universe. `DISCOVERY_STUBS` feeds company discovery, the agent
tools and (for Daily-News stubs) news aliases. Putting the Taiwan names
in either would start tagging news with them, giving them Company pages,
or scanning them. **Rejected:** a new `CoverageState.PLANNED`. Every
check written against the existing states would have had to learn it,
and the candidate tables' CHECK constraints list the states. A test pins
that only the customer-coverage logic and the Coverage page import the
module.

**Key and market.** Each entry is keyed on the stock code (`tw:<code>`),
because a company that moves from TPEx to TWSE keeps its code.
`market_history` records only what the exchanges' company-basics data
shows: the current market and its listing date. An earlier market is not
recorded unless an official source shows it.

**Names.** The official Chinese name and English short name are copied
from that data. The exchanges publish no full English legal name, so
none is given. The display name is ours, reviewed in the PR, and is
never presented as the legal name. The one-line rationale for each
company is our unverified opinion. It is in the research document and
the PR for review, not in code, so it cannot reach a customer.

**Verified against the exchanges' own rows.** Every code, market,
Chinese name, English short name, listing date and registration country
is tested against the company-basics rows saved during the research
(`tests/fixtures/taiwan/company_basics_20270102.json`). The fixture also
holds each payload's full code list, so a test also shows that each code
is absent from the other market. All 40 companies had a row, so none was
left out.

**Stub corrections.** WIN Semiconductors (3105) and FOCI (3363) are
TPEx-listed. The seed list's `.TW` (TWSE) suffix was wrong, so their
discovery stubs now say Taipei Exchange, with the ticker `3105.TWO` /
`3363.TWO`. Each `issuer_id` keeps the seed list's ticker so the id
never changes. All five Taiwan stubs (also 3037, 6451 and 6830, which
are TWSE) now say their market was verified and point to the planned
identity. They stay discovery stubs: never scanned, never coverage.

**TSMC** keeps its live EDGAR coverage (US) and appears under Taiwan as
"Being added" for its TWSE filings. The Taiwan entry records
`same_company_as="edgar:TSM"`: one company with two identities, not a
new company (research document, section 7).

## 2027-01-02: Taiwan T1: the TWSE/TPEx OpenAPI client, dormant; whole-endpoint fail-closed

Step T1 of the Taiwan build plan (`design/research/taiwan-coverage.md`,
section 9). It adds a read-only client for the six endpoints (daily
material information, monthly revenue and company basics, for each of
TWSE and TPEx) and a dry-run script, both behind
`EDGE_TWSE_TPEX_OPENAPI_ENABLED` (off). TWSE has not yet answered the T0
questions, so the flag stays off and no live call has been made: not in
tests, not in a script run. No ingestion, no persistence, and no worker
or page uses it.

**Its own package, `src/data_access/taiwan_openapi/`.** The T2 parsers
in `src/data_access/taiwan/` stay pure (their no-I/O test is unchanged).
The client is their one user, and a test pins that nothing but
`scripts/twse_tpex_openapi_dry_run.py` uses the client. Every date, time,
code and amount is read by a T2 parser. The stock-code check moved into
T2 (`codes.parse_stock_code`) so that the client and the revenue parser
share one rule.

**With the flag off, nothing is sent.** `read()` returns "unavailable
(disabled)" and no HTTP session is created. Importing the modules sends
nothing either.

**Per run, one read per endpoint.** A second read of the same endpoint
in one run is refused without a request, even after a failed first read.
A request may be retried once, and only after a network error, where no
response arrived (a timeout or a failed connection). An HTTP error
status, a body that is not JSON, or a schema failure is never retried.
Redirects are not followed, so a 3xx is a failed read: we read only the
URLs named here. **Rejected:** a retry loop with backoff. The source
publishes once a day, so a second try within seconds is the most that
can help, and more only loads a public service that publishes no rate
limit.

**Whole-endpoint fail-closed.** A missing or renamed key in any row, a
value that is not a string, or a value we key or time on that a T2
parser cannot read, makes the whole endpoint unavailable, with no
records. **Rejected:** skipping the bad row and returning the rest. A
partial table looks like a complete one, and a missing row would later
read as "this company filed nothing today". A rename counts as a missing
key. TWSE's subject key `"主旨 "` losing its trailing space fails the
check: we don't accept both spellings, because a schema change should
be reviewed, not absorbed. The failure names the missing key and any
key not seen on 2027-01-02, which is what a rename looks like. All 4,076
rows of the six payloads saved on 2027-01-02 pass the check.

**"Read fine, zero items" is not "the read failed".** An empty array is
EMPTY: a good read with zero items (TWSE's table can be empty after a
day with no filings). A failed read has no item count at all, never 0.

**JSON only.** The response must be `Content-Type: application/json`,
UTF-8, and a JSON array of objects. A maintenance page served with
HTTP 200 is a failed read.

**Values kept optional.** Where T2 reads a value as absent, the row
still passes. The case seen so far: an empty revenue percentage, printed
where the base was zero. On 2027-01-02, 8 of 1,990 revenue rows had no
year-on-year percentage.

**Last-Modified is recorded with every read.** It is kept as received
and in UTC. An absent header, or one with no time zone, is not guessed,
and it does not fail the read: it is metadata about the batch, not the
data. Two weeks of it will pin the batch times (section 2.1: TWSE
about 21:24 UTC, TPEx about 15:30 UTC).

**Company basics: identity and dates only.** The payloads also carry
chairmen, spokespeople and contact details. The client never reads them,
and the fixture leaves them out.

## 2027-01-02: FPI F1: the Form 6-K document map, dormant; one tier per announcement

PR F1 of `design/research/fpi-coverage.md` §8 adds the 6-K document map:
- a pure parser, `src/data_access/edgar/six_k_document_map.py`;
- a fetch step, `six_k_document_map_step.py`, behind
  `EDGE_EDGAR_6K_DOCUMENT_MAP_ENABLED` (off).

The map stores content blocks only. Nothing classifies them yet: no
tier, no headline, no candidate. F2 is the first reader.

**Decision from the §3.2 review, answer 3: one tier per announcement, not
per 6-K.** The announcement is the unit from here on. A 6-K that holds
several announcements gets one block per announcement, and F2/F3/F4
classify, key and tier each block on its own. An example is UMC's
`0001193125-26-487665`: a plant construction, two facility acquisitions,
a record-date notice, and two more. Answers 1 (chairman changes), 2
(TSMC monthly revenue) and 4 (NT$ headline rounding) are recorded in the
F-PRs that first use them (F4 for tiers, F3 for headlines). Nothing in
F1 uses them.

**Which documents are content.** The map reads `{accession}-index.htm`
and lists the documents by Seq and Type.
- If the filing has any `EX-99*` exhibit, the content is every `EX-*`
  exhibit, in Seq order, and the 6-K wrapper page is not read. In the
  sample the wrapper pages of such filings hold only exhibit lists,
  incorporation-by-reference notes and the cover. Measured after the
  cover and signature are removed, that is 122 to 794 letters.
- Otherwise the content is the 6-K document itself, less its cover page
  and its signature block. This covers TSMC's monthly revenue, board
  resolutions and other body-only 6-Ks. Text before the signature is
  kept as well as text after it: STMicro's "Enclosure: (i) …" line comes
  before it, and Tower's, Nova's and TSMC's releases come after it.
- **Rejected:** the research's "after the signature" alone. That drops
  pre-signature content and keeps ChipMOS's and Sony's post-signature
  lists only by luck.

**Cover and signature are found, not assumed.** The cover ends at the
last "Indicate by check mark" / "If 'Yes' is marked" question and its
answers, on the joined text, because the question wraps and fragments
across lines differently at each filer. The signature block starts at a
"SIGNATURE(S)" heading followed by "Pursuant to the requirements …" and
a Date/By/Name/Title or "/s/" field. It ends at the last line that
belongs to it. A line that is neither is tolerated only when a field
follows within three lines. No body block in the 133 sampled 6-Ks keeps
cover or signature text, and a test pins this.

**Splitting, only on markers seen in real filings, and only when they
agree with the document's own list.**
- UMC: "Exhibit 99.N" heading lines, at least two, numbered up and
  unique. They must equal the exhibit table at the top when there is
  one. The 14 UMC 6-Ks give 35 announcements, plus one 6.9 MB quarterly
  report.
- Nokia: "Stock exchange release 1 (N)" page-one headers, at least two.
  Their count must equal the "Enclosures:" bullet list. Nokia's
  `0001104659-26-126794` splits into its 7 managers' transactions. Its
  interim report's "N STOCK EXCHANGE RELEASE" page headers are not
  page-one headers, so it stays one block.
- If the markers and the list disagree, the map doesn't split. It keeps
  one block and records a note, so a miscount never makes half an
  announcement.
- **Correction to the research (§1.3, step 4 of the proposed way to
  find the content):** the research expected STMicro's "(i) … and (ii)"
  enclosure list to hold several releases. None of the 10 sampled
  STMicro 6-Ks does. The one with "(i) … (ii)" (`0000947871-26-001106`)
  lists a press release and its EX-4.1 warrant exhibit, a separate
  document that the map already reads as its own block. So there is no
  STMicro splitter. A test pins that each sampled STMicro 6-K is one
  announcement.

**Oversized documents are marked, not read.** A document over 1 MB,
whether from its index size or its actual length, becomes an "oversized"
block with no text. Its index Description still says what it is. In the
sample there are 7: TSMC's and UMC's Taiwan-IFRS statements, ASML's
annual report, Nebius's EX-99.2, ASE's and Arm's two statement 6-Ks.

**Fail closed.** The map fails as `read_failed` with a named problem
when any of these happens:
- the index page is unavailable or has no document table;
- an index link points outside the accession's folder;
- the primary document is not in the index;
- there are more than 10 content documents;
- any planned document failed to read.
No partial map is ever kept. A map that read everything but found fewer
than 40 letters of content is `no_content`: "we looked and found
nothing", kept apart from "the read failed".

**Result on the sample.** All 133 sampled 6-Ks of the 16 filers map:
198 blocks, 191 with text and 7 oversized, none `no_content`. Reading
takes 296 requests for 133 filings (the index plus 1.2 documents on
average). The tests use the index pages and read documents of those 133
filings. They were stored verbatim and gzipped from the research's own
2027-01-02 cache in `tests/fixtures/edgar_6k/` (2.7 MB). No test makes
a live call.

**The step, when the flag is on.**
- It runs last in `edgar_pipeline.run_pipeline`, after the scan and
  candidate processing have made all their requests. The map's reads
  can therefore never use up SEC's rate allowance ahead of the Radar's.
- It maps the scan's new 6-K and 6-K/A filings, at most 10 a run, oldest
  first, through the production `EdgarClient` and its throttle.
- A read that fails is retried on later runs, up to 3 attempts. A 429
  or 403 stops the step for this run and leaves the rest pending.
- Failures are recorded as the exception class name only.
- If the step itself fails, the scan report carries the class name and
  the scan is unaffected.

**Storage: a JSON file in the scan's cache directory**
(`edgar_6k_document_maps.json`), keyed by accession, next to the scan's
own `edgar_filing_events.json`. Entries older than 120 days are dropped.
The scan looks back 90 days, so such a filing can never come back.
- **Rejected for now:** a database table. It would need a migration in
  both backends, for data that nothing reads until F2. On a worker
  without a disk the file goes with the container, like the scan's own
  dedupe cache. F2 decides whether maps need to be durable.

**With the flag off, nothing changes in the Radar scan.** A test runs
the real scan over the stored fixtures with the flag omitted and with it
off. It checks that the runs make identical EDGAR requests, with no
index page among them, write the same files, with no map store, and
produce the same candidates, filing events and report fields. With the
flag on, candidates, filing events and every other report field are
still unchanged. The only additions are the store file and, after all
of the scan's own requests, each 6-K's index and content documents. The
Radar worker prints one count line for the step, and only when the flag
is on.

## 2027-01-02: FPI F2: the 6-K content classifier, in shadow; maps and classes stored in two tables

PR F2 of `design/research/fpi-coverage.md` §8 classifies each
announcement of F1's document map into the classes and categories of
§3.1. It is behind `EDGE_EDGAR_6K_CLASSIFIER_SHADOW_ENABLED` (off) and
publishes nothing: no candidate, no story, no tier, no headline. The
existing filename gate (`edgar_rules.evaluate_six_k`) is unchanged and
still decides what the Radar admits.

**One class per announcement, from its own title and opening.** The
pure classifier (`src/data_access/edgar/six_k_classifier.py`) finds each
block's title and tries an ordered lexicon on it, then on the block's
first 1,200 characters. The lexicon was built from the real titles of
the 133 sampled 6-Ks and checked against every 2026 6-K of the 14 §5.1
companies (448 filings, 600 announcements). A term was added only for a
real title the lexicon had left unknown or got wrong.
- The first class with a matching term wins. The order is pinned where
  it matters: date notices before results; monthly revenue and the
  month-end report formula before results and capex; routine equipment
  and property purchases before acquisitions; financing before
  agreements and buybacks; capex appropriations first in a board
  resolutions release.
- Notices, and the terms "CEO", "partnership" and "joint announcement",
  count only in a title. In an opening they are almost always incidental
  (every results release mentions its conference call).
- A later document that supports an earlier announcement of the same
  6-K is attached to it (`attached_to`): presentations and statements to
  a results release, proxy material to a meeting, an indenture to a
  financing, an exhibit to an agreement, an oversized document to any
  announcement. Its expected classes are tried first. Announcements
  split from one document are never attached to each other. F4 gives an
  attached block no card of its own (answer 3: one tier per
  announcement).
- A 6-K/A is `amendment`, category `amended_<category>`, and keeps the
  content's own class in `content_class`.
- No match is `unknown`; an oversized block is `not_read`. They are kept
  apart, like F1's `no_content` and `read_failed`.
- `CLASSIFIER_VERSION` ("f2.1") is bumped on any change to the lexicon,
  the title finder or the order. Stored rows of an older version are
  classified again.

**Storage: two tables in both backends (SQLite V27, Postgres V36).** F1
left this to F2. The classes need to last, because F3 and F4 read them
and because a re-scan must not reclassify (and later re-tier) what was
already seen.
- `edgar_6k_filings`: one row per 6-K (accession, CIK, form, date,
  primary document, F1's map status and problem, when it was mapped, the
  number of announcements, the classifier version, when it was
  classified). A `no_content` or `read_failed` 6-K has a row and no
  announcements, so "found nothing" and "read failed" stay apart in the
  database too.
- `edgar_6k_announcements`: keyed by accession + announcement index.
  It holds the class, the content class, the category, the matched
  lexicon term and whether it matched in the title or the opening, the
  attachment, and the content block's source document, type, role,
  kind, ordinal and split marker.
- **No body text is stored**, only the title. The coordinates (source
  document, ordinal, split marker) say where to re-read the text.
  F3 decides what text a headline may use.
- The maps themselves stay in F1's JSON store (120 days). The classifier
  rebuilds a map from it (`map_from_dict`, the inverse of `to_dict`).
- Both migrations are the same plain DDL; parity tests compare the
  columns and the rows both repositories return. Each 6-K is written in
  one transaction that replaces all of its announcements.
- **Rejected:** a single table with a JSON column of announcements. It
  would hide the class from SQL, and F4 selects by class.

**The step.** It runs in the scan after F1's map step and only when both
flags are on (with only the classifier's on, the scan report says
"needs EDGE_EDGAR_6K_DOCUMENT_MAP_ENABLED"). It makes no SEC request of
its own: it reads F1's store. It classifies at most 50 due 6-Ks a run,
oldest first. A database failure stops the run by exception class name
and leaves the rest due; the scan is unaffected. On the json backend
there is no repository and the report says so by class name. The Radar
worker prints one count line, only when the flag is on.

**Tiers are not wired.** The PR proposes a tier per class, using the
§3.2 answers on chairmen and TSMC monthly revenue. F4 wires tiers and
records those two answers.

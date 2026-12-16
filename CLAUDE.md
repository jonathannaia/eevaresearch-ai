# CLAUDE.md

EevaResearch: an evidence-first market-intelligence platform for frontier-tech
sectors. It ingests filings (SEC EDGAR, Korea OpenDART, Japan EDINET) and curated
news, and surfaces signals, research theses and a daily feed in a Streamlit app.
Python 3.12, Postgres in production (SQLite and JSON backends are also implemented).

## Which docs to trust

- `README.md` and `IMPLEMENTATION_NOTES.md` are **stale**: they describe an early
  mock-data phase. Trust the code and `design/DECISIONS.md` instead.
- `design/DECISIONS.md` is the real architectural record. Read the latest entries
  before changing an area.
- `design/HANDOFF.md` is the project overview: data flow, env var names, Render
  services. `design/ui-redesign/README.md` has the UI tokens, fonts and nav.
- When you make a real decision (a trade-off, a rejected option, a product rule),
  add a dated entry to the end of `design/DECISIONS.md` in the same PR. Skip it
  for routine changes.

## Git and deploy

- **`main` auto-deploys to Render.** A push to `main` redeploys the dashboard and
  the workers, and migrations run at service boot. **Never push to `main`.**
- Work on a branch, push it, open a PR. The user reviews and merges.
- Not every Render service deploys from `main`. See HANDOFF.md §8 and check
  before assuming a merge reaches a given service.

## Tests

- Run the **full suite before every PR**: `python -m pytest -q`.
- Postgres-backed tests skip unless a disposable container is listening on
  `127.0.0.1:55432`. Use `scripts/postgres_test_container.sh <command>`, for
  example `scripts/postgres_test_container.sh python -m pytest -q`. It needs
  Docker, and the script itself says each run needs explicit human approval: ask.
- **Commit before judging failures.** The diff-scope guard tests check
  `git diff HEAD` and fail on any uncommitted tracked change, so a dirty tree
  looks broken when it isn't.
- If something fails, run it on `main` too before blaming your change. Older
  docs cite clean-checkout failures, but that set changes with the base, so
  measure it. Report every failure; don't call the suite green when it isn't.

## Hard rules

- **No color literals outside `src/ui/theme_tokens.py`.** That covers hex
  (including `%23` in data-URI SVGs), `rgb()`/`hsl()`, and named colors in CSS
  color positions, in `src/`, `app.py`, `scripts/` and `assets/*.css`. Enforced by
  `tests/test_no_hardcoded_colors.py`. `.streamlit/config.toml` mirrors the
  tokens and is parity-checked by `tests/test_theme_tokens.py`.
- **Headlines are never generated.** A filing headline is one of two things,
  both checked at the point of return in
  `src/data_access/daily_news/filing_event_headline.py`:
  (a) a deletion-only, contiguous span of the filing's own excerpt, checked by
  `is_grounded_in()`; or
  (b) a structured-field template: fixed, reviewed English labels plus numbers
  copied from that filing's own field table, checked by
  `is_structured_headline_filed()` (every number must be a value parsed from
  THAT filing, exact or rounded; nothing from another filing, no other
  calculation).
  No model, no paraphrase. If a headline fails its check, use the fallback.
  The UI renders stored headlines exactly and never rewrites them.
  `design/EVIDENCE_RULES.md` (R2) is the full rule.
- **Every claim traces to a source excerpt.** Published items are quote-verified
  against the exact excerpt, with the source link. Label text for what it is
  ("Fact · verbatim from … filing", "Excerpt · provided by …", "Summary · …",
  "Machine translation (DeepL) · not the filing's own words", "Analyst note ·
  …"); the wording lives in `src/logic/evidence_labels.py`. Never present a
  summary, a translation or our own sentence as a quotation.
- **Fail closed.** If a value can't be measured or a read fails, show
  "unavailable". Never show a guessed, defaulted or stale number as if it were
  current. Keep "we looked and found nothing" separate from "the read failed".
- No buy/sell/hold advice or price targets anywhere in the product.
- Don't add a control that does nothing. If the feature or data behind a mockup
  element doesn't exist yet, leave the element out.

## Conventions

- New risky features ship **dormant behind an env flag, off by default** (e.g.
  `EDGE_ACCESS_ENFORCEMENT_ENABLED`, `EDGE_RESEARCH_AGENT_MODE`).
- Postgres (`src/data_access/postgres_state_db/`) and SQLite
  (`src/data_access/state_db/`) are separate implementations with no shared SQL
  dialect. A schema change needs a migration in both, plus parity tests.
- `src/logic/` is pure policy with no Streamlit imports. Pages live in
  `src/ui/pages/`, and shared feed rows are in `src/ui/components/feed_rows.py`.
- The dashboard never scans on page render. Scanning happens only in the
  workers (`scripts/*_worker.py`).
- Never put env var values, connection strings or exception text in the UI,
  logs or docs. Names only.

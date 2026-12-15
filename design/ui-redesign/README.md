# UI redesign mockups

Three reference mockups, as supplied 2026-11-27:

| file | screen |
|---|---|
| `main-dashboard.html` | **Today** — the dashboard |
| `feed.html` | **Feed** — Filings and Signals merged into one list |
| `company-nvidia.html` | **Company** — the NVIDIA page |

Static HTML with inline styles, exported from a design tool. Two
things to know before opening them:

- each references `./support.js`, which was not supplied, and the
  `<x-dc>` wrapper plus the `data-dc-script` block at the foot are
  that tool's own scaffolding. The pages render without it; only the
  accent-colour picker does not work.
- `main-dashboard.html` carries one unresolved template placeholder,
  `{{accent}}`, on the "Open full feed" button. Its default is the
  accent teal below.

## Design tokens

From the brief, confirmed against the mockups' own inline styles.

| token | value | used for |
|---|---|---|
| bg | `#0E1013` | page background |
| surface | `#121418` | cards, panels, rows |
| border | `#23272E` | card and row borders |
| text | `#E7E9EC` | body text |
| muted | `#9AA1AC` | secondary text |
| labels | `#848B97` | monospace labels, dates |
| accent | `#2DBFA8` | primary action, healthy coverage |
| High | `#F5B66A` | High-signal tier |
| Early | `#8DBDF5` | Early tier |

Fonts: **Inter** for UI, **JetBrains Mono** for labels, dates and
tickers, **Source Serif 4** for verbatim filing quotes.

The mockups also rely on six values the brief does not name. They are
recorded here because the implementation needs them and guessing
would drift:

| value | used for |
|---|---|
| `#0B0D10` | nav rail background |
| `#1A1E25` | active nav item |
| `#2A2F37` | input and pill borders |
| `#B8BEC7` | nav labels, inactive items |
| `#1D2127` | list dividers inside panels |
| `#4A505A` | inert segment of the thesis bar |

## Navigation

Identical across all three mockups: **Today · Feed · Companies ·
Themes · Theses · Coverage**, in a left rail above a `MY WATCHLIST`
block of starred companies. The search field sits at the top of the
rail with a `⌘K` hint.

## Two different things are called "watchlist"

The mockups settle this, and the distinction is the reason for the
rename:

- **`● EARLY`** in `#8DBDF5` is the TIER chip, on rows that are
  stored as `NewsMaterialityTier.WATCHLIST`.
- **"Watchlist only"** is a filter pill on the Feed, and
  `MY WATCHLIST` is the nav block — both meaning the user's own
  starred companies, which is a separate feature entirely.

The rename is **display-only**. The stored enum value and the Postgres
column stay `Watchlist`, so there is no migration and no rewrite of
the strings already written into `editorial_story_revisions`
(`tier:High Signal->Watchlist`). Renaming the stored value would
rewrite history that exists precisely to be immutable.

## Observed on production, to fix in item 5 (Today) — both fixed 2026-12-14

See design/DECISIONS.md, "UI redesign items 2–5".

Both found by the user on the live Today page on 2026-11-28, after item
1 shipped. Neither is a regression from the redesign — both predate it —
and both belong to the Today rebuild rather than to a nav or palette
pass, so they are recorded here instead of being fixed in passing.

1. **Theme activity shows Korean names as the primary name.** Rows read
   `SK하이닉스` and `한화에어로스페이스` where every other surface now
   shows the English name with the native name smaller underneath. The
   cross-cutting rule for the redesign is English first, native
   underneath, so the Today theme-activity component has to use the same
   treatment as `src/ui/pages/companies.py`.

   Note the ordering dependency: the issuer registry holds **no Korean
   `native_name` at all** (13 of 129 issuers have one, all Japanese), so
   these Korean strings are coming from somewhere else — most likely the
   DART filing's own `corp_name`. Whatever supplies them is the same
   source the Korean-native-name backfill will read, so do that backfill
   first and then have Today render English-primary from the registry
   with the native name underneath.

2. **"Latest signals" shows only news.** Filing-derived stories are
   absent, so the one block on Today labelled as the latest signals is
   really the latest *news* signals. Item 5 should include filings, or
   label the block for what it actually contains. This is the same split
   item 2 closes on the Feed.

## Status (2026-12-14)

Items 2–5 are built: Feed (`src/ui/pages/daily_news.py`), Company
(`src/ui/pages/company.py`), Theme (`src/ui/pages/theme.py`) and Today
(`src/ui/pages/dashboard.py`), sharing `src/ui/components/feed_rows.py`.
Not built from the mockups: the watchlist star / "My watchlist" rail
block / "Watchlist only" filter, email alerts, "Save" / "Add to thesis",
"Mark all reviewed", the supply-chain panel and the "Why it matters"
interpretation line — each needs a feature or data that does not exist
yet, and a control that does nothing would be worse than none.

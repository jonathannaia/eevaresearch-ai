# Foreign private issuers on EDGAR: 20-F / 6-K support

**Status: parked, not started.** Raised 2026-12-12 while resolving the
thirteen EDGAR issuers missing a CIK in the identifier repository.
Recorded here so it is a deliberate gap rather than a forgotten one.

## The three issuers

ASML Holding N.V., Taiwan Semiconductor Manufacturing Co Ltd, and
Fabrinet are **foreign private issuers**. They are tracked, and their
CIKs resolve like anyone else's, so nothing about identifier resolution
is special for them.

## Why resolving the CIK is not enough

They do not file 10-K / 10-Q / 8-K. They file:

- **20-F** — the annual report. Closest analogue is a 10-K: a periodic
  document, not an event.
- **6-K** — everything else. This is the problem. A 6-K is a wrapper
  around whatever the issuer chose to furnish: a press release, an
  exchange announcement, a monthly revenue statement, a board change.
  **It carries no item taxonomy at all.**

The EDGAR lane is built on the 8-K item structure. `edgar_rules`
classifies by item number, and the event-headline extractor anchors on
the item's own section text (`filing_event_headline.normalized_item_
anchor`, the `Item 5.02` / `Item 2.02` anchors). A 6-K has no item to
classify or anchor on, so:

- it cannot be tiered by item the way an 8-K is;
- the grounded-headline rule — a headline that is the excerpt with
  words deleted only — has no section to extract from, only a free-form
  attachment whose shape varies by issuer and by country.

So "support 20-F/6-K" is not a flag to turn on. It is a second
classification approach for filings with no item structure, closer in
kind to the DART structured-field work (where the field table supplied
the structure the prose lacked) than to anything in the EDGAR rules
today.

## What a real attempt would have to decide

1. **What makes a 6-K material**, given no item number. The DART
   precedent suggests looking for structure the filing itself provides
   rather than classifying prose — but a 6-K's structure is an
   attachment list, not a field table.
2. **Whether 20-F belongs in the Feed at all.** A 10-K is not currently
   treated as an event; 20-F probably should not be either.
3. **Whether the three issuers are worth it.** They were added for
   coverage of the semiconductor supply chain. If the answer is
   "6-K cannot be tiered honestly", the honest outcome may be to track
   them for context and say plainly that their filings are not
   event-classified — which is better than inventing a tier from prose.

## Until then

Their CIKs are resolved along with the other ten, which costs nothing
and keeps the identifier repository complete. Scanning them produces no
classified events, and that is the expected state, not a fault. Nothing
should report it as one.

"""TWSE and TPEx OpenAPI reader: T1 of the build plan in
design/research/taiwan-coverage.md, section 9. Dormant.

Reads six public endpoints (daily material information, monthly revenue
and company basics, for each of TWSE and TPEx) and returns what it read,
in memory. It stores nothing, publishes nothing, and nothing in a worker
or a page uses it: the only caller is scripts/twse_tpex_openapi_dry_run.py.

Off unless EDGE_TWSE_TPEX_OPENAPI_ENABLED is set. With the flag off the
client makes no request at all, and no HTTP session is even created.
TWSE has not yet answered our T0 questions (section 3.4), so the flag
stays off until it has.

- `endpoints`: the six URLs and, per market, the exact keys each one
  sends (TWSE's subject key is "主旨 ", with a trailing space).
- `schema`: the per-endpoint check and the mapping to one shape per
  endpoint kind, using the T2 parsers in src/data_access/taiwan/. It fails
  closed: a missing or renamed key, or a value a T2 parser cannot read,
  makes the whole endpoint "unavailable". Never a partial result.
- `client`: the HTTP side. GET only, JSON only, one read per endpoint per
  run, at most one retry after a network error.
"""

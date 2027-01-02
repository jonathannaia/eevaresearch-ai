"""Taiwan (TWSE and TPEx) parsers: T2 of the build plan in
design/research/taiwan-coverage.md, section 9.

Pure functions only: no network, no persistence, no registry entries,
and nothing here is wired into a worker or a page. T1 (the OpenAPI
client) and T4 (shadow ingestion) wait for TWSE's and TPEx's written
answers to the questions in section 3.4 of that document.

Every parser fails closed: a value it cannot read with certainty comes
back as None (or an explicit "unreadable" status), never as a guess.
Text is always kept as filed; anything we derive from it (a converted
amount, a matching form) is a separate value.
"""

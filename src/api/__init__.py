"""Local-only, read-only filing API — LOCAL AND UNEXPOSED.

Nothing here binds a socket, reads a credential, or reaches production.
There is no server entry point, no `uvicorn`/`gunicorn` target, no port,
and no process that starts on import. `src/api/http.py` is a plain WSGI
callable that a test drives in-process; serving it publicly would be a
separate, separately-approved act and would require the work listed in
the branch report's "remaining security and deployment requirements".

Reuse, not reinvention. This adds no web framework and no dependency:
the whole package is stdlib plus modules this repository already has —
`src.models.models` for the vocabularies, `src.logic.source_link.
public_source_url` for link safety, and `src.logic.market_map.
jurisdiction_for_source` for jurisdiction (which omits rather than
invents one).

--- Read-only means structurally read-only ---

The repository protocol in `repository.py` exposes two methods, both
reads. There is no write path to call, so "read-only" is a property of
the shape rather than a promise about the handlers. The WSGI app answers
GET and HEAD and returns 405 for everything else.

--- Why the responses carry limitations ---

The data this API serves is a detection pipeline's output, not a
verified dataset. A reader who sees `confidence: "High"` will assume a
probability unless told otherwise, and it is a keyword-match count. An
excerpt at 600 characters looks complete and is probably truncated. A
machine translation reads like a translation. So every record carries
the limits of its own fields, and every response carries the limits of
the collection — see `contracts.py`.
"""

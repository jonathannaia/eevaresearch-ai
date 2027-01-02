# Form 6-K fixtures (PR F1, the 6-K document map)

These are the 133 Form 6-K filings sampled for `design/research/fpi-coverage.md`
(PR 197): the most recent 5–14 6-K or 6-K/A filings of 16 foreign private
issuers as of 2027-01-02. All are from SEC EDGAR
(`https://www.sec.gov/Archives/edgar/data/<CIK>/<accession>/`). They were read
on 2027-01-02 through the production `EdgarClient` and its 0.5 s throttle.
Each file is stored verbatim and gzipped. Nothing was fetched again for these
tests.

- One folder per accession number.
- Each folder holds the filing index page (`<accession>-index.htm.gz`) and
  exactly the documents that `six_k_document_map.documents_to_read()` asks
  for.
- Documents the map does not read are not stored: 6-K wrapper pages when the
  filing has EX-99 exhibits, graphics, and documents over the size cap (those
  become "oversized" blocks from the index alone).
- `manifest.json` gives each filing's ticker, CIK, form, primary document
  (from the submissions record), filing date and stored documents.
- `expected_maps.json` is the reviewed map summary the tests compare
  against.
- `expected_classes.json` (PR F2, the 6-K content classifier) is the
  reviewed class of every announcement in these maps: 198 announcements. For
  each one it gives the class, the category, the lexicon term that matched
  and where it matched (title or opening), the announcement it is attached
  to, and the title found. `tests/test_edgar_six_k_classifier.py` compares
  against it. Regenerate it only after reviewing every changed line, and
  bump `six_k_classifier.CLASSIFIER_VERSION` when a class changes.

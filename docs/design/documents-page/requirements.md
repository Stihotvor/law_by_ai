# Requirements: Documents page

Mode: unattended delivery. Nobody answered questions. Each decision below names its reason. The facts come from the code (2026-12-13) and one DBA review.

## Business Goals
- A signed-in `user` or `admin` browses the stored legal documents. Today the database holds `legal_document` rows, but no page shows them.
- An `admin` reviews fetched documents from the UI. Approve sets `needs_review` to `approved`. Reject deletes the row and writes the reject audit row (`PostgreSQLStore.reject`).
- Why now: the fetch page saves rows with `needs_review`, and no admin path can approve them. The MVP charter requires human-in-the-loop review and faceted filters.
- Testable item: after the change, an admin can approve one `needs_review` document and reject one document in the browser, and a `user` sees no review buttons.

Decided: one page "Documents" for `user` and `admin`, with review actions for `admin` only.

## Technical Constraints
- Stack: Streamlit page in `src/ui/views/`, `PostgreSQLStore` in `src/plugins/relational_db/postgres.py`, SQLAlchemy 2, PostgreSQL 16. The page follows the Ask and Procedures pages: work in the script body (never in a widget callback), fixed error texts, `st.text` for stored text.
- Facets: `area`, `jurisdiction` and `type` do not exist. The fetch task writes `metadata` keys `eli`, `address`, `display_address`, `status`, `in_force`, `change_date`, `text_html`, `text_pdf` (Sejm ELI), `content_type` (Tavily, MinIO), `size` and `etag` (MinIO). `doc_type` is a fetch field, but the task does not save it. Decision: filter on `source` and `status` only. The legal facets are a follow-up, because they need an ingest change first.
- Store: a new paged list method with filters, offset, limit and total. Limit 1 to 50, offset 0 to 10000, search text up to 200 characters. Reason: an empty search must never load all rows.
- Store: a new admin method `approve`. It calls `require_admin_principal()` before any database access. It is global, as `reject` is. Reason: the status guard design says that generic write paths cannot set `status`.
- Tenant: the page never passes a tenant. The store resolves it with `get_current_tenant()`. Reads return own rows and shared (`NULL` tenant) rows only.
- No migration, no new table, no new index (DBA verdict: "no migration" for hundreds to low thousands of rows).
- Hard budget: 4-6 GB RAM. The list query never loads `content`. The detail view shows at most 100000 characters of text.
- Rendering: stored text (title, source, metadata, content) is shown with `st.text` or `st.code`, never in a markdown label and never with `unsafe_allow_html`. The source link uses the shared `show_source` component (https only).

Decided: two store reads, one store write, one page module, one navigation entry, no migration.

## Edge Cases
- Empty search and no filters: the page shows the newest 20 readable rows and the total.
- Search text with `%`, `_` or `/`: the store escapes it (`icontains(..., autoescape=True)`), so `%` matches only a literal `%`.
- Search text longer than 200 characters or with a NUL character: the store raises `ValueError`, and the page shows "Search text is not valid."
- Unknown status value: the store raises `ValueError` before the query. The page offers only "All", "Needs review" and "Approved".
- Offset past the end: the page shows "No documents match." and the real total.
- Total above the reachable window (offset cap 10000 plus page size): the page shows "Narrow the search to see more documents."
- A filter change: the page goes back to page 1.
- A document that another admin rejected while the detail is open: the detail shows "Document not found.", and approve or reject shows the same text.
- Approve of an `approved` row: no change, no error (idempotent).
- A `source_url` that is not https (for example `http:` or `javascript:`): the page shows it as plain text, not as a link.
- Content over 100000 characters: the page shows the first 100000 characters and the note "Text shortened. Open the source for the full text."
- Title, metadata or content with markdown or HTML: the page shows the raw characters.
- No tenant in the session: the page shows the shared no-access view, as the Ask page does.
- More than 100 distinct sources: the source filter shows the first 100 by name. Today only a few sources exist.

Decided: every edge case above has one fixed outcome and one test.

## Failure Modes
- Database down or schema not at head: the page shows "Documents cannot be read now." The log holds the class name only.
- Approve or reject with an expired session or a non-admin principal (`PrincipalRequiredError`): the page shows "Session expired. Sign in again." and stops.
- Approve or reject of a missing row (`StoreDocumentNotFoundError`): the page shows "Document not found." The list reloads without the row.
- Approve or reject with any other error: the page shows "The review action failed. Try again later." Nothing changes in the database (one transaction each).
- Concurrent approve and reject: the row lock decides. A reject that commits first makes approve raise not found. An approve that commits first is then deleted by the reject. Both end states are valid.
- Reject deletes the row (there is no `rejected` status). The list drops the row after the rerun.
- A tenant leak must never happen: a `user` of tenant A never sees a row, a count or a source of tenant B.

Decided: every failure shows one fixed text, the page never shows a raw exception, SQL, a stack trace or a path.

## Success Metrics
- Tenant leak: 0 rows, 0 count and 0 sources of tenant B for a caller of tenant A, in the integration tests for the list, the total and the sources.
- Caps: limit 1 to 50, offset 0 to 10000, search text 0 to 200 characters, sources at most 100, detail text at most 100000 characters. A boundary test for each cap (inside and outside).
- Page size: 20 rows.
- No migration: 0 new files in `migrations/versions/`.
- Store queries: the list never selects `content` (a test checks the selected columns).
- Quality gate: ruff check, ruff format --check, pyright, `pytest -m "not integration"` and the Docker suite pass. Coverage and mutation gates of CONTRIBUTING.md pass with 0 relaxed thresholds.
- Browser: `scripts/e2e.sh` passes with one new Documents case (a `user` sees the list and no review buttons, an `admin` approves one row and rejects one row).
- Performance: the unfiltered list and a search each return in under 300 ms on the Docker test stack with 2000 rows. OPEN: no automated benchmark exists. Accepted risk: the DBA estimates a few ms to tens of ms at this size. The index follow-up starts at 20000 rows or when EXPLAIN shows more than 100 ms.

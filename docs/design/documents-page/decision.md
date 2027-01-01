# Decision: Documents page

## Overview
Add a "Documents" page at `url_path="documents"` for `user` and `admin`. The page lists the documents that the caller can read, with a search box, a source filter, a status filter and paging (20 rows). A detail view shows the metadata, the source link and the text. An `admin` approves or rejects a document after a confirmation step. Size L. No migration.

Mode: unattended delivery. Nobody answered questions. Each decision below names its reason. The 4-path divergence is skipped (as for the Ask page). `brief.md` holds the alternatives.

Decisions on the open questions of the issue:
1. Facets: `area`, `jurisdiction` and `type` do not exist in `metadata` or in the columns. The fetch task writes only technical keys. The page filters on `source` and `status` only. Legal facets are a follow-up.
2. Store: a new `list_documents` (paged, filtered, bounded, with total), a new `list_document_sources`, and a new admin `approve`. No approve audit table. The store logs the approve (document id only), and an audit row is a follow-up. DBA verdict: no migration and no index.
3. UI: one page module, one navigation entry, fixed error texts, safe rendering, the tenant from the session context.
4. Tenant leak tests: integration tests for the list, the total and the sources. A page unit test checks that the page never passes a tenant.

Delivery: 2 PRs, in this order. Each PR builds and passes its tests alone.
1. PR 1, store: core types and caps, the 3 store methods, unit tests and integration tests (with the tenant leak tests).
2. PR 2, page: the page, the navigation entry, unit tests and the e2e case.

## Goals and Non-Goals
Goals:
- `user` and `admin` browse documents: search (title and text), source filter, status filter, 20 rows per page, total count.
- Detail view: title, source, status, last update, metadata, a source link (https only, new tab) and the text in a scroll box (at most 100000 characters).
- `admin` approves (`needs_review` to `approved`) or rejects (delete plus the reject audit row) after a confirmation.
- No tenant leak in the list, the total or the sources.
- Fixed error texts. The log holds class names only (and, for approve, the document id only, as the reject log holds no email).

Non-goals (not built, follow-up issues):
- Legal facets `area`, `jurisdiction` and `type`. The ingest must write them first.
- An approve audit row (new table or a shared review audit table, migration, DBA review).
- A database-level status guard (trigger or `SECURITY DEFINER` function) and RLS on `legal_document`.
- An index on `legal_document (tenant_id, last_updated)`. Start it at about 20000 rows, or when EXPLAIN of the list shows more than 100 ms. Trigram or full-text search is a later step.
- Wildcard escape in `search_documents` and a `LIMIT` in `get_recent_changes` (drift items, no caller in this task).
- A list of rejected documents, a bulk review, a document edit.

## Technical Plan

```mermaid
flowchart LR
    P[Documents page] -->|1 tenant check| P
    P -->|2 list_document_sources| S[PostgreSQLStore]
    P -->|3 list_documents filters, offset, limit| S
    P -->|4 get_document id| S
    P -->|5 admin only, after confirm: get_document again, then approve or reject| S
    S -->|read: own and shared rows| D[(legal_document)]
    S -->|reject: delete plus audit row| R[(rejected_document)]
    P --> C[show_source: https link only]
```

### Contract
Every store call reads the tenant from the `tenant_id` argument, else from `get_current_tenant()`. The page never passes `tenant_id`. Bad arguments raise `ValueError` before any database access, so the database is never asked with a value the store rejects.

| Call | Input | Output | Errors |
|---|---|---|---|
| `list_documents(*, query="", source=None, status=None, offset=0, limit=20, tenant_id=None)` | `query`: 0 to 200 characters, no NUL, blank means no search. `source`: `None` or 1 to 256 characters (the `legal_document.source` column is `String(256)`). `status`: `None`, `"needs_review"` or `"approved"`. `offset`: 0 to 10000. `limit`: 1 to 50. | `DocumentPage(rows, total)`. `rows` is a tuple of `DocumentSummary(id, title, source, status, last_updated, shared)`, newest first (`last_updated DESC, id DESC`). `total` counts all matching readable rows. | `ValueError` (argument name only, never the value). `SQLAlchemyError`. `SchemaNotAtHeadError` or `ValueError` from `initialize`. |
| `list_document_sources(*, tenant_id=None)` | none | `list[str]`, distinct sources of readable rows, sorted by name, at most 100 | `SQLAlchemyError`, `initialize` errors |
| `get_document(document_id, tenant_id=None)` (exists) | id | `dict` (`doc_to_dict`) or `None` for a missing or foreign row | `SQLAlchemyError`, `initialize` errors |
| `approve(document_id)` | id | `None`. A `needs_review` row becomes `approved`. An `approved` row stays as it is (no error). | `PrincipalRequiredError` before any database access (no principal, not admin, blank email). `StoreDocumentNotFoundError` for a missing row. `SQLAlchemyError`. |
| `reject(document_id)` (exists) | id | `None`. The row is deleted and one `rejected_document` row is written. | `PrincipalRequiredError`, `StoreDocumentNotFoundError`, `SQLAlchemyError` |

Callee validation checked against the contract:
- `status` values match the CHECK `ck_legal_document_status` (from `DocumentStatus`).
- `source` length matches `legal_document.source` (`String(256)`). A longer value raises `ValueError` instead of a silent empty result.
- `document_id` comes only from `DocumentSummary.id` of a list result (`String(64)` column).
- `DocumentSummary.shared` derives from `legal_document.tenant_id IS NULL`. The tenant id itself is not in the result.
- `approve` and `reject` are global (review state is global). The page calls them only for an id that `get_document` returned for the caller, and it calls `get_document` again right before the write, so the UI never offers or reviews a foreign or deleted row.

### Page flow
Every step runs in the script body after `app.py` signed the user in. No step runs in a widget callback.
1. Read the session user. No user: stop. No tenant (`get_current_tenant()`): show the shared no-access view and stop. Reason: same rule as the Ask page.
2. Show the title "Documents" and the caption "Filters: source and status. Legal area filters come later." Show a pending flash message (approve or reject result) once.
3. Load the sources. Show the filter form: "Search" (`max_chars=200`), "Source" ("All" plus the sources), "Status" ("All", "Needs review", "Approved"), button "Apply". "All" maps to `None`. On submit: strip the search text, store the filters in the session state, go to page 1, clear the selected document and any pending action.
4. Call `list_documents` with the stored filters, `offset = page_index * 20` and `limit = 20`. The last reachable page index is `min(max(total - 1, 0) // 20, 10000 // 20)`. When the page index is past it (the total shrank after a reject), set it to the last page and rerun once. Show a table (`st.dataframe`): Title, Source, Status, Updated (UTC, `YYYY-MM-DD HH:MM UTC`), Scope ("Shared" or "Tenant"). Always show "Page X of Y. N documents." with the real total, also for an empty page, and "Previous" and "Next". "Previous" is disabled on page 1. "Next" is disabled when the next offset is at or over the total, or over 10000. When the total is more than 10020, show "Narrow the search to see more documents." (the one hint for the cap). With no rows, show "No documents match."
5. Show a `selectbox` "Document" over the rows of the current page (label: title, source and date), with no default pick.
6. Detail of the picked id: call `get_document`. `None`: show "Document not found." Else show the title, source, status and update time with `st.text`, the source with `show_source`, the metadata with `st.code(json.dumps(..., indent=2, sort_keys=True, ensure_ascii=False, default=str), language="json")`, and the text with `st.text` inside `st.container(height=400)`. Text over 100000 characters is cut, with the note "Text shortened. Open the source for the full text."
7. Admin only (`is_admin(user["role"])`): show "Approve" (only for `needs_review`) and "Reject". A click stores the pending action and the id. The next run shows the question ("Approve this document?" or "Reject this document? The document is deleted.") with "Confirm" and "Cancel". "Confirm" runs the action only when the pending id equals the shown id. Before the write it calls `get_document` again. `None` shows "Document not found." and writes nothing. After a success: store the flash text ("Document approved." or "Document rejected."), clear the pending action (and, after a reject, the selected id), then `st.rerun()`. The list then shows the new status, or no row after a reject.

Source link in a new tab: `show_source` renders a markdown link. Streamlit opens an external markdown link in a new tab (`target="_blank"`). The e2e case checks the `target` attribute, because `AppTest` cannot see it.

### Error map (fixed texts)

| Cause | Where | Text |
|---|---|---|
| no tenant | page check | shared no-access view |
| any `Exception` | `get_store()`, `list_document_sources`, `list_documents` (except `ValueError`), `get_document` | Documents cannot be read now. (then stop) |
| `ValueError` | `list_documents` | Search text is not valid. |
| `None` | `get_document` (detail or recheck) | Document not found. |
| `PrincipalRequiredError` | `approve`, `reject` | Session expired. Sign in again. (then stop) |
| `StoreDocumentNotFoundError` | `approve`, `reject` | Document not found. |
| any other `Exception` | `approve`, `reject` | The review action failed. Try again later. |

Each caught error logs one line with the class name. No search text, title or content goes to the log.

### Accepted limits
- The total and the page come from two statements in one READ COMMITTED session. A concurrent insert or reject can make them differ by one row.
- `approve` writes no audit row. The INFO log line (document id only, no admin email, as `reject` logs no email) is the only record until the follow-up adds a table.
- `approve` and `reject` are global in the store. A code path outside the page can review a row of any tenant. Only RBAC and the page guard this. The database-level guard is a follow-up.
- The page calls `get_document` again before `approve` or `reject`, so a row that is already gone shows "Document not found." A race between that recheck and the write stays possible. The store then raises `StoreDocumentNotFoundError`, which the page maps to the same text, and no wrong write happens (`reject` deletes by id, `approve` updates by id and status).
- A `user` sees `needs_review` rows, marked by the status column. Replaced: see `docs/design/unapproved-documents/decision.md`.
- The source filter shows at most 100 sources.
- No index: the list and the search scan the table. The DBA estimate is a few ms to tens of ms below 10000 rows.

## Alternatives Considered
- Reuse `search_documents` and `get_recent_changes`. Rejected: no offset, no total, no filters, no wildcard escape, and `get_recent_changes` has no `LIMIT`.
- Filter in the page over a bounded `search_documents(limit=500)`. Rejected: a wrong total and filters above 500 rows, and `content` of 500 rows on each rerun.
- Approve through `update_document`. Rejected: the status guard drops `status` on every generic path on purpose.
- Approve through a `SECURITY DEFINER` function with an audit table. Rejected for now: migration and new table. It is the database-level guard follow-up.
- Facets from `metadata` (`content_type`, `in_force`). Rejected: technical fields, not legal areas.
- `count(*) OVER ()`. Rejected (DBA): no total when the offset is past the end.
- A REPEATABLE READ transaction for the page and the total. Rejected: the RLS begin hook runs at transaction begin, so the isolation level needs a separate connection setup. The gain (no off-by-one) does not pay for the code.
- Keyset paging. Rejected: offset with a cap of 10000 is enough below about 100000 rows.
- Row pick with `st.dataframe` selection. Rejected: weak `AppTest` support. A `selectbox` follows the Procedures page.
- Approve raises an error for an `approved` row. Rejected (DBA): a double click or two admins is normal.
- Approve updates `last_updated`. Rejected: it is the fetch time, and the list order must not change after a review.

## Detailed Implementation

### PR 1: store
Source files:
- `src/core/documents.py` (new): the constants `MAX_PAGE_SIZE = 50`, `MAX_OFFSET = 10000`, `MAX_QUERY_CHARS = 200`, `MAX_SOURCE_CHARS = 256` and `MAX_SOURCES = 100`. Each has a short comment that says why, and `MAX_SOURCE_CHARS` names the column `legal_document.source` (`String(256)`). The frozen dataclasses `DocumentSummary` (`id`, `title`, `source`, `status`, `last_updated`, `shared`) and `DocumentPage` (`rows`, `total`). One function `check_list_args(query, source, status, offset, limit)` that raises `ValueError` with the argument name only. Status values come from `DocumentStatus`. Reason: pure rules with no database, unit-tested. Note: the `[tool.mutmut]` scope covers `src/agents/*` only, so this file is outside the mutation gate.
- `src/plugins/relational_db/postgres.py`: add `list_documents`, `list_document_sources` and `approve` next to the other document methods. `list_documents` calls `check_list_args` first, then builds one predicate list (`_readable_by(_resolve_tenant(tenant_id))`, `title.icontains(q, autoescape=True) | content.icontains(q, autoescape=True)` for a search text that is not blank, `source ==`, `status ==`) and uses the same list for the row query and the `count(*)` query in one session. The row query selects the columns of `DocumentSummary` and `tenant_id`, never `content`. `list_document_sources` selects distinct `source` over readable rows, sorted, with `LIMIT 100`. `approve` calls `require_admin_principal()` before `_ensure_initialized()`. In one transaction it runs `UPDATE ... SET status = 'approved' WHERE id = :id AND status = 'needs_review' RETURNING id`. With no row returned, it checks that the id exists in the same transaction and raises `StoreDocumentNotFoundError` when it does not. After the commit of a real change it logs one INFO line with the document id only. Reason: the tenant rule stays in `_readable_by`, approve has the same shape as `reject`, and `reject` logs no admin email (its actor is in the `rejected_document.admin` column).

Test files:
- `tests/unit/core/test_documents.py` (new): boundary tests for each cap (inside and outside), a NUL in the search text, an unknown status, a blank search text, the error text holds the name and not the value, `DocumentSummary` has no `tenant_id`, and a test that the allowed statuses equal the `DocumentStatus` values. Reason: the caps and the CHECK stay equal.
- `tests/unit/plugins/test_postgres_document_review.py` (new): `approve` raises `PrincipalRequiredError` for no principal, a `user` principal and a blank email, with no call to `initialize`. `list_documents` raises `ValueError` for a bad argument with no call to `initialize`. Compiled SQL checks: the row statement selects no `content`, the search is `icontains` with autoescape, a blank query adds no predicate, the sources statement has `DISTINCT`, `ORDER BY` and `LIMIT 100`, the approve UPDATE sets `status` only. `caplog` checks the approve INFO line (id, no email). Reason: the order "check, then database" is part of the contract, and diff-cover counts unit tests only.
- `tests/integration/test_documents_list.py` (new): newest first with the `id` tie-break, `offset` and `limit`, the total with filters, an offset past the end (empty rows, correct total), the search on title and on content, the escape of `%`, `_` and `/`, the source and status filters, no `content` in any executed row statement and none in the rows, and the sources list. Tenant leak: rows of tenant A, tenant B and shared rows. A caller of tenant A gets A and shared rows only, a total without B, and sources without a B-only source. A search for a B title gives 0 rows. A caller with no tenant gets shared rows only. Reason: the real SQL and the leak acceptance of the issue.
- `tests/integration/test_document_approve.py` (new): `needs_review` becomes `approved`, a second approve is a no-op, a missing id raises not found, a row of another tenant is approved (global review), `last_updated` does not change, and an approve after a reject raises not found. Reason: the store contract against the real database.

### PR 2: page
Source files:
- `src/ui/views/documents.py` (new): the page flow and the error map above. Helpers: tenant check, filter form, list and paging, table, document pick, detail, review buttons with confirmation, the action runner. Session keys use the prefix `documents_` (`documents_query`, `documents_source`, `documents_status`, `documents_page`, `documents_selected`, `documents_pending`, `documents_flash`, `documents_pick`, `documents_prev`, `documents_next`, `documents_user`; all are reset when the signed-in user id differs from `documents_user`). Fixed texts are module constants. Reason: one page module, the same structure as `ask.py` and `procedures.py`.
- `src/ui/app.py`: add `_gated("views/documents.py", "Documents", "documents", allowed=anonymous or reader)` after Ask in `_page_list`. Reason: `user` and `admin` see the page, other roles get the no-access view.

Test files:
- `tests/unit/ui/test_documents_page.py` (new): `AppTest` with a fake store (patch `ui.components.auth._store` and `get_current_tenant`, as `test_ask_page.py` does). Cases: list with the total and the page line, empty result, filters passed to the store and the page reset to 1, "All" as `None`, the next and previous pages, "Previous" disabled on page 1, "Next" disabled on the last page, the page clamp after the total shrinks, the narrow-search hint, a search `ValueError`, a store error on the list and on the sources, the detail with markdown and HTML shown as plain text, an `http` source shown as text, the text cut at 100000 characters with the note, a missing detail, no review buttons for `user`, "Approve" hidden for an `approved` row, approve and reject only after "Confirm", the recheck before the write, "Cancel" calls nothing, the reject flow (the row leaves the list), each review error text, no tenant (no-access view, no store call), and no store call with a `tenant_id` argument. Reason: the acceptance cases and the error map.
- `tests/unit/ui/test_navigation.py`: add "Documents" after "Ask" in `test_user_menu`, `test_admin_menu` and `test_unknown_or_missing_role`. Reason: these tests compare exact page lists.
- `tests/e2e/conftest.py` and `tests/e2e/test_documents.py` (new, run by `scripts/e2e.sh`): a function-scoped fixture `seeded_documents` deletes then re-inserts 3 shared rows (`e2e-doc-approve`, `e2e-doc-reject`, `e2e-doc-link`) through the `store` fixture, so a run on a non-fresh stack still has `needs_review` rows (`save_document` keeps the status of an existing id). A `user` signs in, opens Documents, sees the list and no review buttons, opens a document and sees the source link with `target="_blank"`. An `admin` approves one document and rejects another one, and the rejected one leaves the list. Reason: the change touches `src/ui/`. The seed is in the e2e tests only, not in `scripts/seed_db.py` and not in `scripts/e2e.sh`.

Not changed: `migrations/`, `src/data/models.py`, `src/ui/components/citations.py`, `search_documents`, `get_recent_changes`, `reject`, settings, Docker files and `scripts/`.

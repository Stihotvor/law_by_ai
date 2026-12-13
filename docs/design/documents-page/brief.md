# Brief: Documents page

## Overview
The database holds fetched `legal_document` rows, but no page shows them. An admin cannot approve a fetched document, and a user cannot browse the sources. This task adds a "Documents" page with search, two filters, paging, a detail view and admin review (approve and reject). It adds two read methods and one admin write method to `PostgreSQLStore`. It adds no migration. Size L, in 2 PRs (store, then page).

Mode: unattended delivery. Nobody answered questions. Each decision names its reason. The 4-path divergence is skipped, as for the Ask page. This brief holds the alternatives.

## Analysis
Facts from the code (2026-12-13):
- `LegalDocument` has the columns `id`, `title`, `content`, `source`, `source_url`, `last_updated`, `metadata` (JSONB), `is_processed`, `tenant_id` and `status` (`needs_review` or `approved`, CHECK `ck_legal_document_status`).
- Facets: no `area`, `jurisdiction` or `type` data exists. The fetch task writes only technical `metadata` keys (`eli`, `address`, `status`, `in_force`, `change_date`, `content_type`, `size`, `etag` and similar). `doc_type` is read from Sejm ELI, but the task does not save it. So the page can filter on `source` and `status` only.
- `source` values: `sejm_eli` from the Sejm ELI source. The Tavily and MinIO strategies copy the source name that the caller gives.
- `search_documents(query, limit, tenant_id)` has no offset, no total and no filters. It does not escape `%` and `_`, so a bare `%` matches every row. `get_recent_changes` has no `LIMIT`. Neither method fits a paged list.
- Status guard (design record `document-status-guard`): `save_document` and `update_document` drop `status`. An approve needs its own admin path.
- `reject(document_id)` calls `require_admin_principal()` first, deletes the row, writes `rejected_document` in the same transaction and is global (no tenant check).
- Indexes: `legal_document` has only its primary key. No trigger and no RLS exist on it. `lawbyai_app` has SELECT, INSERT, UPDATE and DELETE on it.
- `show_source(url)` in `src/ui/components/citations.py` makes a markdown link for `https` only and shows any other value as plain text.
- Navigation tests compare exact page lists (`test_user_menu`, `test_admin_menu`, `test_unknown_or_missing_role`).

DBA review (summary): no migration and no index at hundreds to low thousands of rows. Use `icontains(..., autoescape=True)`. Use a second `count(*)` statement, not `count(*) OVER ()`. Make approve idempotent with a conditional UPDATE. No extra lock is needed against a concurrent reject. Offset paging with a cap of 10000 is fine.

## Goals and Non-Goals
Goals:
- `user` and `admin` browse documents at `/documents`: search box, source filter, status filter, 20 rows per page, total count.
- Detail view: title, source, status, last update, metadata, a source link (https only, new tab) and the text in a scroll box.
- `admin` approves or rejects a document, each after a confirmation step.
- Fixed error texts. No raw exception, SQL, stack trace or path on the page.
- No tenant leak in the list, the total or the source filter.

Non-goals (not built, follow-ups):
- Facets `area`, `jurisdiction` and `type`. They need the ingest to write them first.
- An approve audit row. This task logs the approve. A new table needs a migration and a DBA review.
- A database-level status guard (trigger or `SECURITY DEFINER` function) and RLS on `legal_document`.
- An index on `legal_document (tenant_id, last_updated)` and trigram or full-text search.
- A fix of `search_documents` (no escape) and of `get_recent_changes` (no `LIMIT`).
- A "rejected" list view, a bulk review and an edit of documents.

## Alternatives Weighed
1. Reuse `search_documents` and `get_recent_changes`. No store change. Rejected: no offset, no total, no source or status filter. `get_recent_changes` loads every row, and `search_documents` does not escape wildcards.
2. Filter in the page over a bounded `search_documents(limit=500)`. Rejected: the total and the filters are wrong above 500 rows, and the page loads `content` of 500 rows on each rerun.
3. New `list_documents` with filters, offset, limit and total, plus `list_document_sources`. Chosen: one bounded query, no `content` in the list, and the tenant rule in one place (`_readable_by`).
4. Approve through `update_document({"status": "approved"})`. Rejected: the status guard drops `status` on every generic path on purpose.
5. Approve through a new `SECURITY DEFINER` function with an audit row. Rejected for this task: it needs a migration and a new audit table. It is the follow-up for the database-level guard.
6. Facets from `metadata` (`content_type`, `in_force`). Rejected: they are technical fields, not legal areas, and only Sejm ELI rows have `in_force`.
7. Total with `count(*) OVER ()` in one query. Rejected (DBA): no total when the offset is past the end, and no gain at this size.
8. Keyset paging. Rejected: offset with a cap of 10000 is simple and enough below about 100000 rows.
9. Row pick by `st.dataframe` selection. Rejected: `AppTest` support for the selection event is weak. A `selectbox` over the current page rows follows the Procedures page.

## Key Decisions
- Filters: `source` and `status` only. The page states that legal facets come later.
- Store contract: `list_documents(...) -> DocumentPage`, `list_document_sources(...) -> list[str]`, `approve(document_id) -> None`. Bad arguments raise `ValueError` before any database access.
- Approve: admin principal first, global, `needs_review` to `approved` only, idempotent for an `approved` row, `StoreDocumentNotFoundError` for a missing row. No audit table. The store logs one INFO line with the document id only (no admin email) after the commit. The approve audit row is a follow-up.
- Approve does not change `last_updated`. Reason: it is the fetch time, and the list order must not jump after a review.
- Total and page come from two statements in one session (READ COMMITTED). Reason: less code. A concurrent insert or reject can make the total differ by one, which is harmless for a UI.
- The page checks the tenant as the Ask page does. No tenant shows the no-access view.
- The page shows the detail only for a row that `get_document` returns (own or shared). So the global `approve` and `reject` get only ids that the caller can read.
- Users see the status column and the status filter. Reason: the status tells the reader whether an admin checked the text.
- The detail text is capped at 100000 characters. Reason: the 4-6 GB RAM budget and browser memory.
- No migration (DBA verdict).

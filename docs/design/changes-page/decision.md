# Decision: Changes page

## Requirements

- A list of recent changes (new and updated documents), newest first, with a badge for each.
- One document: the timeline of its versions and the diff between two versions.
- Read-only for every role. `admin` and `user` see the page (ADR-0013).

Non-goals: a new analysis of changes, section-level diffs, the diff computation.

## Decision

- Page `src/ui/views/changes.py`, URL `changes`. The issue names `src/ui/pages/`, but
  all pages are in `src/ui/views/`.
- A change is one row of `document_version`. Version 1 is "New", a later one is "Updated".
- An opened document replaces the list. A diff below ten rows would be out of sight.
- The app container mounts the version volume read-only. Only the worker writes it.
- The reruns of one user are limited with the settings of the Documents search, under an
  own key, because each rerun can start a git process. Redis down fails closed.

## Contract

New call on `PostgresVersionStore`:

| Call | Output | Errors |
|---|---|---|
| `list_changes(*, offset=0, limit=20, tenant_id=None)` | `ChangePage(rows, has_more)` | `ValueError` for a page out of range (`limit` 1 to 50, `offset` 0 to 10000) |

Each row is a `DocumentChange`: document id, title, source, shared, number, time. It has
no tenant id. The read rule is the one of `legal_document`: own and shared rows.
`list_versions` and `diff` are used as they are.

## Limits

- The browser gets at most 100,000 characters of a diff. The page says when it is cut.
- Titles, sources and texts are shown as plain text or code, never as markdown.
- Only a fetch records versions, so the demo sample documents are not in the list.
- A document from before the version store shows version 1 as "New" with its old date.

## QA cases

| Case | Test |
|---|---|
| List, badges, paging, timeline, diff, cut diff, errors, throttle, no session | `tests/unit/ui/test_changes_page.py` |
| No write control for any role | `tests/unit/ui/test_ui_rbac.py` |
| Menu by role | `tests/unit/ui/test_navigation.py` |
| Order, paging, tenants of `list_changes` | `tests/integration/test_document_versions.py` |
| User opens a change in the browser | `tests/e2e/test_changes.py` |

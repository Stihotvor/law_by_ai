# Decision: document version store

## Requirements

- Each new text of a fetched document is kept as a version. The same text makes none.
- A call returns the document-level diff between two versions.
- Git holds the texts (ADR-0007). A table in PostgreSQL holds the metadata.
- A reader sees only the versions of documents that it can read.

Non-goals: section-level diffs, the Changes page, an analysis of changes, an agent
class. The change detection is part of the save, so no agent is needed.

## Owner decision assumed

ADR-0007 becomes `accepted` with this change. The owner confirms it with the merge.

## Paths

1. **The `git` program on a bare repository, one branch per document (chosen).** No
   working tree and no index, so writers of two documents never wait for each other.
   The cost of a version does not grow with the number of documents.
2. One branch with one file per document. All workers wait for one lock, and each
   commit writes the list of all files again.
3. `dulwich` (Git in Python). No program in the image, but its diff uses `difflib`,
   which is slow on long texts, and it adds a dependency.

The issue asks for "one file per document". Each document has one file, on its own branch.

## Contract

`VersionRepository` (port, `src/core/document_versions.py`), adapter
`GitVersionRepository(path)`:

| Call | Output | Errors |
|---|---|---|
| `commit(document_id, number, text, *, parent, created_at)` | commit id | `VersionStoreError` |
| `diff(old_commit, new_commit)` | hunks, truncated | `VersionStoreError` |

`PostgreSQLStore(version_repository=...)`: `upsert_document_by_source_url` records the
versions. `version_store()` returns `PostgresVersionStore`:

| Call | Output | Errors |
|---|---|---|
| `list_versions(document_id, *, tenant_id=None)` | versions, newest first, at most 200 | none for an unknown document: `[]` |
| `diff(document_id, old_number, new_number, *, tenant_id=None)` | `DocumentDiff` | `VersionNotFoundError`, `VersionStoreError` |

Change detection is the outcome of the save: `new`, `updated` or `unchanged`.

## Rules

- **Order.** Under the row lock: document row, Git commit, version row, database
  commit. If Git fails, nothing is saved, and the task lands in the failed tasks. If
  the database fails after the Git commit, the commit is unused. The next version
  takes its parent from the database, so the history stays right.
- **Old documents.** A document from before this change has no version. The first
  changed fetch records the stored text first, then the new one.
- **Tenants.** The table has no `tenant_id`. Reads join `legal_document` and use its
  read rule, so the versions of a tenant document stay in that tenant.
- **Reject and delete.** The version rows go with the document. The commits stay in
  the Git repository, and no code can reach them.
- **Limits.** 30 s for one git command, 1 MB for one diff. The database refuses a
  commit id that is not hex, so no value can become a git option.
- **Environment.** git gets no user or system config, no hooks and no app secrets.

## Risks and follow-ups

- Only the fetch path records versions. `save_document` and `update_document` (used
  by the demo seed) do not. If they change a text, the next changed fetch records it.
- The repository is never packed. Each version adds three small files. A packing job
  can come when the size matters.
- Backup: the database and the Git volume belong together (`docs/operations.md`).

## QA cases

| Case | Test |
|---|---|
| Exact text, one branch, lost commit, lost volume, time limit, no secrets | `tests/unit/test_git_versions.py` |
| Same text no version, A to B to A gives three | `tests/integration/test_document_versions.py` |
| Old document keeps its text, failed Git saves nothing | same file |
| Foreign document looks missing, reject removes versions | same file |
| App role cannot change a version, bad values refused | same file |
| Celery fetch, change, diff | `tests/integration/test_fetch_task_sejm.py` |
| Real worker with the Git volume on a read-only root | fetch smoke test |

# Decision: skip unchanged content on a new fetch

## Requirements

- A fetch of a text that is already stored writes nothing.
- A fetch of a changed text updates the row and is visible as a change.
- The rule holds when two workers fetch one URL at the same time.

Non-goals: diffs and version history, chunks, a new ETL task.

## Design

`core.content_hash.content_hash(text)` gives the SHA-256 of the words of the text, in
Unicode NFC, with one space after each. Spaces, line breaks and blank lines do not
count, because HTML and PDF extraction change them without a change of the law. Case
and punctuation count.

`legal_document.content_hash` holds the hash. The model sets it whenever `content` is
set. NULL (a row written with plain SQL) means unknown and counts as a change.

## Contract

`PostgreSQLStore.upsert_document_by_source_url` keeps its input and errors. The
outcome can now be `unchanged`:

| Stored row | Text | Outcome | Written |
|---|---|---|---|
| none | any | `new` | new row, `needs_review` |
| exists | same hash | `unchanged` | nothing |
| exists | other hash, or no stored hash | `updated` | all fields, `needs_review` |

The store checks the hash first without a lock and before it analyses the text. It
checks again after it has the row lock, so a race cannot write the same text twice.

The task `fetch_document` returns the status `unchanged`, and the Fetch page says that
nothing was saved.

## Consequences

- `last_updated` is now the time of the last change, not of the last fetch. The
  time of a fetch that found no change is not stored.
- "Save nothing" is literal: if only the title or the metadata differs, the row keeps
  the old values.

## QA cases

| Case | Test |
|---|---|
| Layout and Unicode form do not count, words do | `tests/unit/core/test_content_hash.py` |
| Migration copy and live function agree | same file |
| Same text writes nothing (row version stays) | `test_document_upsert.py` |
| Same text of another tenant is a new document | same file |
| Row without a hash is updated once | same file |
| Two Celery fetches over mocked HTTP: same, then changed | `test_fetch_task_sejm.py` |
| Upgrade fills old rows, downgrade keeps them | `test_migration_content_hash.py` |

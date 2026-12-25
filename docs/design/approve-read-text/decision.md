# Decision: approve only the text that the admin has read

## Requirements

- An approval names the text that the page showed. If the stored text is another one, nothing
  is written: no status, no area, no audit row.
- This holds when a fetch and an approval run at the same time.
- The page then says that the text changed, shows the new text and asks for a new approval.

Non-goals: reject, approval of procedures, a change of the title or the metadata only.

## Design

**The marker** is the SHA-256 of the exact text (UTF-8, 64 hex digits). The page computes it with
`core.content_hash.text_digest` from the text it shows. The database computes it from the stored
text, as `mark_processed` does for the index.

`legal_document.content_hash` is not used. It ignores layout, so it does not name the exact text.
It can also be NULL or old for a row written with plain SQL.

**The database** decides. `approve_document` locks the row, compares the text, and then changes the
status, in one transaction. The lock is `FOR NO KEY UPDATE`: it stops a fetch and a reject, but not the
insert of a chunk. A fetch takes the same row lock. So a fetch that is first gives
`changed`. A fetch that is second sets `needs_review` again, as today.

The function without the marker is dropped. An overload would leave a way to approve unread text.

**The page** reads the row on each run, so the text can also change between two clicks.

- The page keeps the id and the marker of the last text it showed. It stores them after the text is
  on the page. A click on "Approve" counts only when they match the row that this run read.
- The open approval keeps its own marker, and that marker goes to the store. A later read never
  replaces it. If the row has another text, the page drops the approval, also after a visit to
  another document.
- The message stays with the new text until the admin approves it or leaves the document. So a
  double click cannot hide it.
- A new text can move the document to another page of the list. The page then says that
  nothing was approved.

The database check covers the time between the last read and the write.

## Contract

| Call | Result | Errors |
|---|---|---|
| `text_digest(text)` | 64 hex digits | none |
| `store.approve(document_id, area=None, *, expected_hash)` | none; status, area and one audit row in one transaction | new `StoreDocumentTextChangedError` (holds the id only); as before `PrincipalRequiredError`, `ValueError`, `StoreDocumentNotFoundError` |
| `public.approve_document(p_id, p_area, p_actor, p_hash)` | `approved`, `unchanged`, `changed` or `missing` | database errors |

- `expected_hash` has no default, so no caller can leave it out. A wrong or NULL marker gives `changed`.
- `unchanged` means: the row is approved already and has this text. An approved row with another
  text gives `changed`.

## Rejected options

- Compare in the page only: a fetch can still run between the read and the write.
- Compare the stored `content_hash`: see above.
- Compare `last_updated`: a fetch sets it from the payload, so two texts can have one value.
- A version number for the text: needs a new column and a rule for each writer.

## Limits

- The page shows the first 100,000 characters. It says so again at the approval question. The marker
  covers the full text, so a change after that point also stops the approval. That the admin reads
  the rest at the source is not checked.
- `save_document` and `update_document` can still replace the text of an approved row and keep its
  status. No page or task calls them; only the demo seed calls `save_document`.

## QA cases

| Case | Test |
|---|---|
| Python and database give one marker, also for Polish letters and line breaks | `test_document_approve.py` |
| Same text: approved, one audit row | same file |
| New text, layout-only change, approved row with another text: `changed`, nothing written | same file |
| A fetch holds the row lock while an approval of the old text waits | `test_save_reject_lock.py` |
| An approval holds the row lock while a fetch of a new text waits | same file |
| An approval waits for a reject: not found, no approve row | same file |
| Migration up, down and up: one function, its owner and grants | `test_document_review_audit.py` |
| Text changes before "Approve", before "Confirm", during the write and during a visit to another document; the document leaves the page | `test_documents_page.py` |
| Admin sees the message and the new text in a browser | `tests/e2e/test_documents.py` |

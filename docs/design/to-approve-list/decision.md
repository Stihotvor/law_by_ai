# To approve list

Task 5 of `docs/design/ui-design-book/tasks.md`. Decision 6 of the design book: an admin has one
list for procedure drafts and documents; law wordings can be opened there, not approved.

## What changes

| Page | Before | After |
| --- | --- | --- |
| To approve (new, admins) | | Drafts, waiting documents and marked wordings in one list |
| Wordings to review | A table of marked wordings | Removed; To approve holds them |
| Procedures | Drafts list, approval, upload, history | Upload and history stay; drafts and approval move |
| Documents | Approve, Reject, Delete | Delete stays for an approved document. A waiting document has a button that opens it in To approve |

Upload stays on Procedures until the menu task decides the place of "add" actions.
No store, service or database change.

## The page

- Title, then a segmented control: All (n), Procedures (n), Documents (n), Law wordings (n).
  All is the default, and a cleared selection means All.
- Rows in All: procedures, then documents, then wordings. 20 rows a page, Previous and Next.
  Each row is a short name, its kind and one fact, and an outlined Review button. A draft row
  takes its title from `get_revision` (at most 20 calls a page); if that fails, the slug shows.
- 100 drafts (the cap of `list_drafts`) show as "100+". Pages past `MAX_OFFSET` documents are
  not asked from the store, so wordings stay reachable. The page is clamped after removals.
- Review shows the one item in place of the list, with "Back to list" as a link.
  - Procedure draft: YAML, changes from the current revision, history, Approve draft.
  - Document: the detail and text of Documents, Approve (filled) and Reject, each with its confirm step.
  - "Approve draft" is the filled button. The wording view keeps the warning that the list of
    uncertain wordings is not complete.
  - Law wording: the values of the old table (law, article, start, end, why, set by), the official
    source and the link to Law on a date. No action.
- A message after an action shows above the list, such as "Document approved."
- An item that no longer waits shows "This item no longer waits for review." and the list link.

## Calls

| Call | Input | Output | Errors |
| --- | --- | --- | --- |
| `ProcedureService.list_drafts()` | admin principal | up to 100 drafts, newest first | store error: fixed text, the other kinds still show |
| `store.list_documents(status="needs_review", offset, limit)` | offset up to `MAX_OFFSET`, limit 1 to 20 | rows and total, own tenant and shared | any failure: fixed text, the other kinds still show |
| `store.law_version_store().under_review()` | none | all marked wordings of the newest builds | any failure: fixed text, the other kinds still show |
| `store.get_document(id)` | id of a listed row | document or `None` | `None`: "no longer waits" |
| `store.approve(id, area, expected_hash=)` | hash of the text shown; area or `None` | none | changed text: warn and show the new text; missing: message; other: fixed text |
| `store.reject(id)` | id | none | missing: message; other: fixed text |
| `service.approve_revision(slug, revision)` | as shown on the page | revision | gone, refused, store error: fixed texts |

A kind whose read failed shows no count, and All counts only what was read.

## Rules that must hold

- A document view, and each approve or reject, first requires that the re-read row still has
  status `needs_review`. So To approve cannot reject a document that another admin approved, or
  report an approval that did nothing. A race of milliseconds remains; closing it needs a
  database change.
- Documents and To approve keep their own session keys for the open action and the shown text.
- A missing session principal shows the sign-in text and stops. A failed list read of one kind
  does not stop the page.
- The filter has fixed options (counts only in the label) and, with the open item, is copied
  to a session key that is not a widget key.
- Without a tenant only the documents are left out. The documents search limit does not apply:
  the page takes no search text.

- The page is admin only (`_gated` and `require_admin`). Each write keeps `@admin_only`.
- Documents need a tenant in the session, as on Documents.
- A click on Approve of a text that the page had not shown is lost, and a text that changed while
  open gives the warning. `expected_hash` is the hash of the text on the page.
- The key of "Approve draft" holds all that the admin saw (slug, revision, time, current revision).
- Stored text is shown with `st.text` or `st.code`, never as markdown. Logs hold class names only.

## Code

- `ui/views/to_approve.py`: the list and the three review views. Replaces `ui/views/law_review.py`.
- `ui/components/document_view.py`: the document detail (`show_document`), used by Documents and
  To approve.
- `ui/components/document_review.py`: approve and reject on To approve, and the handoff from
  Documents. Deleting an approved document stays in `ui/views/documents.py`.
- `ui/components/procedure_review.py`: the draft review, history and comparison, moved from
  `ui/views/procedures.py`.
- The open item and the kind filter are session values, cleared when the user changes.
  Documents opens an item with `st.switch_page`.

The address `/law-review` is gone; an old link opens the first page.

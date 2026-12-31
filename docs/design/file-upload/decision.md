# Upload a file on the Fetch page

## Goal
An admin can upload one PDF, DOCX, text or image file. Its text is saved as a document that waits for review.
Today the page takes only an address or an id.

## Flow
1. The Fetch page has a second form, "Upload a file" (the page is for admins only).
2. The app checks the size and the suffix, puts the bytes in one Redis slot (`SET upload:slot NX EX 900`) and
   queues `save_upload(name, sha256)` with `expires=900`. A taken slot means "try again shortly". A failed
   send frees the slot. The app does not parse: it has less memory, no OCR and cannot write versions.
3. The worker reads the slot, compares the digest, frees it, reads the text (`DocumentFetcherAgent.parse_document`,
   so a scan goes to OCR) and saves it with `upsert_document_by_source_url`. The page polls as for a fetch.

## Choices
- Bytes: one Redis slot, not the task message. Redis has 32 MB and no disk; a slot is an atomic limit of one
  upload. Not chosen: S3 (no S3 settings in the app, cleanup), a staging table (migration).
- Size cap: 2 MB, on the widget and in the task. `server.maxUploadSize` becomes 3, because Streamlit enforces
  it on the upload request. The YAML widget on Procedures keeps 1.
- Formats: .pdf .docx .txt .png .jpg .jpeg, checked in the app and in the task.
- Identity: `source` = `upload`, `source_url` = `upload://file/<sha256>`. The same file is one document, so a
  rejected file stays rejected. A changed file is a new document.
- Such an address has no link. Citations accept exactly this form (and no other `upload://`), and the pages
  say "Source: uploaded file (no public link)".
- Title: the file name without suffix and control characters, at most 512; else "Uploaded file".
- Tenant: none, as every UI fetch, so the row is shared. The form says: everyone on this server can read the
  file after approval; the text stays in the version history after a rejection or delete; a scan goes to
  Mistral if the server uses that OCR.
- Errors are fixed result statuses. Soft and hard time limits above `OCR_TIMEOUT`. No failed-task row and no
  Retry, because the bytes are not kept.

## Tests first
Unit: the slot (taken, expired, wrong digest, freed on a failed send), each task outcome, the page, citations.
Integration: the task with real Redis and the real store. Browser: a file between 1 and 2 MB, then approve it.

## Approval
Opus architect, in place of Eugen: approved with the points above (2026-12-31).

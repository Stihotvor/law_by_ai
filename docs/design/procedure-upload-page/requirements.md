# Requirements: procedure upload page

Admins add and update curated procedures at runtime from a Streamlit page, without a PR. The page uses `ProcedureService.import_procedure` and shows the revision history of a procedure.

## Business Goals
- Who gains: an admin adds or fixes a procedure in the knowledge base without a code change or deploy.
- Why now: the knowledge base and its import function exist, and the bureaucracy assistant needs reviewed procedures.
- Decided by the owner: an upload goes live at once. A draft state is a separate decision and a non-goal here.
- Non-goals: draft and approval state, editing steps in a form, deleting procedures, a content view or diff of old revisions.

## Technical Constraints
- Stack: Streamlit page in `src/ui/pages/`, registered in `src/ui/app.py` for admins only, like `users.py` and `fetch.py`.
- The page calls `require_admin()` first. The service checks the admin principal again (`require_admin_principal`), so a non-admin stores nothing.
- The page holds no SQL. It uses `ProcedureService` through a `_service()` helper. The wiring needs an engine for `PostgresProcedureRepository`. The design must choose how the page gets that engine without a private attribute.
- Revision history needs a new read-only `list_revisions(slug)` on the `ProcedureRepository` port, the SQL adapter and `ProcedureService`. It returns revision number, actor and time, newest first. No migration is needed because `procedure_revision` has these columns and `lawbyai_app` has SELECT on it.
- Contract changes cross a module boundary, so the design gate applies (issue "Contract" section, architect review).
- Input limit: the parser rejects YAML over 256 KiB (`MAX_YAML_BYTES`). The page must not read a larger file into memory unchecked, and must not trust the `type` filter of `st.file_uploader`.
- Procedures are shared data (no `tenant_id`, no RLS). The page needs no tenant logic.
- Hard budget: 4-6 GB RAM. No new dependency.
- Quality gate: ruff check, ruff format --check, pyright, pytest, with coverage and mutation gates from CONTRIBUTING.md.

## Edge Cases
- Empty file, non-UTF-8 bytes, binary file, a file named `.yaml` that holds JSON or garbage.
- A file over 256 KiB.
- Malformed YAML, duplicate keys, non-mapping root: the error has no step key. The page shows a procedure-level error.
- A schema error in step N: the error shows the step key (or `steps[i]` when the key is bad). The page shows it by step.
- Re-upload of identical content: result "unchanged", same revision, no new row.
- First upload of a slug: result revision 1, changed.
- A step has a future `last_checked` date or a non-https `source_url`: validation error, nothing stored.
- Error text never repeats procedure content (the errors module already guarantees this). The page must show only the error text, not the raw file.
- A procedure with no revision rows (not possible after import, possible after manual DB edits): history shows an empty list, no crash.
- A non-admin user opens the page URL: "Admin role required." and no service call.
- Two admins upload the same slug at once: the repository lock serializes them. The page shows each result.

## Failure Modes
- Validation error: the page shows the error by step, stores nothing, keeps the page usable.
- `ProcedureStoreError` (database down, lock timeout 5 s): the page shows a short generic message with no SQL or content, and the admin can retry.
- `PrincipalRequiredError` (session lost): the page shows a sign-in message and calls `st.stop()`.
- Must survive: stored revisions are append-only, so a failed or wrong upload never changes older revisions. A wrong upload is undone by uploading the old YAML (new revision).
- The user never sees a stack trace, SQL, file content or internal path.

## Success Metrics
- Unit AppTest tests cover: non-admin blocked (0 service calls), valid upload (shows slug, revision, "new revision"), identical upload ("unchanged"), validation error by step key, procedure-level error without step, file over 256 KiB rejected before parse, non-UTF-8 file rejected, store error message. All pass.
- Integration test with the real repository: upload of the same YAML twice gives revision 1 then still 1 (unchanged), a changed YAML gives revision 2, and `list_revisions` returns 2 rows newest first with the actor and time.
- `list_revisions` returns at most 100 rows per call (the owner confirmed 100 newest, no paging) and 0 rows for an unknown slug.
- Coverage and mutation gates stay at the CONTRIBUTING.md thresholds on the new code. Quality gate: 0 ruff, 0 pyright errors.
- Upload of a 256 KiB valid file completes in under 2 seconds on the dev stack (measured once, not a CI gate).
- OPEN: none after the owner answers (live at once, save on button click, history shows metadata only).

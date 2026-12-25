# Requirements: procedures reader page and init seed

Source: the issue "feat(ui): procedures list and reader page, seed procedures in init" (found in UI testing, 2026-12-10).

## Business Goals
- R1. A fresh stack has the 3 seed procedures (PESEL, residence card, tax ID) without a manual step. The Ask page needs these rows.
- R2. A `user` can read each procedure: title, steps, official source link, last checked date and the office note.
- R3. An admin sees what is imported: title, slug, latest revision, last update, and the revision history of each procedure.
- Decided (owner, 2026-12-10): one Procedures page for all signed-in users. Admins also see the revision history and the upload form.
- Decided (owner, 2026-12-10): the page shows one fixed notice that the content is drafted by an AI and waits for the owner review. No schema change.

## Technical Constraints
- C1. The init program (`src/bootstrap/init_stack.py`) gets a new last step `procedures`, after `admin`. It logs `step=procedures result=created|exists` like the other steps, and uses the same retry and exit codes. It also logs `step=procedures skipped=<n>` (files skipped by the admin overwrite guard, no slug).
- C2. The seed logic now lives in `scripts/seed_db.py`, which is not in the runtime image. Move the reusable seed function into `src/` so that init and the script share one code path. The script stays a thin CLI.
- C3. The runtime image must contain `data/procedures/`. The Dockerfile runtime stage copies only `src`, `alembic.ini`, `migrations` and `.streamlit` now.
- C4. The seed runs as the admin principal `system:seed` through `ProcedureService`. Writes stay guarded by `require_admin_principal`.
- C5. `list_revisions` stays admin-only. `list_procedures` and `get_procedure` need no principal. The page must not call `list_revisions` for a `user`.
- C6. Page text from data (title, step text, office note) is shown as plain text, never as markdown with HTML. A link is shown only for an `https` URL (the model already enforces this).
- C7. Streamlit `AppTest` unit tests, following `tests/unit/ui/`. The quality gate: ruff, ruff format, pyright, pytest, coverage and mutation gates. `scripts/e2e.sh` before done, because the change touches `src/ui/`.

## Edge Cases
- E1. Re-run of init with identical files: no new revision, result `exists`.
- E2. A seed file changed since the last run, and the latest revision is by `system:seed`: a new revision is written, result `created`.
- E3. Some procedures already exist and some do not: result `created` (at least one write).
- E4. The data directory is missing or has no `*.yaml` in the image: the step fails with exit code 4 and a log line that names the cause class only.
- E5. One invalid file or a duplicate slug: nothing is written (the existing all-or-nothing check) and the step fails.
- E6. An empty procedure table: the page shows "No procedures yet." and, for an admin, the upload form.
- E7. A `user` opens the page: no upload form, no revision history, no `list_revisions` call.
- E9. The latest revision of a slug is by an admin (not `system:seed`): the file is skipped and counted. An admin upload survives init restarts.
- E8. A slug that disappears between list and select (deleted or renamed): the page shows "Procedure not found." and no error trace.

## Failure Modes
- F1. Postgres fails during the procedures step: the store error becomes `SeedError`, exit 4. Earlier steps already proved Postgres is up. A rerun of init recovers (written files give "unchanged").
- F2. A seed validation or store error: exit 4, `step=procedures result=failed error=<class>`. The log never holds file content or URLs.
- F3. A store error on the page: the fixed message "Procedure store error. Try again later." Only the exception class is logged.
- F4. Session loss during an admin action: "Session expired. Sign in again." and the script stops (existing behaviour).

## Success Metrics
- M1. Fresh stack: exactly 3 rows in `procedure` after init, and 3 revisions in `procedure_revision`.
- M2. Second init run: 0 new rows in `procedure_revision`, log `step=procedures result=exists`.
- M3. A `user` sees 3 procedures and 0 upload widgets. An admin sees 3 procedures, 1 upload form, and a history table per selected procedure.
- M4. Upload of a changed YAML as admin: the revision of that procedure goes up by 1.
- M5. Quality gate passes with 0 findings. Diff coverage and mutation score meet the CONTRIBUTING.md gates.

# Auto-review resolutions (plan phase, round 1)

Each line: finding, then the resolution. These lines bind the specs and `tasks.json`.

## Guard and seed
- G1. Guard vs E2/C1: requirements amended. E2 now has the skip case (E9). C1 adds the line `step=procedures skipped=<n>`. The step logs it itself, before `_run_step` logs the result.
- G2. Guard race (list_revisions, then save in a separate session): accepted risk. Init runs once at stack start. If an admin uploads in the same second, the seed revision lands on top. History shows it, and the admin uploads again. Not worth a port change now.
- G3. Guard order: `seed` runs `_check` first (all files, no write). Then inside `principal_context(SEED_PRINCIPAL)`, for each file in name order: read `service.list_revisions(slug)`. `[]` means import. Else read `revisions[0].actor` (newest first). If it is not `system:seed`, skip and count. Else `_import`.
- G4. `_check(files, today) -> dict[Path, str]` (file to slug). The guard uses that slug. `_import` still parses the text itself through the service.
- G5. Errors: `_import` and the guard wrap `ProcedureStoreError` as `SeedError` that names the file (unchanged rule). File names are repo-controlled and may appear in `SeedError`. The init log holds the class name only (`_run_step` behaviour). The CLI keeps its output format and adds one line `skipped=<n>`.
- G6. `seed` returns frozen `SeedReport(results: tuple[ImportResult, ...], skipped: int)`.

## Init step
- I1. Postgres down: a store error during the seed becomes `SeedError`, so the step exits 4, not 3. Requirement F1 is amended. Postgres is already proven up by the schema, tenant and admin steps. A rerun of init recovers.
- I2. One clock: the step takes `today = date.today()` once and builds `ProcedureService(store.procedure_repository(), today=lambda: today)`.
- I3. `run(..., procedures_dir: Path | None = None)`. `None` means `PROCEDURES_DIR`.
- I4. `PostgreSQLStore.procedure_repository()` exists (`src/plugins/relational_db/postgres.py`). Add it to the init `Store` protocol only. Copy its documented errors.
- I5. Dockerfile: add the COPY line after the `migrations` COPY in the runtime stage. Update the `init_stack.py` module docstring step list.

## Summary model
- S1. `updated_at` is `NOT NULL` with `server_default now()` (migration `11728fef4f4a`). Type it `datetime`.
- S2. Real test files: `tests/unit/plugins/test_postgres_procedures.py`, `tests/integration/test_procedure_repository.py`. Places that build `ProcedureSummary` and must be updated: `tests/fakes/procedures.py`, `tests/unit/core/procedures/test_procedure_service.py`, `tests/unit/core/procedures/test_models_parse.py`, `tests/unit/agents/bureaucracy_assistant/test_lexical_retriever.py`.

## Page
- P1. Replace `require_admin()` (the page body call) with `user = require_auth()`. Branch on `is_admin(user["role"])` from `core.security.rbac`. Update the admin-only page docstring. Reuse `_show_history`, `_upload_form`, `_HISTORY_ERROR`. `tests/unit/ui/test_procedures_page.py` is modified, not created.
- P2. AppTest data: the fake repository from `tests/fakes/procedures.py`, loaded with the 3 files in `data/procedures/`. The 3-procedure check on a live stack belongs to the verify phase (`scripts/e2e.sh` and the issue test steps). T4 does not depend on T3.
- P3. Add done checks: C6 (data text with markdown or HTML shows as plain text) and F3 (store error shows the fixed message).

## Tests
- T-1. `tests/unit/test_seed_procedures.py` moves to `tests/unit/core/procedures/test_seed.py`. `tests/unit/agents/bureaucracy_assistant/test_seed_procedures.py` is a different guard (citations over seed data) and stays.
- T-2. T3 done checks add E4 (missing directory, no YAML: exit 4) and E5 (one invalid file: nothing written, exit 4).

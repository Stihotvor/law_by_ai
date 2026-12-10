# Decision: procedures reader page and init seed

## Overview
A fresh stack must hold the 3 seed procedures. Every signed-in user must be able to read them. Admins must see what is imported and its history. This record picks Alternative A from `brief.md`. The seed code moves into `src/`, the init program gets a `procedures` step, the runtime image gets `data/procedures/`, and the Procedures page serves all users with admin parts gated by role.

## Goals and Non-Goals
Goals: R1-R3 and M1-M5 of `requirements.md`.
Non-Goals: a review-state field, edit or delete of procedures, search, RLS or role changes, a draft state, pagination of the list.

## Technical Plan
1. **Seed module.** `src/core/procedures/seed.py` gets the whole reusable part of `scripts/seed_db.py`: `SeedError`, `SEED_PRINCIPAL` (`system:seed`, admin), `_read`, `_check`, `_import` and `seed(directory, service, today)`. `seed` returns a frozen `SeedReport` with `results: tuple[ImportResult, ...]` (imported files) and `skipped: int` (files skipped by the overwrite guard). The caller builds the service with the same `today` (unchanged rule). `scripts/seed_db.py` keeps `DATA_DIR`, `build_engine`, `build_service` and `main`, and imports the rest.
2. **Admin overwrite guard.** Before an import, `seed` reads the latest revision actor of the slug through `service.list_revisions(slug)` (the seed runs as admin). If a revision exists and its actor is not `system:seed`, the file is skipped and counted. Reason: an admin upload must survive every init restart. The init log shows the count `skipped=<n>`, with no slug or content. The CLI prints the same count.
3. **Init step.** `init_stack.run` adds a last step `("procedures", ..., PG_DOWN)` after `admin`. The step builds `ProcedureService(store.procedure_repository())` and takes `today = date.today()` once, builds the service with `today=lambda: today`, and calls `seed(procedures_dir or PROCEDURES_DIR, service, today)`. `PROCEDURES_DIR` follows the `MIGRATIONS` pattern: `Path(__file__).resolve().parents[2] / "data" / "procedures"`. This is `/app/data/procedures` in the image and the repo folder locally. `run` takes `procedures_dir: Path | None = None` for tests. The step runs on `PostgreSQLStore`, so it uses the app role `lawbyai_app` (`POSTGRES_URL`), never the owner role. Procedure tables are shared and have no RLS, so no tenant context is needed. Result: `created` if any `ImportResult.changed`, else `exists`. A `SeedError` maps to exit 4 through `_run_step`. The step logs `step=procedures skipped=<n>` itself. The log line holds the class name only.
4. **Partial writes.** Each import is its own transaction. A store error after the first file leaves earlier files written. The step fails with exit 4. The next init run imports the rest, and the written files give "unchanged". Retry is the intended recovery.
5. **Store protocol.** The init `Store` protocol gets `procedure_repository() -> ProcedureRepository`. The unit test fakes in `tests/unit/bootstrap/` get an in-memory repository.
6. **Image.** The Dockerfile runtime stage gets `COPY --from=builder --chown=appuser:appuser /app/data/procedures /app/data/procedures`. A unit test reads `docker/Dockerfile` and asserts that the runtime stage copies `data/procedures`, because the test and dev stages copy the whole repo and cannot catch the gap.
7. **Summary model.** `ProcedureSummary` gets `revision: int` and `updated_at: datetime`. `PostgresProcedureRepository.list()` selects the two existing columns. No migration. Users see revision and update time. The actor stays admin-only.
8. **Page.** `src/ui/app.py` moves the Procedures page out of the admin block, so every signed-in user sees it. `src/ui/pages/procedures.py` calls `require_auth()`, then shows:
   - the fixed notice: "These procedures were drafted by an AI and wait for the owner review. Verify with the office before you act.",
   - a table of title, slug, revision and updated time, or "No procedures yet.",
   - a select box of titles, and for the selected slug the steps: title, step text, office note, last checked date, and the source link. Data text is shown with `st.text` or escaped, never as raw markdown. "Procedure not found." if `get_procedure` returns `None`.
   - Admin only (`is_admin(role)`): the revision history of the selected slug, then the upload form. The import keeps `require_admin_principal` in the service.
   A `user` never triggers `list_revisions`.

## Alternatives Considered
- A (chosen): move the seed into `src/`, call it from init. One code path, no subprocess. Gives up: `src/` holds a path to repo data outside `src/` (same as `MIGRATIONS`).
- B: init runs `scripts/seed_db.py` as a subprocess. Rejected: a second process, engine and settings read, exit codes parsed from a child, and `scripts/` in the image.
- C: Alembic data migration. Rejected: runs once per schema version, so changed YAML never lands. It also bypasses `ProcedureService` and runs as the owner role.
- Two pages instead of one: rejected by the owner (2026-12-10).
- Admin list from `list_revisions` per row: rejected. It makes N+1 calls and is admin-only.

## Detailed Implementation
- `src/core/procedures/seed.py` (new): seed logic and the admin overwrite guard (items 1, 2).
- `src/core/procedures/__init__.py`: export `seed`, `SeedError`, `SEED_PRINCIPAL`.
- `scripts/seed_db.py`: keep only the CLI. Print the skipped count.
- `src/core/procedures/models.py`: two fields on `ProcedureSummary` (item 7).
- `src/plugins/relational_db/procedures.py`: `list()` selects `revision` and `updated_at`.
- `src/bootstrap/init_stack.py`: `PROCEDURES_DIR`, the `Store` protocol method, the `procedures` step, and the `procedures_dir` argument. Update the module docstring step list.
- `docker/Dockerfile`: one COPY line in the runtime stage.
- `src/ui/app.py`: page available to all signed-in users.
- `src/ui/pages/procedures.py`: reader view, admin history and upload.
- Tests: move `tests/unit/test_seed_procedures.py` to cover `core.procedures.seed` and add the overwrite guard cases. `tests/integration/test_seed_db.py` keeps the CLI path. New init step tests in `tests/unit/bootstrap/`, including create, exists, skipped admin upload and exit 4 on `SeedError`. The Dockerfile test. Page tests with `AppTest` for `user` and `admin`. A repository test for the new summary fields, and an integration test of the init step with a real Postgres.
- `docs/`: update the init steps list where the docs name them.

## Risks and Mitigations
- Guard race: an admin upload in the same second as init can be overwritten. Accepted. History shows it, and the admin uploads again.
- After an admin upload, later repo YAML changes for that slug never land. Mitigation: the `skipped=<n>` log line. A slug-level report is a follow-up.
- Partial writes on a store error: each file is its own transaction. A rerun of init completes the seed.
- Init cost: one `list_revisions` call per file (3 files). Negligible.
- Unreviewed AI content is shown to users: the fixed notice on the page, and the office note on each step.
- Postgres fails mid-seed: exit 4, not 3 (the store wraps the error). Earlier steps proved Postgres is up.

Review resolutions that bind the specs are in `review.md`.

## Contested review findings
- Clock dependence: contested. `Step._not_in_future` rejects only dates after `today`. Time moving forward cannot make a valid file invalid.
- K3 serves only admins: contested. The issue asks users to read procedures, and the list shows revision and update time to all users without the actor.

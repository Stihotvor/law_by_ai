# Brief: procedures reader page and init seed

Size: M (no new service, no data model change, one new module, two edited entry points, one edited page).

## Overview
A fresh stack has no procedures, and users have no page to read them. The seed code exists, but only in `scripts/seed_db.py`, which is not in the runtime image. The Procedures page is admin-only and shows only an upload form.

## Analysis
- `scripts/seed_db.py` holds `seed(directory, service, today)`: check every file, then import as `system:seed`. It is tested by `tests/unit/test_seed_procedures.py` and `tests/integration/test_seed_db.py`.
- `init_stack.run` holds a tuple of steps `(name, callable -> "created"|"exists", transient errors)`. `_run_step` logs and maps errors to exit codes. The `Store` protocol is the seam for tests.
- `PostgreSQLStore.procedure_repository()` already gives the repository on the store engine (the page uses it).
- `ProcedureService.list_procedures()` and `get_procedure()` need no principal. `list_revisions()` needs admin.
- `ProcedureSummary` has slug and title only. It has no latest revision and no update time.
- The runtime image has no `data/`.

## Goals vs. Non-Goals
Goals: seed in init (idempotent), one Procedures page for all users with list and step view, admin history and upload on the same page, fixed AI-draft notice, image contains the seed data.
Non-Goals: a review-state field in the schema, edit or delete of procedures, search or filters, changes to RLS or roles, a draft state.

## Alternatives Weighed
### A. Move `seed` into `src/core/procedures/seed.py`, init calls it (chosen)
- Mechanism: the module moves with its tests. `scripts/seed_db.py` keeps only `main` (engine, service, exit codes). Init adds step `procedures` that builds a service on `store.procedure_repository()` and maps "any changed" to `created`, else `exists`. The Dockerfile copies `data/procedures`.
- Trade-off: one code path for CLI and init. The data directory path becomes a constant in `src/` that points outside `src/` (`/app/data/procedures`).
- Fails when: the image lacks the directory. The step then fails with exit 4, which is visible in the init log.

### B. Init runs `scripts/seed_db.py` as a subprocess
- Mechanism: copy `scripts/` and `data/` into the image, call the script with `subprocess`.
- Trade-off: no code move, but a second process, a second engine, a second settings read, and exit codes parsed from a child. Tests need a subprocess fake.
- Fails when: the child prints secrets in a traceback, or the script path changes. Harder to trace.

### C. Seed in an Alembic data migration
- Mechanism: a migration inserts the YAML rows.
- Trade-off: runs once per schema version only, so a changed YAML never lands. It bypasses `ProcedureService` and the revision actor, and runs as the owner role.
- Fails when: the seed files change after the migration ran. Breaks the append-only revision rule.

### Page shape (owner decided: one page)
- One page, role-gated: less code, one test file. Risk: a role check bug shows admin parts to a user. Mitigation: unit test E7 asserts no upload widget and no `list_revisions` call for `user`.
- Two pages: clearer split, but duplicated list and step code.

## Key Decisions
- K1. Alternative A. The seed function moves to `core.procedures.seed`. The CLI stays for local use.
- K2. Init step result: `created` if any import wrote a new revision, else `exists`.
- K3. `ProcedureSummary` gets `revision: int` and `updated_at: datetime`. The `procedure` table already has both columns, so the repository `list()` query only selects two more columns. No migration. The list shows title, slug, revision and updated time for all users (no content, no actor). The actor stays in the admin-only history. Rejected: `list_revisions(slug)[0]` per row (N+1 calls, admin-only, so a user could not see the revision).
- K4. The page moves from the admin nav block to the nav for all users. The upload and history run only after `is_admin(role)`, and the import still checks `require_admin_principal`.
- K5. A fixed notice: "These procedures were drafted by an AI and wait for the owner review. Verify with the office before you act."

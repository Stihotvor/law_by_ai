# Requirements: atomic seed ownership guard

Source: the procedures reader and seed PR left a race open. The seed reads the
newest revision (`_admin_owns` in `src/core/procedures/seed.py`), then imports in a
second transaction (`PostgresProcedureRepository.save`). An admin upload that
commits between the two calls is overwritten by the seed. The revision history
keeps the admin revision, but the current content is the seed content again.

## Business Goals
- An admin upload always wins over the seed, also when both run at the same time.
- The seed keeps its current visible behaviour: it imports files that the seed owns
  or that are new, skips files whose newest revision has another actor, and reports
  the skip count.
- The upload page and the reader page do not change.

## Technical Constraints
- The ownership check and the write run in one database transaction, under the row
  lock that `_lock_row` already takes (`INSERT ... ON CONFLICT DO UPDATE` locks the
  `procedure` row until commit).
- Core (`src/core/procedures/`) keeps only the `ProcedureRepository` port. No session,
  transaction or SQL leaks into core.
- The actor still comes from the request principal (`require_admin_principal`),
  never from an argument. The admin check stays in `ProcedureService`.
- `ProcedureService.import_procedure` validation stays the same: the same parse,
  the same errors (`PrincipalRequiredError`, `ProcedureValidationError`,
  `ProcedureStoreError`).
- No schema change and no migration: `procedure_revision.actor` already holds the
  data the check needs.
- The lock timeout (SQLSTATE 55P03) maps to `ProcedureStoreError` as today.
- Remove the separate read in `_admin_owns`, so no second code path does the check.

## Edge Cases
- New slug (no row, no revision): the seed imports it at revision 1.
- Newest revision by `system:seed`, same content: no write, `changed` false.
- Newest revision by `system:seed`, new content: the seed writes the next revision.
- Newest revision by an admin: the seed writes nothing and counts the file as
  skipped, also when the content is equal (the owner check runs first).
- Admin upload and seed start together on the same slug: the one that locks the row
  first runs to commit. If the admin commits first, the seed sees the admin
  revision under the lock and skips. If the seed commits first, the admin upload
  then writes the next revision. Either way the newest revision is the admin one.
- Two seed runs at the same time: the second waits for the lock, then sees equal
  content and writes nothing.
- An admin upload never checks ownership: it writes whenever the content changed
  (equal content writes nothing, as before). An admin may replace a
  seed revision or another admin revision.

## Failure Modes
- Lock wait passes `lock_timeout` (5 s): `ProcedureStoreError`, nothing written, the
  seed stops with `SeedError` naming the file (as today).
- Database error inside the guarded write: rollback, `ProcedureStoreError`.
- A skip must not leave a half-written row or commit the lock upsert: `save` rolls
  back on a skip with its own branch (today `_write` never commits, and `save`
  commits only on `changed`).

## Success Metrics
- An integration test against PostgreSQL holds the row lock in a second
  transaction (a deterministic barrier: the test asserts that the seed waits),
  commits an admin revision, then lets the seed run: the newest
  revision stays the admin revision, and the seed reports one skip.
- Unit tests cover new, seed-owned equal, seed-owned changed and admin-owned slugs.
- The quality gate passes: ruff check, ruff format --check, pyright, pytest, and
  the CI mutation gate.

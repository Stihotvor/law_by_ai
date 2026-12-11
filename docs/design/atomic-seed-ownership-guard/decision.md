# Decision: atomic seed ownership guard

## Overview
The seed checks ownership and writes in two transactions, so a concurrent admin
upload can be overwritten. This decision moves the check into the write
transaction, under the row lock that `PostgresProcedureRepository.save` already
takes. Recommended option: an owner flag on the existing write (brief option A).

## Goals and Non-Goals
Goals: one transaction and one row lock for the check and the write; the seed
skip count stays as today; one code path for the check.
Non-Goals: no change to the admin upload, the schema, the RLS, the roles, the
reader page; no retry on a lock timeout.

## Technical Plan
Contract (checked against `ProcedureService.import_procedure` validation):

- `ImportResult` gets `skipped: bool = False`. `skipped=True` implies
  `changed=False`. `revision` is then the current revision of the row.
- `ProcedureRepository.save(procedure, actor, *, only_if_owner: bool = False) -> ImportResult`
  - Inputs: a parsed `Procedure` (already valid), the actor email from the
    service, the flag.
  - With the flag: after the lock and before the content compare, if the newest
    revision exists and its `actor` differs from *actor*, return
    `ImportResult(slug, revision=current, changed=False, skipped=True)` and roll
    back. No newest revision (new slug) or same actor: continue as today.
  - Without the flag: behaviour as today.
  - Errors: `ProcedureStoreError` on a database failure or a lock timeout
    (55P03); nothing written.
- `ProcedureService.import_procedure(text, *, source=DEFAULT_SOURCE, only_if_owner=False) -> ImportResult`
  - The admin check and the parse run first, unchanged. The same errors:
    `PrincipalRequiredError`, `ProcedureValidationError`, `ProcedureStoreError`.
  - It passes the flag to `save`. The actor stays the principal email.
- `import_procedure_bytes` does not get the flag (the upload page never guards).
- `seed()` calls `import_procedure(text, source=path.name, only_if_owner=True)`.
  A result with `skipped=True` adds 1 to `skipped`, is not added to `results`,
  and logs one info line with the slug. `_admin_owns` is deleted.

Why A: it uses the lock that exists, keeps core free of sessions, needs no
migration, and keeps one write path and one return type.
What it gives up: the rule is fixed as "write only if the same actor wrote
last"; a different rule needs a new parameter later. The flag is public on the
service, so any admin caller can pass it (harmless: it can only write less).

## Alternatives Considered
- A2. Separate `save_if_owned` returning `ImportResult | None`: two write paths,
  a `None` with no reason, a new method in every fake. Rejected in review.
- B. Transaction handle exposed to core: core would control a session, and a
  caller that forgets the context brings the race back silently.
- C. Database trigger: needs a migration, puts the seed email in SQL, and turns
  a normal skip into an error that the adapter decodes by SQLSTATE.

## Detailed Implementation
- `src/core/procedures/models.py`: add `skipped: bool = False` to `ImportResult`,
  with a `model_validator(mode="after")` that raises `ValueError` (a
  `pydantic.ValidationError` for the caller) for `skipped=True` with `changed=True`.
- `src/core/procedures/ports.py`: add `only_if_owner` to `save`; update the
  docstring ("the actor does not count" holds only without the flag).
- `src/plugins/relational_db/procedures.py`: `_latest_state` becomes
  `_latest_state(session, procedure_id, content) -> tuple[_Latest, str | None]`
  (state and newest actor, one row query, `None` actor when no revision);
  `_write` takes `only_if_owner` and runs, in this order: lock, latest state,
  owner check (only with the flag), content compare, write; `save` takes the flag and rolls back when
  `changed` is false (a skip included, with its own branch, no commit). The
  `save` docstrings (adapter and port) name the owner skip. Update
  the module docstring order list with the new step.
- `src/core/procedures/service.py`: add `only_if_owner` to `import_procedure`;
  the service always calls `save(procedure, actor, only_if_owner=...)`, and
  `import_procedure_bytes` passes `False`.
- `src/core/procedures/seed.py`: delete `_admin_owns`; `_import` passes the
  flag; `seed()` counts skips from results; add the module logger and the skip
  log line `_log.info("seed skipped %s: newest revision by another actor", slug)`
  (slug only, no actor email); update the module docstring.
- Fakes, all in T1 so T1 passes pyright and the unit suite alone:
  the fake in `tests/unit/core/procedures/test_seed.py` models the owner rule
  (its `preload` also stores the content, so "admin-owned, equal content" can be
  built; with the flag and another newest actor it returns `skipped=True`);
  `tests/fakes/procedures.py` (its `save` raises `NotImplementedError` today),
  `tests/unit/bootstrap/fakes.py`, `tests/unit/core/procedures/test_procedure_service.py`,
  `tests/unit/core/procedures/test_service_bytes.py` and
  `tests/unit/ui/test_procedures_page.py` accept the flag and record it (they
  do not model the rule).
- `tests/procedure_owner_cases.py` (new, plain data): the shared owner-rule
  cases (new slug, same actor equal, same actor changed, other actor equal,
  other actor changed, flag off with other actor) with the expected
  `changed`, `skipped` and revision. `tests/unit/core/procedures/test_seed.py`
  (against its fake) and `tests/integration/test_procedure_repository.py`
  both import it with
  `pytest.mark.parametrize`.
- Tests: unit tests for the service flag, the model validator and the seed
  (new, seed-owned equal, seed-owned changed, admin-owned equal and changed);
  integration tests in `tests/integration/test_procedure_repository.py` for the
  flag rules and the rollback on skip; race integration tests in which a raw
  session runs `_write` as the admin and holds the commit (it cannot use `save`,
  which commits at once), the seed waits (barrier: a `pg_locks` check that
  accepts a row lock wait or a transactionid wait), then the admin commits
  within the 5 s lock timeout and the seed skips. Two cases: an existing slug
  (row lock) and a brand-new slug (unique index wait). A negative control
  rebuilds the old order inside the test (T2 deletes `_admin_owns`): it reads
  `list_revisions` on a separate session, the holder then commits the admin
  revision, then it calls `save(..., only_if_owner=False)`; it asserts that the
  admin content is overwritten. One lock-timeout test (seed stops with `SeedError`).

## Risks and Mitigations
- Fakes drift from the SQL rule: `tests/procedure_owner_cases.py` runs against
  the fake and the PostgreSQL adapter.
- The race test is flaky: it uses an explicit barrier (thread event plus
  `pg_locks` wait check), never a sleep.
- The lock-timeout test is slow: `save` sets `lock_timeout` with `SET LOCAL`,
  which overrides any session value. `_SET_LOCK_TIMEOUT` is built from
  `LOCK_TIMEOUT` at import, so the test patches `_SET_LOCK_TIMEOUT` itself
  (`monkeypatch.setattr` with `SET LOCAL lock_timeout = '200ms'`).

## Reconcile notes
- Brief and decision agree on option A, the owner-first order, the explicit
  rollback, and the log line. No contradiction found.
- dba review: approved the lock and visibility reasoning; its three test plan
  findings (new-slug race, `SET LOCAL` override, raw holder session) are applied.
- Review round 1 (design, readiness): F1-F7 applied. F8 contested: the
  mutation gate runs in CI only, on the PR, not per task (CONTRIBUTING.md);
  T3 holds it as a PR-level done condition.
- Spec review round 1: F1-F10 accepted. The race test reuses the deadline
  poll of `tests/integration/test_store_actor_lock.py` for the `pg_locks`
  barrier (`locktype IN ('tuple','transactionid') AND NOT granted`, pid filter).
- Build T2: `tests/unit/bootstrap/test_init_procedures.py` relies on the owner
  rule, so `tests/unit/bootstrap/fakes.py` models the rule too (not only the
  flag), and the `flaky` wrapper in that test takes `only_if_owner`. Test-only
  change; the design is unchanged.

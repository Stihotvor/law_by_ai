# Spec review round 1 (to apply)

Decision.md is updated with the answers. Apply each item to the named spec.

- T3: patch `_SET_LOCK_TIMEOUT` with `monkeypatch.setattr(procedures, "_SET_LOCK_TIMEOUT", text("SET LOCAL lock_timeout = '200ms'"))`. Remove "or `LOCK_TIMEOUT`".
- T1: add to Files: tests/unit/core/procedures/test_seed.py, test_procedure_service.py, test_service_bytes.py, tests/unit/ui/test_procedures_page.py, tests/procedure_owner_cases.py. Give the new `save(self, procedure, actor, *, only_if_owner: bool = False) -> ImportResult` signature for each fake.
- T1: only the test_seed.py fake models the owner rule (its `preload` stores content; flag plus other newest actor returns `skipped=True`). tests/fakes/procedures.py keeps `NotImplementedError` and only takes the new signature. Remove any claim that the shared table runs against tests/fakes/procedures.py.
- T1: shared table `tests/procedure_owner_cases.py`: a tuple of frozen dataclass records (name, newest_actor or None, same_content, flag, expected changed, expected skipped, expected revision delta). Used with pytest.mark.parametrize in tests/unit/core/procedures/test_seed.py (fake) and tests/integration/test_procedure_repository.py.
- T1: `_latest_state(...) -> tuple[_Latest, str | None]`, one row query. Order in `_write`: lock, latest state, owner check (only with flag), content compare, write. The existing `else: session.rollback()` in `save` covers a skip, because a skip has `changed=False`. `ImportResult` validator: `@model_validator(mode="after")` raises ValueError when skipped and changed; the test expects `pydantic.ValidationError`.
- T2: the service always calls `save(procedure, actor, only_if_owner=only_if_owner)`. `import_procedure_bytes` passes False, and its test asserts the recorded keyword is False.
- T2: the caplog assertion for `seed skipped <slug>: newest revision by another actor`, logger `core.procedures.seed`, level INFO.
- T3: negative control as a test-local helper: `list_revisions` on a separate session, the holder commits the admin revision, then `save(..., only_if_owner=False)`. Assert the newest actor is `system:seed` and the admin content is gone.
- T3: harness: name the fixtures reused from tests/integration/conftest.py (read it), the YAML source (data/procedures/ or a small inline YAML), `ProcedureService(repo, today=lambda: <fixed date>)`, and the admin holder sequence: Session with READ COMMITTED, `SET LOCAL lock_timeout`, then `procedures._write(session, procedure, "admin@example.test")`, no commit until the barrier passes.
- T3: barrier SQL: `SELECT 1 FROM pg_locks WHERE locktype IN ('tuple','transactionid') AND NOT granted AND pid = <seed pid>`; expected locktype: tuple or transactionid for an existing slug, transactionid for a new slug. Reuse the deadline poll pattern of tests/integration/test_store_actor_lock.py.
- T3: the mutation gate is PR-level and CI only (scripts/mutation_score.py). Say so; do not list it as a per-task gate.

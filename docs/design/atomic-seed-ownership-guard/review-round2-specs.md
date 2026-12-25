# Spec review round 2 (to apply)

- T3: barrier. The seed pid is not reachable (save opens its own Session). Get the holder pid with `SELECT pg_backend_pid()` in the holder session (as in tests/integration/test_migration_lock.py). Wait on `pg_stat_activity` for a row with `pid <> <holder pid>`, `wait_event_type = 'Lock'` and `query ILIKE '%procedure%'`. Remove the `pg_locks ... pid = <seed pid>` query.
- T1: fix the signature `_write(session, procedure, actor, *, only_if_owner: bool = False) -> ImportResult`. T3 calls `procedures._write(session, procedure, "admin@example.test")` (flag default False).
- T3: copy `_wait_until_blocked` and `_start` from tests/integration/test_store_actor_lock.py as test-local helpers, with `_BLOCK_TIMEOUT_S = 10.0` and `_BLOCK_POLL_S = 0.05`.
- T3: import `OwnerSql` from `users_helpers` for the `owner_sql` fixture. Cleanup deletes the `procedure_revision`, `procedure_step` and `procedure` rows by slug as the owner role (`lawbyai_app` has no DELETE).
- T3: the holder sequence runs `session.execute(procedures._SET_LOCK_TIMEOUT)`. In the lock-timeout case, after the holder rolls back, assert through `owner_sql` that the revision count and the newest actor did not change.
- T3: negative control assertion: `repository.get(slug)` equals the seed content and `list_revisions(slug, 1)[0].actor == "system:seed"` (the admin revision row stays in history).
- T1: the fake `preload(self, slug: str, actor: str, content: dict[str, Any] | None = None)` in tests/unit/core/procedures/test_seed.py.
- T2: the caplog scenario starts with `caplog.set_level(logging.INFO, logger="core.procedures.seed")`.
- T2: `import_procedure_bytes` keeps its current line; the default `False` of `import_procedure` flows to `save(..., only_if_owner=False)`.

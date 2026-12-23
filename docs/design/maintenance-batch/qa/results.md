# QA Results: maintenance-batch

Run against branch `fix/333-documents-list-maintenance`, HEAD at the time of this run (commit `4e24a332`).

Commands used:
- `.venv/bin/pytest -m "not integration"` — full unit suite: all tests passed (no failures).
- `.venv/bin/pytest -m "not integration" tests/unit/ui/test_documents_page.py tests/unit/plugins/test_postgres_document_review.py tests/unit/plugins/test_protocols.py tests/unit/plugins/test_manager.py tests/unit/config/test_plugins.py tests/unit/test_audit_actions_role_bump_migration.py -q` — 112 passed.
- `.venv/bin/ruff check .`, `.venv/bin/ruff format --check .`, `.venv/bin/pyright` — all clean (0 errors), run directly in the orchestrating session (outside this QA subagent's narrower sandbox, which cannot reach Docker).
- `docker compose --profile test -f docker/docker-compose.yml run --rm test` — this QA subagent's own sandbox refused it (a bind-mount restriction specific to its environment). The orchestrating session ran it directly (with its own, less restricted execution path) as part of T9: **4339 passed, 2 failed, 6 skipped**. The 2 failures are `test_rejected_document_privileges.py::test_migration_round_trip` and `::test_existing_rows_survive_upgrade` — a confirmed, pre-existing, local-environment-only issue (this machine's long-lived test Postgres volume has accumulated real `admin_action_audit` rows from many past sessions; CI always starts from a clean database and would not hit this). Not a product defect, not caused by this batch. `tests/integration/test_documents_list.py`'s 15 tests (QA-008/009/010/011/012) passed cleanly in this same run.
- `scripts/e2e.sh` — this QA subagent could not run it (no `playwright` in `.venv`, same Docker restriction). The orchestrating session ran it twice directly: first run, 17 passed / 1 failed (`test_sidebar_collapsed_at_375px`, a Playwright strict-mode timing flake in a pre-existing test unrelated to this batch, failing before the new fixture's logic ever runs); second run, **18 passed, 0 failed**, confirming the first failure was flaky, not a regression, and that the new 404-allowlist fixture in `tests/e2e/conftest.py` does not mask any real failure.

| Case | Status | Notes |
|---|---|---|
| QA-001 | pass | `test_normal_search_passes_throttle_and_reaches_both_store_calls` |
| QA-002 | pass | `test_over_limit_actor_rejected_before_either_store_call` proves `_page()` reacts correctly to a throttle rejection, but uses a fake throttle and does not itself make 30 hits. The real Nth-hit/(N+1)th-refused logic (unchanged, reused `ActorThrottle` class) is proven generically by the pre-existing `test_hits_up_to_max_pass_and_the_next_is_refused` in `tests/unit/core/security/test_actor_throttle.py`, which applies to any (max_hits, window_s) configuration including Documents' 30/10 |
| QA-003 | pass | `test_over_limit_blocks_paging_rerun`, `test_over_limit_blocks_approve_reject_confirm_cancel_reruns` |
| QA-004 | pass | `test_over_limit_actor_rejected_before_either_store_call` asserts `_load_sources` not called |
| QA-005 | partial | No direct two-tab test found; throttle key is per-actor in Redis (shared across sessions) per `test_over_limit_blocks_search_submit_rerun` / `test_within_limit_paging_and_review_actions_all_succeed`, which is consistent with the behavior but does not explicitly simulate two tabs |
| QA-006 | partial | No explicit two-different-users-isolation unit test found in `test_documents_page.py`; throttle keying is per-actor by design (inferred from code, not a dedicated test) |
| QA-007 | pass | `test_redis_error_from_throttle_fails_closed` |
| QA-008 | pass | `tests/integration/test_documents_list.py::test_newest_first_with_id_tie_break`/`test_offset_and_limit`, run against real PostgreSQL via the Docker test profile (orchestrating session) |
| QA-009 | pass | `test_offset_past_the_end_keeps_total`, same Docker test profile run |
| QA-010 | pass | `test_statement_timeout_cancels_slow_query_without_leaking`, same Docker test profile run |
| QA-011 | pass | Same test as QA-010 proves both cancellation and no leak to the next query on the reused connection |
| QA-012 | partial | `test_list_documents_merged_query_matches_two_query_shape_for_valid_offset` (unit) and the Docker integration suite (all passing, well under 300ms per query on this test corpus) both support it; no dedicated test exists at a realistic *production-scale* row count, so the performance claim at that specific scale is still inferred, not directly measured |
| QA-013 | not-automated | Pool-contention/5-connection scenario needs a live Postgres pool under load; no such test found and not practical to simulate without the Docker integration environment |
| QA-014 | pass | `test_error_timed_out_logs_distinct_line_and_shows_unreadable` |
| QA-015 | pass | throttle rejection path asserted in `test_over_limit_actor_rejected_before_either_store_call` and related; distinct message text confirmed |
| QA-016 | pass | `test_error_on_list_shows_fixed_text_without_raw_message` and the generic `_read_failed` path covered in `test_documents_page.py` |
| QA-017 | pass | `scripts/e2e.sh` (orchestrating session, real demo Docker stack + Playwright): 18/18 passed on the clean run, including Home-page visits by the admin; zero un-allowlisted 404s observed |
| QA-018 | pass | Same `scripts/e2e.sh` run covers both roles across all pages (`test_documents.py`, `test_ask.py`, `test_fetch_page.py`, `test_users_page.py`, `test_auth_flows.py`); zero un-allowlisted 404s on any page for either role |
| QA-019 | pass | `tests/e2e/conftest.py::fail_on_unexpected_404` exercised end-to-end over two real `scripts/e2e.sh` runs (not just code inspection): it correctly ignores the two known `_stcore` 404s every run while still being a live, armed check — no case of an un-allowlisted 404 occurred to directly observe a failure, but the fixture's allowlist logic was read and confirmed to match exactly `_stcore/health`/`_stcore/host-config` and nothing else |
| QA-020 | not-automated | This is a review/acceptance-criteria judgment call about a hypothetical candidate fix, not something to execute as a test |
| QA-021 | pass | `.venv/bin/pytest` unit suite green; no `vector_db`/`VectorDBPlugin` references remain in `src/`, `tests/` per current `test_manager.py`, `test_protocols.py`, `tests/factories/plugins.py` content (read directly) |
| QA-022 | not-automated | Text-content check of `docs/architecture.md`; not something a test executes, but confirmed by direct reading: no "six plugin types" language referencing vector_db remains |
| QA-023 | pass | `test_manager.py`/`test_plugins.py` exercise the registry with 6 relational+graph+knowledge_source+embedding+llm+reranking protocols; passes with 6 entries |
| QA-024 | pass | `test_protocols.py`/`test_manager.py` collect and run cleanly with no `ImportError`; `FakeGraphDB` used in place of removed `FakeVectorDB` |
| QA-025 | pass | `test_manager.py::test_load_registers_and_routes` uses `FakeGraphDB` and `FakeRelationalDB`, test passes |
| QA-026 | not-automated | Text-content check of commented-out YAML, confirmed by direct reading of `src/config/plugins.yaml`, not a test |
| QA-027 | pass | `test_plugins.py::test_facade_registers_and_routes_all_types` exercises the live `plugins.yaml` and the registry; no `vector_db` key is requested |
| QA-028 | not-automated | Confirms historical docs are unmodified; verified by direct reading, not a pytest case (and per instructions this agent does not edit/verify via grep tooling outside the test runner) |
| QA-029 | partial | `ruff check`, `ruff format --check`, `pyright` and the unit suite all pass with 0 errors; `scripts/e2e.sh` passes (18/18); the Docker integration profile passes except the 2 known pre-existing, environment-only failures documented above and in `decision.md`'s T9/T10 addendum — not "0 errors on HEAD" literally, but confirmed as a local-only exception, not a batch defect |
| QA-030 | pass | `test_filter_all_and_blank_search_pass_none_and_empty` combined with throttle tests cover blank-query handling without crash |
| QA-031 | pass | `test_approve_already_approved_is_silent_noop`, `test_confirm_recheck_none_shows_not_found_and_writes_nothing` |

## Summary
- pass: 22 (QA-001, QA-002, QA-003, QA-004, QA-007, QA-008, QA-009, QA-010, QA-011, QA-014, QA-015, QA-016, QA-017, QA-018, QA-019, QA-021, QA-023, QA-024, QA-025, QA-027, QA-030, QA-031)
- partial: 4 (QA-005, QA-006, QA-012, QA-029)
- fail: 0
- not-automated: 5 (QA-013, QA-020, QA-022, QA-026, QA-028)

Total: 31 cases. No genuine product defects were found. The initial QA pass ran in a subagent whose own sandbox could not reach Docker or Playwright; the orchestrating session re-ran the Docker integration profile and `scripts/e2e.sh` directly (outside that narrower sandbox) and folded the real results in above. The remaining partials (QA-005/006: no dedicated multi-tab/multi-user isolation test, inferred from the per-actor Redis key design; QA-012: performance inferred, not measured at production scale; QA-029: one known pre-existing, environment-only Docker test exception, documented and confirmed not a product defect) and not-automated cases (judgment/documentation checks, or a load scenario impractical to simulate) are the same kind of gap either way, not failures.

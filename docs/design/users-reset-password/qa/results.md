# QA results: users reset password

Unit run: `.venv/bin/pytest -m "not integration" -q` gave 3432 passed, 0 failed. The browser e2e suite (`scripts/e2e.sh`) ran 13 tests, all passed on the last run. Two unrelated auth e2e tests failed once each in earlier runs and passed on rerun.
Browser run: `scripts/e2e.sh` gave 13 passed (all users-page tests, including test_reset_password_flow).
Integration tests need Docker and the env file, so they were not run. Result `not run (CI or owner)`.
U = tests/unit/..., I = tests/integration/..., e2e = tests/e2e/...

- QA-001 pass: U tests/unit/ui/test_users_page.py::test_confirm_resets_once_and_clears; U tests/unit/plugins/test_postgres_reset_password_port.py::test_changed_row_appends_one_audit_row_without_secret (I tests/integration/test_user_store_reset_password.py::test_reset_active_user not run)
- QA-002 pass: e2e tests/e2e/test_users_page.py::test_reset_password_flow (new login works, old fails) (I tests/integration/test_user_service.py::test_reset_then_login not run)
- QA-003 not run (CI or owner): tests/integration/test_user_store_reset_password.py::test_reset_active_user (version plus 1)
- QA-004 not run (CI or owner): tests/integration/test_user_service.py::test_reset_ends_old_cookie
- QA-005 pass: U tests/unit/core/users/test_rules.py::test_password_problems_below_min; U tests/unit/core/users/test_service.py::test_reset_broken_rule_not_counted; U tests/unit/ui/test_users_page.py::test_rule_refusal_keeps_form_open
- QA-006 pass: U tests/unit/core/users/test_rules.py::test_password_problems_at_min
- QA-007 pass: U tests/unit/core/users/test_rules.py::test_password_problems_at_max_bytes; U tests/unit/core/users/test_rules.py::test_password_problems_over_max_bytes_multibyte
- QA-008 pass: U tests/unit/core/users/test_rules.py::test_create_input_problems_unchanged (one shared password_problems); U tests/unit/core/users/test_service.py::test_reset_broken_rule_not_counted. No test submits the same value to both forms.
- QA-009 pass: U tests/unit/plugins/test_postgres_reset_password_port.py::test_update_has_distinct_condition_and_no_is_active; U tests/unit/ui/test_users_page.py::test_stale_pending_reset[u-3-True] (I tests/integration/test_user_store_reset_password.py::test_reset_inactive_user_stays_inactive not run; version 3 is checked there only)
- QA-010 not run (CI or owner): tests/integration/test_user_store_reset_password.py::test_inactive_user_logs_in_only_after_activation
- QA-011 pass: U tests/unit/core/users/test_service.py::test_reset_other_admin_passes_actor_id (I tests/integration/test_user_store_reset_password.py::test_reset_other_admin_keeps_role not run)
- QA-012 pass: U tests/unit/ui/test_users_page.py::test_row_layout_own_row; test_row_layout_active_other; test_row_layout_inactive_other
- QA-013 pass: U tests/unit/plugins/test_postgres_reset_password_port.py::test_own_row_refused; U tests/unit/core/users/test_service.py::test_reset_own_row_runs_nothing_after; U tests/unit/ui/test_users_page.py::test_messages_per_error[own]
- QA-014 pass: U tests/unit/plugins/test_postgres_reset_password_port.py::test_target_not_found (I tests/integration/test_user_store_reset_password.py::test_missing_id not run)
- QA-015 not run (CI or owner): tests/integration/test_user_store_reset_password.py::test_tenant_leak
- QA-016 pass: U tests/unit/core/users/test_service.py::test_reset_no_tenant; U tests/unit/plugins/test_postgres_reset_password_port.py::test_no_tenant_runs_no_sql
- QA-017 pass: U tests/unit/core/users/test_service.py::test_reset_non_admin; U tests/unit/plugins/test_postgres_reset_password_port.py::test_actor_refused_by_lock
- QA-018 pass: U tests/unit/plugins/test_postgres_reset_password_port.py::test_actor_refused_by_lock (I tests/integration/test_user_store_reset_password.py::test_actor_not_admin not run)
- QA-019 pass: U tests/unit/core/users/test_service.py::test_reset_own_row_runs_nothing_after
- QA-020 pass: U tests/unit/core/users/test_service.py::test_reset_broken_rule_not_counted
- QA-021 pass: U tests/unit/core/users/test_service.py::test_reset_valid_hits_reset_limiter_only; U tests/unit/ui/test_users_page.py::test_service_gets_two_throttles (prefixes); I tests/integration/test_user_service.py::test_reset_throttle_real_redis not run (exact key)
- QA-022 pass: U tests/unit/core/users/test_service.py::test_create_hits_only_create_limiter
- QA-023 pass: U tests/unit/core/users/test_service.py::test_reset_throttled_no_store_call; U tests/unit/ui/test_users_page.py::test_messages_per_error[throttle] (I tests/integration/test_user_service.py::test_reset_throttle_real_redis not run)
- QA-024 pass (partial): U tests/unit/core/security/test_actor_throttle.py::test_ttl_is_set_only_on_the_first_hit (shared ActorThrottle TTL). No reset-specific window-end test.
- QA-025 pass (partial): U tests/unit/core/users/test_service.py::test_reset_broken_rule_not_counted (one refusal, not 20)
- QA-026 pass: U tests/unit/ui/test_users_page.py::test_messages_per_error[redis]; test_redis_log_names_action; U tests/unit/core/users/test_service.py::test_reset_redis_error_propagates
- QA-027 pass: U tests/unit/ui/test_users_page.py::test_redis_subclass_reset_vs_create
- QA-028 pass: U tests/unit/core/users/test_service.py::test_reset_logs_no_secret (success, own row, rule, throttle, Redis, not found); U tests/unit/ui/test_users_page.py::test_redis_log_names_action; test_rule_refusal_logs_reset_label
- QA-029 pass: U tests/unit/plugins/test_postgres_reset_password_port.py::test_changed_row_appends_one_audit_row_without_secret; U tests/unit/ui/test_users_page.py::test_messages_per_error (no password or hash in text) (I tests/integration/test_user_store_reset_password.py::test_audit_row_holds_no_secret not run)
- QA-030 pass: U tests/unit/ui/test_users_page.py::test_cred_cleared_after_success
- QA-031 pass: U tests/unit/ui/test_users_page.py::test_cred_cleared_after_rule_refusal
- QA-032 pass: U tests/unit/ui/test_users_page.py::test_cred_cleared_after_throttle_refusal
- QA-033 pass: U tests/unit/ui/test_users_page.py::test_cred_cleared_after_not_found
- QA-034 pass: U tests/unit/ui/test_users_page.py::test_click_opens_form
- QA-035 pass: U tests/unit/ui/test_users_page.py::test_cancel_changes_nothing
- QA-036 pass: U tests/unit/ui/test_users_page.py::test_reset_form_opens_on_inactive_row
- QA-037 pass: U tests/unit/ui/test_users_page.py::test_messages_per_error (all seven texts)
- QA-038 pass: U tests/unit/ui/test_users_page.py::test_messages_per_error[error6] (RuntimeError gives DB_ERROR, no password or hash)
- QA-039 not run (CI or owner): tests/integration/test_user_store_reset_password.py::test_same_password_again_still_changes_hash
- QA-040 pass: U tests/unit/plugins/test_postgres_reset_password_port.py::test_false_update_writes_no_audit (I tests/integration/test_user_store_reset_password.py::test_same_hash_twice_returns_false not run)
- QA-041 pass: U tests/unit/ui/test_users_page.py::test_stale_pending_reset[u-3-True]; U tests/unit/plugins/test_postgres_reset_password_port.py::test_update_has_distinct_condition_and_no_is_active
- QA-042 pass: U tests/unit/ui/test_users_page.py::test_stale_pending_reset[u-missing-False]
- QA-043 pass: U tests/unit/ui/test_users_page.py::test_rule_refusal_keeps_form_open; U tests/unit/core/users/test_service.py::test_reset_broken_rule_not_counted
- QA-044 gap: only U tests/unit/plugins/test_postgres_reset_password_port.py::test_lock_is_one_for_update_ordered_by_id (lock order); no concurrent test
- QA-045 gap: only U tests/unit/plugins/test_postgres_reset_password_port.py::test_lock_is_one_for_update_ordered_by_id (lock order); no concurrent test
- QA-046 pass (partial): U tests/unit/ui/test_users_page.py::test_messages_per_error[error6] (database error text); U tests/unit/plugins/test_postgres_reset_password_port.py::test_audit_failure_rolls_back. No real deadlock test.
- QA-047 pass: U tests/unit/plugins/test_postgres_reset_password_port.py::test_audit_failure_rolls_back (scripted fake session, no real rollback)
- QA-048 pass: U tests/unit/ui/test_users_page.py::test_rerun_after_success_does_not_repeat_reset
- QA-049 pass: U tests/unit/ui/test_users_page.py::test_empty_password_refused_by_rule
- QA-050 not run (CI or owner): tests/integration/test_user_store_reset_password.py::test_tenant_leak (the service takes no tenant argument)
- QA-051 pass: e2e tests/e2e/test_users_page.py::test_reset_password_flow (button not clipped at NARROW viewport)
- QA-052 pass: e2e tests/e2e/test_users_page.py::test_reset_password_flow
- QA-053 not run (CI or owner): quality gates, Docker suite, coverage and mutation gates are run by CI or the owner

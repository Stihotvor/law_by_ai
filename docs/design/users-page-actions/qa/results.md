# QA results: users page actions

Unit run: `.venv/bin/pytest tests/unit -q` gave 3354 passed, 0 failed.
Integration tests need Docker and the env file, so they were not run. Result `not run (CI or owner)`.
U = tests/unit/..., I = tests/integration/...

- QA-001 pass: U plugins/test_postgres_activate_port.py::test_changed_row_appends_one_audit_row (I test_user_store_activate.py::test_activates_inactive_user_with_audit_and_version_bump not run)
- QA-002 not run (CI or owner): tests/integration/test_user_store_activate.py::test_activated_user_logs_in_again
- QA-003 pass: U test_postgres_activate_port.py::test_already_active_is_a_noop_without_audit; U ui/test_users_page.py::test_double_confirm_on_inactive_user_shows_success
- QA-004 not run (CI or owner): tests/integration/test_user_store_set_role.py::test_promote_and_demote
- QA-005 not run (CI or owner): tests/integration/test_user_store_set_role.py::test_promote_and_demote
- QA-006 not run (CI or owner): tests/integration/test_user_role_login.py::test_promoted_user_gets_new_role_and_old_cookie_fails
- QA-007 not run (CI or owner): tests/integration/test_user_store_set_role.py::test_equal_role_is_noop
- QA-008 not run (CI or owner): tests/integration/test_user_store_set_role.py::test_equal_role_is_noop
- QA-009 pass: U core/users/test_service.py::test_set_role_self_change_propagates_and_is_logged; U plugins/test_postgres_set_role_port.py::test_self_change_is_refused_after_the_read
- QA-010 not run (CI or owner): tests/integration/test_user_store_set_role.py::test_self_and_foreign_ids
- QA-011 pass: U ui/test_users_page.py::test_own_row_has_no_button_and_shows_you
- QA-012 not run (CI or owner): tests/integration/test_last_admin_trigger.py::test_the_first_of_two_admins_can_go; tests/integration/test_user_store_set_role.py::test_promote_and_demote
- QA-013 pass: U core/users/test_service.py::test_actor_not_active_admin[set_role]
- QA-014 pass: U plugins/test_user_store_last_admin_mapping.py::test_trigger_refusal_maps_to_last_admin
- QA-015 pass: U plugins/test_user_store_last_admin_mapping.py::test_other_constraint_is_reraised[23514-ck_users_role]
- QA-016 not run (CI or owner): no set_role race test found; closest is tests/integration/test_store_deactivate.py::test_two_sessions_race_keeps_one_admin (deactivate only). PARTIAL
- QA-017 not run (CI or owner): tests/integration/test_user_store_activate.py::test_foreign_or_missing_id_is_not_found; tests/integration/test_user_store_set_role.py::test_self_and_foreign_ids
- QA-018 pass: U plugins/test_postgres_set_role_port.py::test_missing_target_raises_not_found
- QA-019 pass: U core/users/test_service.py::test_set_role_invalid_role_is_refused_before_store
- QA-020 pass: U core/users/test_service.py::test_set_role_invalid_role_is_refused_before_store; U core/users/test_rules.py::test_bad_role_gives_one_reason (empty-string case not confirmed)
- QA-021 pass: U core/users/test_service.py::test_actor_not_active_admin[activate], [set_role]
- QA-022 not run (CI or owner): tests/integration/test_user_store_set_role.py::test_inactive_targets_are_unchanged
- QA-023 not run (CI or owner): tests/integration/test_user_store_set_role.py::test_inactive_targets_are_unchanged
- QA-024 pass (partial, rollback only): U plugins/test_postgres_set_role_port.py::test_db_error_propagates_and_rolls_back; U ui/test_users_page.py::test_role_change_error_message. No test forces an audit-insert failure.
- QA-025 not run (CI or owner): tests/integration/test_migration_audit_actions_role_bump.py::test_upgrade_accepts_exactly_six_action_names (U test_audit_actions_role_bump_migration.py::test_upgrade_check_lists_exactly_six_names pass)
- QA-026 not run (CI or owner): tests/integration/test_last_admin_trigger.py::test_audit_action_is_checked
- QA-027 not run (CI or owner): tests/integration/test_migration_audit_actions_role_bump.py::test_upgrade_accepts_exactly_six_action_names
- QA-028 not run (CI or owner): tests/integration/test_migration_audit_actions_role_bump.py::test_trigger_fires_on_role
- QA-029 not run (CI or owner): tests/integration/test_migration_audit_actions_role_bump.py::test_session_version_bumps_once_per_real_change
- QA-030 not run (CI or owner): tests/integration/test_migration_audit_actions_role_bump.py::test_session_version_bumps_once_per_real_change
- QA-031 not run (CI or owner): tests/integration/test_migration_audit_actions_role_bump.py::test_downgrade_without_new_rows
- QA-032 not run (CI or owner): tests/integration/test_migration_audit_actions_role_bump.py::test_downgrade_is_refused_with_a_new_action_row (U test_downgrade_with_new_rows_raises_before_the_check_is_restored pass)
- QA-033 not run (CI or owner): tests/integration/test_migration_audit_actions_role_bump.py::test_downgrade_is_refused_with_a_new_action_row
- QA-034 not run (CI or owner): tests/integration/test_migration_audit_actions_role_bump.py::test_downgrade_without_new_rows (U test_downgrade_without_new_rows_restores_two_name_check_and_force pass)
- QA-035 pass: U ui/test_users_page.py::test_buttons_per_row_state
- QA-036 pass: U ui/test_users_page.py::test_role_button_label
- QA-037 pass: U ui/test_users_page.py::test_activate_calls_service_once
- QA-038 pass: U ui/test_users_page.py::test_role_change_needs_confirm; test_make_user_panel_text
- QA-039 pass: U ui/test_users_page.py::test_cancel_drops_a_role_change
- QA-040 pass: U ui/test_users_page.py::test_another_action_drops_the_key; test_deactivate_on_another_row_replaces_the_pending_confirm
- QA-041 pass: U ui/test_users_page.py::test_confirm_calls_service_once
- QA-042 pass: U ui/test_users_page.py::test_pending_role_already_applied_is_dropped
- QA-043 pass: U ui/test_users_page.py::test_stale_pending_role_change[u-3]
- QA-044 pass: U ui/test_users_page.py::test_stale_pending_role_change[u-missing]
- QA-045 pass: U ui/test_users_page.py::test_stale_pending_role_change[u-1]
- QA-046 pass: U ui/test_users_page.py::test_role_change_error_message (User not found.)
- QA-047 pass: U ui/test_users_page.py::test_deactivate_errors_show_fixed_messages[error5]; test_db_error_logs_only_the_class_name
- QA-048 pass: U ui/test_users_page.py::test_deactivate_errors_show_fixed_messages[error2-Cannot remove the last admin.]
- QA-049 pass (U core/users/test_service.py, refusal log holds no hash or raw text)
- QA-050 pass (U core/users/test_service.py, role=admin and role=user in the INFO log)
- QA-051 NO TEST FOUND (performance, 20-run concurrency; closest is the deactivate race I test)
- QA-052 pass (partial): U ui/test_users_page.py::test_double_confirm_on_inactive_user_shows_success; U test_postgres_activate_port.py::test_already_active_is_a_noop_without_audit
- QA-053 pass (partial): U ui/test_users_page.py::test_pending_role_already_applied_is_dropped; I test_user_store_set_role.py::test_equal_role_is_noop not run
- QA-054 pass (U ui/test_users_page.py, one rerun applies the change)

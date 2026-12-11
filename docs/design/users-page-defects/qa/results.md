# QA results: users page defects

Unit run: `.venv/bin/pytest tests/unit/core/users tests/unit/ui/test_users_page.py -q -p no:cacheprovider` -> 148 passed.
E2E (tests/e2e/test_users_page.py): not rerun; orchestrator reported 11 passed via scripts/e2e.sh.
Paths: /home/yevhend/claude-projects/law_by_ai/tests/unit/ui/test_users_page.py (UI), /home/yevhend/claude-projects/law_by_ai/tests/unit/core/users/ (core), /home/yevhend/claude-projects/law_by_ai/tests/e2e/test_users_page.py (e2e).

| Case | Covering test | Result | Reason |
|---|---|---|---|
| QA-001 | ui::test_other_active_rows_show_full_label; e2e::test_users_page_label_own_row_and_create_form | pass | |
| QA-002 | e2e::test_users_page_label_own_row_and_create_form | pass | e2e sets a 768 px viewport and compares scrollWidth with clientWidth; scripts/e2e.sh 11 passed on the final run |
| QA-003 | ui::test_own_row_has_no_button_and_shows_you | pass | |
| QA-004 | ui::test_own_row_has_no_button_and_shows_you; test_other_active_rows_show_full_label | pass | |
| QA-005 | ui::test_deactivate_errors_show_fixed_messages[error2-Cannot deactivate the last admin.] | pass | |
| QA-006 | ui::test_deactivate_button_only_for_active_users | pass | |
| QA-007 | ui::test_deactivate_alone_does_not_call_service | pass | |
| QA-008 | ui::test_confirm_calls_service_once; test_deactivate_calls_service_with_row_id | pass | |
| QA-009 | ui::test_cancel_drops_the_key | pass | |
| QA-010 | ui::test_another_action_drops_the_key; test_page_problem_drops_the_pending_confirm | pass | |
| QA-011 | ui::test_deactivate_on_another_row_replaces_the_pending_confirm | pass | added after review |
| QA-012 | ui::test_stale_own_or_inactive_id_drops_the_key | pass | |
| QA-013 | ui::test_stale_own_or_inactive_id_drops_the_key[u-missing] | pass | |
| QA-014 | ui::test_double_confirm_on_inactive_user_shows_success | partial | Covers only the service result 'already inactive' after one Confirm click. The two-click UI sequence is not tested. |
| QA-015 | ui::test_valid_create_empties_the_form | pass | |
| QA-016 | ui::test_duplicate_email_shows_fixed_message; test_service_refusal_keeps_input_and_clears_password | pass | |
| QA-017 | ui::test_invalid_input_shows_its_reason_and_no_trace[no-at]; test_failed_page_check_keeps_input_and_clears_password | pass | |
| QA-018 | ui::test_invalid_input_shows_its_reason_and_no_trace[two-ats] | pass | |
| QA-019 | ui::test_invalid_input_shows_its_reason_and_no_trace[empty-email] | pass | |
| QA-020 | core::test_rules::test_email_length_boundary[256]; core::test_service::test_limits_are_inclusive | pass | |
| QA-021 | ui::...[long-email]; core::test_email_length_boundary[257] | pass | |
| QA-022 | ui::test_email_is_normalised_before_the_check; core::test_email_case_and_spaces_normalised_before_port | pass | |
| QA-023 | ui::...[short-pw]; core::test_password_boundary | pass | |
| QA-024 | core::test_password_boundary; test_limits_are_inclusive | pass | |
| QA-025 | ui::...[74-byte-multibyte-pw]; core::test_password_byte_limit_with_multibyte_chars | pass | Limit is 72 bytes in tests; OPEN item in case is resolved by code |
| QA-026 | core::test_name_boundary_and_spaces; test_limits_are_inclusive | pass | |
| QA-027 | ui::...[long-name] | pass | |
| QA-028 | ui::test_empty_name_is_allowed | pass | |
| QA-029 | ui::test_page_problems_show_every_reason_in_one_render | pass | |
| QA-030 | ui::test_bad_role_cannot_be_chosen; core::test_service::test_role_user_is_refused / test_invalid_input_refused | pass | |
| QA-031 | core::test_several_failures_in_field_order_without_input; ui::test_page_problem_logs_count_without_input; ui::test_password_is_cleared_and_never_shown | pass | |
| QA-032 | core::test_service_throttle (refusal tests); ui::test_service_refusal_keeps_input_and_clears_password | pass | No UI test with the throttle error specifically |
| QA-033 | ui::test_redis_error_on_create_shows_fixed_unavailable_message | pass | added after review |
| QA-034 | ui::test_create_db_error_shows_generic_message_without_raw_text | pass | |
| QA-035 | ui::test_page_rejected_input_makes_no_service_call_and_no_limiter_hit | partial | Covers zero service calls and zero limiter hits for three invalid emails. The following valid create and the counter of 1 are not tested. |
| QA-036 | ui::test_form_has_no_tenant_field; core::test_empty_tenant_refused_before_port | partial | The tests show no tenant field on the form and a refusal with no tenant. The tenant A and tenant B check is not in this PR; the store tenant tests run in the CI integration job. |
| QA-037 | ui::test_demoted_session_cannot_deactivate | pass | |
| QA-038 | e2e::test_users_page_label_own_row_and_create_form | pass | Orchestrator run: 11 passed (not rerun here) |
| QA-039 | gate: quality-gate.py | pending | Lint, format, types, security, tests and lock pass locally. The audit check and the CI mutation job (scope src/agents only, not this change) are pending the CI result. |

Counts: pass 35, partial 3 (QA-014, 035, 036), pending 1 (QA-039), fail 0.

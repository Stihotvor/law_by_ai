# QA results: procedure upload page

Evidence: the Docker suite (real PostgreSQL) ended `2618 passed, 5 skipped, 0 failed` before 4 integration tests (QA-006, 007, 041, 042) were added. Those are marked "written, not yet run" and are not pass. The 2 unit tests for QA-019 and QA-020 were added after the Docker run and ran green in the local fast suite (`2297 passed`). Page tests (`tests/unit/ui/test_procedures_page.py`) use a fake service and a fake store, not a database. Test paths are relative to the repository root. File = `tests/unit/core/procedures/` unless a full path is given.

| Case | Status | Test | Note |
|---|---|---|---|
| QA-001 | pass | tests/unit/ui/test_procedures_page.py::test_valid_upload_shows_result_and_history; tests/integration/test_procedure_upload_flow.py::test_same_yaml_twice_is_unchanged | Page shows slug, "revision 1", "new revision" (fake service); real chain gives revision 1 on first save. |
| QA-002 | partial | tests/integration/test_procedure_upload_flow.py::test_same_yaml_twice_is_unchanged; tests/unit/ui/test_procedures_page.py::test_identical_upload_shows_unchanged | Revision 1 unchanged is proven at service level only. The page test uses revision 3, and no test asserts the history still lists 1 row after the re-upload. |
| QA-003 | pass | tests/integration/test_procedure_upload_flow.py::test_changed_yaml_is_revision_two | Service returns revision 2, changed. Page text for "new revision" covered by the page test. |
| QA-004 | pass | tests/integration/test_procedure_revisions.py::test_two_imports_give_two_rows_newest_first; tests/integration/test_procedure_upload_flow.py::test_history_after_three_uploads | Newest first, actor, tz-aware time. Both tests use one actor. Page table has columns Revision, Actor, Time only (test_valid_upload_shows_result_and_history). |
| QA-005 | pass | tests/integration/test_procedure_revisions.py::test_unknown_slug_gives_empty_list | 0 rows, no error. |
| QA-006 | partial | tests/integration/test_procedure_revisions.py::test_service_history_is_capped_at_100[120-100-21] | Written, not yet run. |
| QA-007 | partial | tests/integration/test_procedure_revisions.py::test_service_history_is_capped_at_100[100-100-1] and [101-100-2] | Written, not yet run. |
| QA-008 | partial | tests/unit/ui/test_procedures_page.py::test_empty_history_shows_a_note | Page shows a note and does not crash on an empty list. No test builds a procedure whose revision rows were removed. |
| QA-009 | pass | test_service_bytes.py::test_bad_slug_gives_empty_history | Empty list, repo.calls == 0. |
| QA-010 | pass | test_service_bytes.py::test_no_principal_is_refused_first; test_non_admin_is_refused_first | PrincipalRequiredError, repo not called. |
| QA-011 | pass | tests/unit/ui/test_procedures_page.py::test_non_admin_is_blocked[user] | "Admin role required.", service and store not called. |
| QA-012 | pass | tests/unit/ui/test_procedures_page.py::test_admin_menu_has_procedures_page; test_user_menu_has_no_procedures_page | |
| QA-013 | partial | tests/unit/ui/test_procedures_page.py::test_non_admin_is_blocked[None] | Page with no user shows the admin-required warning and calls nothing. The login form (require_auth in app.py) is not tested. |
| QA-014 | pass | test_service_bytes.py::test_empty_bytes | "top level" error, repo not called. |
| QA-015 | pass | test_service_bytes.py::test_non_utf8_bytes; tests/unit/ui/test_procedures_page.py::test_non_utf8_error_shows_reason_without_content | Service test does not assert the reason wording. The page test (fake service) shows the reason with no content. |
| QA-016 | partial | test_service_bytes.py::test_non_utf8_bytes | No PNG test. Non-UTF-8 bytes take the same path. No stack-trace assertion on the page. |
| QA-017 | partial | test_models_parse.py::test_structure_errors_set_source[not-a-mapping]; test_service_bytes.py::test_empty_bytes | Rejection of a list root is covered, but only the source is asserted. Neither the "top level must be a mapping" text nor the missing step key is asserted for it. |
| QA-018 | partial | test_models_parse.py::test_structure_errors_set_source[malformed]; test_parse_hardening.py::test_unhashable_key_is_rejected_as_malformed | Rejected. No test uses `{{{ ::: ]]` or asserts that no raw text shows on the page. |
| QA-019 | pass | test_service_bytes.py::test_one_byte_over_the_limit_is_too_large; tests/unit/ui/test_procedures_page.py::test_oversize_file_is_rejected_before_read | "too large", parser and getvalue not run, nothing stored. |
| QA-020 | pass | test_service_bytes.py::test_bytes_at_exactly_the_limit_are_accepted; test_one_byte_over_the_limit_is_too_large | 262144 bytes accepted and saved. |
| QA-021 | not-automated | none | The 1 MB upload refusal is enforced by Streamlit's widget in the browser. AppTest cannot drive it. The config value is covered by QA-022. |
| QA-022 | pass | tests/unit/test_streamlit_config.py::test_max_upload_size_is_one_mb; test_runtime_stage_copies_streamlit_config | |
| QA-023 | partial | test_service_bytes.py::test_bytes_over_the_limit | Oversize rejection does not depend on the file name. No test uploads "notes.txt" with a valid YAML. |
| QA-024 | partial | test_models_parse.py::test_structure_errors_set_source[malformed]; test_parse_hardening.py::test_deep_nesting_is_rejected; tests/integration/test_procedure_upload_flow.py::test_invalid_upload_leaves_history_unchanged | Procedure-level (no step key) is asserted for deep nesting only. The integration test is written, not yet run. "Page accepts a new upload" is not tested. |
| QA-025 | pass | test_parse_hardening.py::test_duplicate_top_level_key_is_rejected; test_duplicate_step_field_is_rejected | |
| QA-026 | partial | test_models_parse.py::test_structure_errors_set_source[not-a-mapping] | Only the source is asserted. The reason text and the missing step key are not asserted. |
| QA-027 | pass | test_models_parse.py::test_incomplete_step_names_the_step; tests/unit/ui/test_procedures_page.py::test_step_error_shows_key_and_reason_as_plain_text | Error carries the step key. Test cases use other missing fields than the exact "title" example. |
| QA-028 | pass | test_models_parse.py::test_step_with_invalid_key_is_named_by_index | step_key == "steps[1]". |
| QA-029 | pass | test_models_parse.py::test_future_or_invalid_date_is_rejected; test_future_check_uses_today_from_context | |
| QA-030 | pass | test_models_parse.py::test_bad_url_is_rejected[http] | |
| QA-031 | pass | test_models_parse.py::test_error_message_holds_no_content; tests/unit/ui/test_procedures_page.py::test_reason_is_not_rendered_as_markdown | Secret URL and text are not in the message. No test uses the exact wrong-type field from the case. |
| QA-032 | pass | tests/unit/ui/test_procedures_page.py::test_step_error_shows_key_and_reason_as_plain_text | File name never appears in the page text. |
| QA-033 | partial | tests/unit/ui/test_procedures_page.py::test_store_error_shows_generic_message | Generic message with no SQL (fake service, not a stopped database). "Admin can click save again" is not tested. |
| QA-034 | not-automated | none | Needs the database stopped and restarted. Manual or compose-level step. |
| QA-035 | partial | tests/unit/ui/test_procedures_page.py::test_store_error_shows_generic_message | No test holds a lock or checks the 5 s timeout. Only the generic message for a ProcedureStoreError is covered. |
| QA-036 | pass | tests/unit/ui/test_procedures_page.py::test_wiring_error_shows_generic_message[SchemaNotAtHeadError] | Also RuntimeError and OSError. No class name or text on screen. |
| QA-037 | pass | tests/unit/ui/test_procedures_page.py::test_session_lost_shows_sign_in_and_stops | Also history variant. |
| QA-038 | pass | tests/unit/ui/test_procedures_page.py::test_history_failure_keeps_the_result | |
| QA-039 | partial | tests/integration/test_procedure_repository.py::test_concurrent_saves_get_consecutive_revisions[new_slug] | Two threads at repository level get revisions 1 and 2 and 2 rows. No two-page-session test. |
| QA-040 | partial | tests/integration/test_procedure_repository.py::test_qa_057_concurrent_identical_content | One changed, one unchanged, 1 row, at repository level. No page-level test. |
| QA-041 | partial | tests/integration/test_procedure_upload_flow.py::test_invalid_upload_leaves_history_unchanged | Written, not yet run. |
| QA-042 | partial | tests/integration/test_procedure_upload_flow.py::test_reverting_to_first_content_is_revision_three | Written, not yet run. |
| QA-043 | partial | tests/integration/test_procedure_repository.py::test_identical_content_writes_nothing | Identical content writes nothing. No test clicks save 3 times in a row. |
| QA-044 | pass | tests/unit/ui/test_procedures_page.py::test_no_upload_selected_asks_for_a_file | |
| QA-045 | partial | tests/unit/ui/test_procedures_page.py::test_oversize_file_is_rejected_before_read; test_non_utf8_error_shows_reason_without_content; test_store_error_shows_generic_message; test_session_lost_shows_sign_in_and_stops | Each failure is shown without content or SQL. No test asserts "no stack trace" or "no server path" for the four. |
| QA-046 | not-automated | none | One manual timing measure on the dev stack. |
| QA-047 | not-automated | none | Needs a 4 GB memory-limited run. Beyond a single test process. |
| QA-048 | pass | tests/integration/test_procedure_schema.py::test_app_role_cannot_change_history[update_revision] and [delete_revision] | Insufficient privilege (42501). |
| QA-049 | pass | tests/integration/test_procedure_revisions.py::test_limit_outside_range_raises_value_error[0], [101], [-1] | ValueError on an unreachable engine, so no query runs. |
| QA-050 | not-automated | none | The strict docs build is not run by a test in the suite. |
| QA-051 | not-automated | none | No test with a tenant-less admin and an "acme" admin. |
| QA-052 | pass | tests/unit/plugins/test_postgres_procedure_repository.py::test_rebuild_after_close_uses_new_engine | Store rebuilds on a new engine after close. Not exercised through the page. |

Counts: pass 27, partial 19, fail 0, not-automated 6 (total 52).

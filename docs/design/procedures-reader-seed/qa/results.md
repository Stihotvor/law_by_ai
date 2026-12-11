# QA results: procedures-reader-seed

Evidence: unit run `.venv/bin/pytest -q tests/unit/core/procedures tests/unit/bootstrap tests/unit/ui/test_procedures_page.py` -> 233 passed. Integration (reported by caller, not re-run here): full suite 364 passed at 32fc9e6. e2e `scripts/e2e.sh` 6/6 (reported by caller). No new tests added; mapping is by test name and was not verified by reading each test body. Existing tests carry no QA-id in their names (except unrelated old ids), so each case is mapped to the closest existing test.

Dirs: B = /home/yevhend/claude-projects/law_by_ai/tests/unit/bootstrap/test_init_procedures.py, S = /home/yevhend/claude-projects/law_by_ai/tests/unit/core/procedures/test_seed.py, U = /home/yevhend/claude-projects/law_by_ai/tests/unit/ui/test_procedures_page.py, M = /home/yevhend/claude-projects/law_by_ai/tests/unit/core/procedures/test_models_parse.py. I = /home/yevhend/claude-projects/law_by_ai/tests/integration (test_seed_db.py, test_init_procedures.py, test_procedure_repository.py).

| Case | Status | Test |
|---|---|---|
| QA-001 | pass | B::test_first_run_creates_procedures; I/test_init_procedures.py (DB row counts) |
| QA-002 | pass | B::test_second_run_adds_no_revision; I/test_init_procedures.py |
| QA-003 | pass | B::test_changed_file_makes_revision_two |
| QA-004 | pass | B::test_partial_existing_rows |
| QA-005 | pass | B::test_admin_upload_is_skipped; S::test_admin_upload_survives |
| QA-006 | pass | B::test_missing_directory |
| QA-007 | pass | B::test_no_yaml_files |
| QA-008 | pass | B::test_invalid_file_writes_nothing; S::test_invalid_file_among_valid_writes_nothing |
| QA-009 | pass | S::test_duplicate_slug_stops_before_any_write |
| QA-010 | pass | B::test_qa_010_failure_mid_seed_then_rerun_completes (new) |
| QA-011 | pass | B::test_qa_011_log_holds_no_note_or_url (new) |
| QA-012 | partial | B::test_qa_012_seed_folder_has_three_yaml_files (new) and test_image_copies_procedures_in_runtime_stage check source and Dockerfile; built image listing not checked |
| QA-013 | pass | S::test_main_prints_one_line_per_file (skipped count line not confirmed) |
| QA-014 | partial | S::test_seed_imports_every_file_as_system_seed (actor, pass). New /home/yevhend/claude-projects/law_by_ai/tests/integration/test_init_procedures.py::test_qa_014_first_revisions_are_system_seed_via_app_role written but NOT RUN: hook blocked docker compose (docker-compose.yml:85 bind mount outside the project) |
| QA-015 | pass | U::test_user_reads |
| QA-016 | pass | U::test_admin_view |
| QA-017 | pass | U::test_notice_is_shown[user/admin] |
| QA-018 | pass | U::test_steps_shown |
| QA-019 | pass | U::test_qa_019_non_https_link_is_not_a_link (new) |
| QA-020 | pass | U::test_markdown_and_html_stay_plain |
| QA-021 | pass | U::test_empty_list |
| QA-022 | pass | U::test_empty_list (admin branch verified) |
| QA-023 | pass | U::test_missing_slug |
| QA-024 | pass | U::test_store_error_logs_class_only |
| QA-025 | pass | U::test_session_lost_shows_sign_in_and_stops |
| QA-026 | pass | U::test_upload_raises_revision |
| QA-027 | pass | U::test_identical_upload_shows_unchanged |
| QA-028 | pass | U::test_step_error_shows_key_and_reason_as_plain_text; /home/yevhend/claude-projects/law_by_ai/tests/unit/core/procedures/test_procedure_service.py::test_bad_input_writes_nothing |
| QA-029 | pass | test_procedure_service.py::test_non_admin_import_is_refused_before_save |
| QA-030 | pass | U::test_unsigned_visitor_is_stopped; /home/yevhend/claude-projects/law_by_ai/tests/e2e/test_auth_flows.py |
| QA-031 | pass | U::test_every_role_menu_has_procedures_page[user] |
| QA-032 | not-automated | no time limit in requirements (assumed 5 s); no timing test written |
| QA-033 | pass | B::test_first_run_creates_procedures (skipped=0, created, exit 0 verified) |
| QA-034 | pass | B::test_postgres_down_in_earlier_step; /home/yevhend/claude-projects/law_by_ai/tests/unit/bootstrap/test_init_stack.py::test_postgres_unreachable_exits_3_after_backoff |
| QA-035 | pass | B::test_default_directory_is_procedures_dir (path inside the image not checked) |
| QA-036 | pass | B::test_store_error_exits_four |
| QA-037 | pass | I/test_procedure_repository.py::test_list_returns_revision_and_time (verified by reading; integration, not re-run) |
| QA-038 | pass | I/test_procedure_repository.py::test_list_revision_grows (verified by reading; integration, not re-run) |
| QA-039 | pass | M::test_qa_039_summary_without_revision_is_refused (new) |
| QA-040 | not-automated | git diff; coordinator verified `git diff --stat main -- migrations` is empty |
| QA-041 | pass | S::test_store_error_names_the_file_without_content |
| QA-042 | pass | S::test_rerun_with_identical_files; S::test_main_prints_one_line_per_file |

Counts: pass 38, partial 2 (QA-012, QA-014), fail 0, not-automated 2 (QA-032, QA-040). Totals: 42 cases.

Gaps worth new tests: QA-019 (http URL fake), QA-022 (admin empty table), QA-039 (summary without revision), QA-012 (image listing), QA-010 (recovery rerun).

## Integration run (orchestrator)
On a clean DB: `tests/integration` gave 365 passed and 4 skipped. This run includes the QA-014 app-role test and QA-037/QA-038.

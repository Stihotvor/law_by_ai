# QA results: atomic seed ownership guard

Final validation (2026-12-11): unit run 3239 passed; full Docker suite on a fresh compose project 3617 passed, 5 skipped, 0 failed. The counts line at the end is the current record.
An earlier QA round (same day) ran only the procedure unit tests (186 passed) and no Docker tests; its "not run" entries were replaced after the Docker run.

Files (under /home/yevhend/claude-projects/law_by_ai): tests/unit/core/procedures/test_seed.py (S), tests/unit/core/procedures/test_procedure_service.py (V), tests/unit/plugins/test_postgres_procedures.py (P), tests/integration/test_seed_race.py (R), tests/integration/test_procedure_repository.py (I).

| Case | Status | Test |
|---|---|---|
| QA-001 | pass | S test_seed_new_file, test_owner_rule_cases[new_slug] |
| QA-002 | pass | S test_seed_owned_equal_content, test_owner_rule_cases[same_actor_equal] |
| QA-003 | pass | S test_seed_owned_changed_content |
| QA-004 | pass | S test_seed_skips_admin_owned[.../b] |
| QA-005 | pass | S test_seed_skips_admin_owned[.../a] |
| QA-006 | pass | S test_seed_skips_admin_owned (exact log line) |
| QA-007 | pass | S test_qa_007_skipped_file_is_absent_from_the_result_list (new) |
| QA-008 | pass (Docker suite, fresh DB, 2026-12-11) | R test_race_on_an_existing_slug_keeps_the_admin_revision |
| QA-009 | pass (Docker suite, fresh DB, 2026-12-11) | R test_race_on_a_new_slug_keeps_the_admin_revision |
| QA-010 | pass (Docker suite, fresh DB, 2026-12-11) | R test_qa_010_seed_commits_first_then_the_admin_writes_next (new) |
| QA-011 | pass (Docker suite, fresh DB, 2026-12-11) | R test_qa_011_two_seed_runs_on_a_new_slug_write_one_revision (new) |
| QA-012 | pass (fake repo only; PostgreSQL flag-off path not run) | S test_qa_012_013_admin_import_without_flag_writes_over_any_actor[system:seed] |
| QA-013 | pass (fake repo only) | S test_qa_012_013_admin_import_without_flag_writes_over_any_actor[admin-a@example.com] |
| QA-014 | pass (Docker suite, fresh DB, 2026-12-11) | R test_negative_control_the_old_order_overwrites_the_admin_revision |
| QA-015 | pass (Docker suite, fresh DB, 2026-12-11) | R test_lock_timeout_stops_the_seed_and_changes_nothing |
| QA-016 | pass (Docker suite, fresh DB, 2026-12-11) | R test_qa_016_production_lock_timeout_fails_after_about_five_seconds (new); P test_save_sets_the_lock_timeout_first |
| QA-017 | pass | P test_save_failure_at_any_step_maps_to_store_error_without_commit[1..6], test_save_maps_a_lock_timeout_to_store_error |
| QA-018 | pass (scripted session: rollback, 3 statements, no write) | P test_qa_018_skip_rolls_back_the_lock_upsert (new) |
| QA-019 | pass | S test_owner_rule_cases[flag_off_other_actor] |
| QA-020 | pass | tests/unit/core/procedures/test_models_parse.py test_skipped_and_changed_together_is_invalid |
| QA-021 | pass | V test_non_admin_import_is_refused_before_save, test_no_principal_import_is_refused_before_save |
| QA-022 | pass | V test_qa_022_unclosed_yaml_text_is_rejected_and_nothing_is_saved (new) |
| QA-023 | pass | V test_qa_023_upload_bytes_write_over_a_seed_revision (new, fake repo) |
| QA-024 | pass | S test_qa_024_repeated_seed_run_is_stable (new) |
| QA-025 | pass | V test_qa_025_actor_comes_from_the_principal_even_with_the_flag (new) |
| QA-026 | pass (Docker suite, fresh DB, 2026-12-11) | R test_race_on_an_existing_slug_keeps_the_admin_revision |

Counts: pass 26, partial 0, not-automated 0, fail 0. Unit run: 3239 passed. Full Docker suite on a fresh compose project: 3617 passed, 5 skipped, 0 failed. ruff, ruff format --check and pyright (0 errors) pass, run by the lead.

# QA results: fetch page status

Run: `.venv/bin/pytest tests/unit/test_fetch_page.py tests/unit/ui -q` gives 330 passed. Full unit suite: 3493 passed.

| Case | Result | Test or reason |
|---|---|---|
| QA-001 | pass | test_failure_shows_mapped_text_and_retry[DocumentNotFoundError]; tests/unit/ui/test_fetch_status.py::test_failure_text_mapped_real_class[DocumentNotFoundError] |
| QA-002 | pass | test_failure_shows_mapped_text_and_retry[FetchTransportError]; tests/unit/ui/test_fetch_status.py::test_failure_text_mapped_real_class[FetchTransportError] |
| QA-003 | pass | test_failure_shows_mapped_text_and_retry[RedirectNotAllowedError]; tests/unit/ui/test_fetch_status.py::test_failure_text_mapped_real_class[RedirectNotAllowedError] |
| QA-004 | pass | test_failure_shows_mapped_text_and_retry[ResponseTooLargeError]; tests/unit/ui/test_fetch_status.py::test_failure_text_mapped_real_class[ResponseTooLargeError] |
| QA-005 | pass | test_failure_shows_mapped_text_and_retry[PayloadError]; tests/unit/ui/test_fetch_status.py::test_failure_text_mapped_real_class[PayloadError] |
| QA-006 | pass | test_failure_shows_mapped_text_and_retry[SourceConfigError]; tests/unit/ui/test_fetch_status.py::test_failure_text_mapped_real_class[SourceConfigError] |
| QA-007 | pass | test_failure_text_unmapped |
| QA-008 | pass | test_failure_text_none |
| QA-009 | pass | test_failure_text_subclass_not_in_map |
| QA-010 | pass | test_failure_text_no_message_leak; test_failure_shows_mapped_text_and_retry (asserts no internal-host on screen) |
| QA-011 | pass | test_skipped_text; test_result_text_skipped |
| QA-012 | pass | test_saved_text_shows_document_id; test_result_text_saved |
| QA-013 | pass | test_invalid_result_shows_one_error; test_result_text_invalid |
| QA-014 | pass | test_unsupported_result_shows_one_error; test_result_text_unsupported |
| QA-015 | pass | test_saved_text_missing_fields; test_result_text_missing_fields |
| QA-016 | pass | test_result_text_unknown (now "Fetch finished.") |
| QA-017 | pass | test_source_url_with_markdown_characters_is_plain_text |
| QA-018 | pass | test_wait_text_boundaries[0]; page level: test_pending_wait_texts_and_stop_flag |
| QA-019 | pass | test_wait_text_boundaries[29.9]; page level: test_pending_wait_texts_and_stop_flag |
| QA-020 | pass | test_wait_text_boundaries[30]; page level: test_pending_wait_texts_and_stop_flag |
| QA-021 | pass | test_wait_text_boundaries[119.9]; page level: test_pending_wait_texts_and_stop_flag |
| QA-022 | pass | test_wait_text_boundaries[120]; page level: test_pending_wait_texts_and_stop_flag |
| QA-023 | pass | test_wait_text_boundaries[500]; page level: test_pending_wait_texts_and_stop_flag |
| QA-024 | pass | tests/e2e/test_fetch_page.py: test_saved_document_shows_its_title_and_polling_stops, with the worker of the e2e stack (docs/design/fetch-title-e2e-worker/) |
| QA-025 | pass | tests/e2e/test_fetch_page.py: test_saved_document_shows_its_title_and_polling_stops, with the worker of the e2e stack (docs/design/fetch-title-e2e-worker/) |
| QA-026 | pass | tests/e2e/test_fetch_page.py: test_failed_fetch_shows_reason_and_retry_and_polling_stops, with the worker of the e2e stack (docs/design/fetch-title-e2e-worker/) |
| QA-027 | pass | tests/e2e/test_fetch_page.py: PENDING with no worker shows Queued, the waiting text and the expired text with no click, then no websocket frame for 10 s (the timer stopped). 14 of 14 e2e passed. |
| QA-028 | pass | test_stopped_after_success_and_failure; test_refresh_status_shows_new_state |
| QA-029 | pass | test_backend_down_on_status_shows_error_and_keeps_refresh; test_refresh_status_shows_new_state |
| QA-030 | pass | test_new_submit_replaces_session_data_and_retry_uses_it |
| QA-031 | pass | test_retry_sends_task_again_with_first_args |
| QA-032 | pass | test_no_retry_button_on_pending_and_success[PENDING] |
| QA-033 | pass | test_no_retry_button_on_pending_and_success[SUCCESS] |
| QA-034 | pass | test_failure_without_source_keys_hides_retry |
| QA-035 | pass | test_retry_refused_for_user_role |
| QA-036 | pass | test_non_admin_has_no_submit_button[None] |
| QA-037 | pass | test_two_fast_retry_clicks_queue_once |
| QA-038 | pass | test_retry_queue_outage_keeps_old_task |
| QA-039 | pass | test_submit_queue_outage_with_old_task_shows_one_error |
| QA-040 | pass | test_blank_id_shows_error_and_does_not_call_task[] |
| QA-041 | pass | test_backend_down_on_status_shows_error_and_keeps_refresh; test_outage_keeps_polling_until_120_seconds |
| QA-042 | pass | test_outage_stops_at_125_seconds |
| QA-043 | pass | test_missing_start_time_counts_as_zero_seconds |
| QA-044 | pass | test_stopped_after_success_and_failure[PENDING-None-125]; test_pending_wait_texts_and_stop_flag |
| QA-045 | pass | test_revoked_shows_fetch_failed_without_retry |
| QA-046 | pass | test_started_state_at_60_seconds_shows_state_only_and_keeps_polling; test_started_state_stops_once_at_125_seconds |
| QA-047 | not run | CI-only: ruff, pyright and scripts/e2e.sh are not part of this pytest run |

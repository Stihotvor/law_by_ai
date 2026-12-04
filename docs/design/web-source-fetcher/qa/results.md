# QA results: web source fetcher

Basis: the full unit suite passes (2338 tests, `pytest -m "not integration" tests/unit`), including all tests in test_qa_cases.py.
Paths: W = /home/yevhend/claude-projects/law_by_ai/.claude/worktrees/web-source-fetcher/tests/unit/agents/fetch/web, Q = W/test_qa_cases.py

- QA-001 pass: Q::test_qa_001_fixture_page_title_text_url_fetched_at (exact 2048-byte page, tz-aware fetched_at)
- QA-002 pass: W/test_acceptance.py::test_robots_disallow_skips_without_page_request
- QA-003 pass: Q::test_qa_003_two_second_gap_same_host (WEB_MIN_INTERVAL 2.0)
- QA-004 pass: W/test_host_throttle.py::test_two_hosts_do_not_wait, W/test_acceptance.py::test_rate_gap_per_host
- QA-005 pass: W/test_acceptance.py::test_utf8_fixture_title_and_text, W/test_extractor.py::test_utf8_polish_letters
- QA-006 pass: Q::test_qa_006_cp1250_title_and_text (title "Żółć" and text)
- QA-007 pass: W/test_extractor.py::test_missing_title
- QA-008 pass: W/test_robots.py::test_missing_robots_allows
- QA-009 pass: W/test_robots.py::test_access_denied_denies[403]
- QA-010 pass: W/test_robots.py::test_access_denied_denies[401]
- QA-011 pass: Q::test_qa_011_robots_503_unavailable
- QA-012 pass: W/test_robots.py::test_unreachable_file_is_unavailable[network], [timeout]
- QA-013 pass: W/test_robots.py::test_unreachable_file_is_unavailable[big-body]
- QA-014 pass: Q::test_qa_014_robots_at_cap_allows
- QA-015 pass: Q::test_qa_015_robots_once_per_host, W/test_robots.py::test_one_request_per_host
- QA-016 pass: W/test_fetcher.py::test_robots_disallow
- QA-017 pass: W/test_fetcher.py::test_relative_redirect_and_final_url
- QA-018 pass: W/test_fetcher.py::test_cross_host_redirect_uses_own_robots_and_throttle (robots-disallow on b.pl covered by robots tests; the redirect test uses allow-all)
- QA-019 pass: Q::test_qa_019_cross_host_redirect_waits_for_b_interval
- QA-020 pass: W/test_fetcher.py::test_http_hop_refused
- QA-021 pass: W/test_fetcher.py::test_three_redirects_allowed
- QA-022 pass: Q::test_qa_022_fourth_redirect_never_requests_final
- QA-023 pass: Q::test_qa_023_redirect_loop_refused
- QA-024 pass: Q::test_qa_024_redirect_to_internal_ip_refused (real public_only check, DNS faked to 127.0.0.1), W/test_robots.py::test_each_hop_passes_address_check
- QA-025 pass: W/test_fetcher.py::test_non_html_is_skipped
- QA-026 pass: Q::test_qa_026_image_content_type_skipped
- QA-027 pass: Q::test_qa_027_body_over_size_cap (1048577 bytes, cap 1048576)
- QA-028 pass: Q::test_qa_028_body_at_size_cap
- QA-029 pass: W/test_fetcher.py::test_not_found
- QA-030 pass: W/test_fetcher.py::test_server_error
- QA-031 pass: W/test_fetcher.py::test_network_error_is_transport_error
- QA-032 partial: W/test_fetcher.py::test_total_deadline uses a fake clock; a real 5 s wall-clock run is slow and flaky, so it is not automated.
- QA-033 pass: Q::test_qa_033_deadline_caps_throttle_wait (1 s / 30 s)
- QA-034 pass: Q::test_qa_034_no_body_in_500_error_and_logs, W/test_fetcher.py::test_no_body_in_errors
- QA-035 pass: Q::test_qa_035_no_body_in_logs_on_success
- QA-036 pass: W/test_fetcher.py::test_first_url_must_be_https
- QA-037 pass: Q::test_qa_037_localhost_refused (real public_only check, DNS faked to 127.0.0.1), W/test_fetcher.py::test_internal_host_refused
- QA-038 pass: Q::test_qa_038_empty_url_refused, W/test_fetcher.py::test_malformed_first_url_rejected
- QA-039 pass: Q::test_qa_039_repeated_fetch_one_robots_request
- QA-040 partial: W/test_extractor.py::test_large_page_is_fast. The threshold used is not confirmed to be 200 ms; a 200 ms bound is CI-timing dependent and left unautomated.
- QA-041 not-automated: needs a pyproject.toml diff against main (git); no test written.
- QA-042 pass: W/test_extractor.py::test_demo_parser_untouched, W/../test_shared.py::test_demo_html_parser_output_unchanged
- QA-043 not-automated: coverage and mutation gates are CI tools, not unit tests.

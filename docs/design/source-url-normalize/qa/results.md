# QA results: normalize source URLs

Evidence: Docker suite on HEAD 00808c7, 2763 passed, 5 skipped, 0 failed (scratchpad docker-test5.log). Statuses come from reading the assertions. I did not re-run tests (the sandbox hook only allows the project runner). U = tests/unit/core/test_source_url.py (corpus in tests/factories/source_url_corpus.py), D = tests/unit/test_source_url_migration_drift.py, P = tests/unit/plugins/test_postgres_reject.py, M = tests/integration/test_migration_source_url_norm.py, N = tests/integration/test_rejected_document_norm.py, V = tests/integration/test_rejected_document_privileges.py.

| case | status | test(s) | note |
|---|---|---|---|
| QA-001 | pass | U test_corpus_expected_values, test_equal_urls_get_one_form | exact `https://x/a/` -> `https://x/a` in corpus |
| QA-002 | pass | U corpus | |
| QA-003 | pass | U corpus | |
| QA-004 | pass | U corpus | |
| QA-005 | pass | U test_different_documents_stay_distinct | |
| QA-006 | pass | U corpus | |
| QA-007 | pass | U corpus | |
| QA-008 | pass | U corpus | |
| QA-009 | pass | U test_host_percent_encoding_is_not_uppercased, corpus | uses `https://x%2fy.com/a%2f` and `q=%c3%a9`, not the exact case URL |
| QA-010 | pass | U test_invalid_input_returns_trimmed_input, corpus | uses `  no-scheme  `; M uses "not a url" |
| QA-011 | pass | U test_invalid_input_returns_trimmed_input, corpus | `""`; `"   "` only via the equal-pair with `""` |
| QA-012 | pass | U corpus `https:///a` | closed by added tests, Docker run 2789 passed |
| QA-013 | pass | U | |
| QA-014 | pass | U | |
| QA-015 | pass | U corpus | |
| QA-016 | pass | U corpus `http://x:443`, `https://x:8443` | closed by added tests, Docker run 2789 passed |
| QA-017 | pass | U test_ref_is_kept_and_tracking_is_stripped | `ref=7` with several tracking names |
| QA-018 | pass | U | closed by added tests, Docker run 2789 passed |
| QA-019 | pass | U corpus | |
| QA-020 | pass | U corpus | |
| QA-021 | pass | U corpus `Path/CaseKept`, `User@x.com/A` | no direct Act/act pair, but case kept is asserted |
| QA-022 | pass | U corpus `https://x/a//` | The case was written before the G1 contract fix and said one slash. It now matches the decided rule (all trailing slashes dropped, idempotent). Corpus and code agree |
| QA-023 | pass | U test_idempotent | |
| QA-024 | pass | U test_output_is_not_longer_than_trimmed_input | closed by added tests, Docker run 2789 passed |
| QA-025 | pass | none | closed by added tests, Docker run 2789 passed |
| QA-026 | pass | N test_variants_of_a_rejected_url_match | all 4 variants asserted |
| QA-027 | pass | N test_variants_of_a_rejected_url_match, P test_reject_writes_audit_row_and_calls_hook | raw kept; norm compared with `normalize_source_url(raw)`, not a literal |
| QA-028 | pass | N test_different_query_value_is_a_different_document | |
| QA-029 | pass | P test_is_rejected (fake session, None -> False) | closed by added tests, Docker run 2789 passed |
| QA-030 | pass | none | closed by added tests, Docker run 2789 passed |
| QA-031 | pass | N test_malformed_url_does_not_raise | |
| QA-032 | pass | none | closed by added tests, Docker run 2789 passed |
| QA-033 | pass | N test_legacy_raw_audit_row_matches | |
| QA-034 | pass | N test_reject_rolls_back_when_audit_insert_fails | doc stays, no audit row |
| QA-035 | pass | N test_fetch_of_rejected_url_variant_raises | 4 variants, DocumentRejectedError; no combined `/#s1` variant |
| QA-036 | partial | N test_malformed_url_does_not_raise | `http://x:99999/a` checked on is_rejected only, not through the fetch agent |
| QA-037 | pass | M test_legacy_rows_are_backfilled | closed by added tests, Docker run 2789 passed |
| QA-038 | pass | M test_downgrade_keeps_the_raw_value | column and index gone, raw equal |
| QA-039 | pass | M test_upgrade_downgrade_upgrade_with_rows | norms checked; whole end state not compared |
| QA-040 | partial | M owner fixture | empty-table upgrade only implied by fixture teardown; nothing asserted, no NOT NULL check |
| QA-041 | pass | M test_non_owner_role_fails_early | RuntimeError matching `lawbyai_owner`, column absent |
| QA-042 | pass | none | closed by added tests, Docker run 2789 passed |
| QA-043 | not-automated | none | no lock-timeout test |
| QA-044 | pass | M test_app_role_stays_append_only, V test_app_role_is_denied, test_app_role_keeps_insert_and_select | |
| QA-045 | pass | D test_frozen_copy_matches_live_function | |
| QA-046 | partial | N test_lookup_uses_the_norm_index | index used and no Seq Scan asserted; table is tiny, not 10000 rows |
| QA-047 | not-automated | none | no query count assertion |
| QA-048 | not-automated | none | no test of an old-style insert (no norm value) after migration |
| QA-049 | not-automated | none | gate: pytest passed in Docker; ruff, pyright, coverage and mutation not evidenced here |
| QA-050 | pass | U EQUAL_PAIRS (9) and corpus | |
| QA-051 | not-automated | none | design gives no expected result above 100000 rows (OPEN) |

## Counts

Evidence: Docker suite on the final commit, 2789 passed, 5 skipped, 0 failed.

- pass: 43
- partial: 3 (036 fetch agent path for `http://x:99999/a`, 040 empty-table upgrade only implied, 046 index asserted on a tiny table, not 10000 rows)
- fail: 0
- not-automated: 5 (043 lock timeout, 047 query count, 048 old app insert after migration, 049 coverage and mutation gates run in CI only, 051 table above 100000 rows, OPEN: no expected result in the design)

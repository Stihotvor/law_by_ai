# QA results: qdrant-store

Unit run (2026-12-09): `.venv/bin/pytest -q` on the four unit files plus `tests/unit/test_qdrant_store_qa.py`, 70 passed.
Integration (not re-run): `tests/integration/test_qdrant_store.py`, 11 passed in Docker; full suite 3492 passed, 5 skipped.
New file: `/home/yevhend/claude-projects/law_by_ai/tests/unit/test_qdrant_store_qa.py` (unit only; no new integration test, no Docker run needed).

U = /home/yevhend/claude-projects/law_by_ai/tests/unit/test_qdrant_store.py, I = .../tests/integration/test_qdrant_store.py, N = .../tests/unit/test_net.py, T = .../tests/unit/test_tenant_validation.py, Q = .../tests/unit/test_qdrant_store_qa.py

| Case | Status | Covered by / missing part |
|---|---|---|
| QA-001 | partial | I test_count_after_upsert; upsert return value 10 not asserted on a real server (U asserts 1 on fake) |
| QA-002 | partial | I test_top1_is_query_vector; score near 1.0 not asserted |
| QA-003 | pass | I test_tenant_a_never_sees_tenant_b |
| QA-004 | partial | I test_facet_area_tax; exact hit count 3 not asserted |
| QA-005 | pass | I test_ensure_collection_idempotent (3 points, not 10) |
| QA-006 | pass | I test_tenant_a_never_sees_tenant_b (different seed counts, same rule) |
| QA-007 | pass | I test_tenant_a_never_sees_tenant_b with facets |
| QA-008 | pass | I test_count_follows_same_rule |
| QA-009 | pass | I test_no_tenant_reads_shared_only |
| QA-010 | not-automated | Quality gates (ruff, pyright, coverage, mutation) are not a test; full suite reported 3492 passed, 5 skipped; linters and mutation not run here |
| QA-011 | pass | I test_ensure_collection_idempotent |
| QA-012 | pass | I test_size_mismatch_keeps_collection; U test_ensure_collection_mismatch (exact message) |
| QA-013 | partial | U test_ensure_collection_in_parallel on a fake client; not against a real Qdrant |
| QA-014 | partial | U test_missing_collection (fake 404, no create_collection); operation name and real server not checked |
| QA-015 | partial | same as QA-014 |
| QA-016 | partial | same as QA-014 |
| QA-017 | pass | Q test_qa_017_wrong_length_upsert |
| QA-018 | pass | Q test_qa_018_wrong_length_search |
| QA-019 | pass | Q test_qa_019_nan_upsert |
| QA-020 | pass | Q test_qa_020_inf_search |
| QA-021 | pass | U test_empty_upsert (returns 0, no call) |
| QA-022 | pass | U test_validation_before_network |
| QA-023 | pass | U test_facet_value_rules |
| QA-024 | pass | U test_facet_value_rules |
| QA-025 | pass | U test_facet_value_rules |
| QA-026 | partial | I test_list_facet; no housing point in seed |
| QA-027 | pass | U test_facet_value_rules |
| QA-028 | pass | U test_validation_before_network |
| QA-029 | pass | U test_validation_before_network |
| QA-030 | partial | Limit 101 rejected (U); search with limit 100 returning 20 hits not tested |
| QA-031 | pass | I test_no_tenant_reads_shared_only; U test_no_tenant_reads_shared_only |
| QA-032 | pass | I test_reupsert_replaces |
| QA-033 | pass | U test_context_used_without_argument, test_write_uses_context_tenant; I test_tenant_a_never_sees_tenant_b (context search) |
| QA-034 | partial | U test_argument_beats_context covers search; upsert with argument over context not tested |
| QA-035 | pass | I test_write_with_no_tenant; U test_write_without_tenant |
| QA-036 | partial | U test_shared_write, I seeded shared points visible to A; visibility to tenant B not asserted |
| QA-037 | pass | U test_caller_cannot_set_tenant |
| QA-038 | pass | U test_caller_cannot_set_tenant |
| QA-039 | pass | Q test_qa_039_shared_marker_on_search (asserts any exception, type not pinned) |
| QA-040 | pass | Q test_qa_040_shared_literal_search; U test_read_rejects_shared_literal_and_bad_id |
| QA-041 | pass | Q test_qa_041_shared_literal_upsert |
| QA-042 | pass | Q test_qa_042_invalid_tenant_ids |
| QA-043 | pass | Q test_qa_043_valid_tenant_ids (fake client) |
| QA-044 | partial | Not covered: every integration point has area; needs a point without area on a real server |
| QA-045 | pass | U test_facet_keys_in_payload |
| QA-046 | pass | Q test_qa_046_non_str_status_upsert |
| QA-047 | pass | U test_hit_payload_is_clean |
| QA-048 | pass | U test_stable_id, test_id_mapping_is_fixed (fixed UUID5 value implies same id across collections) |
| QA-049 | partial | U test_error_message_is_safe (ConnectError, safe message); real stopped service and timing not run |
| QA-050 | pass | U test_error_message_is_safe (message is exactly `qdrant <op> failed: <ExcType>`) |
| QA-051 | not-automated | Needs a server that delays 5 s; timeout value passing to client not asserted |
| QA-052 | pass | U test_key_over_http; N test_key_over_http_to_remote_host |
| QA-053 | pass | Q test_qa_053_key_over_http_loopback; N test_key_over_http_to_loopback |
| QA-054 | pass | Q test_qa_054_key_over_https |
| QA-055 | pass | Q test_qa_055_invalid_vector_size (0, -3, abc) |
| QA-056 | pass | Q test_qa_056_invalid_timeout (0, -1, abc) |
| QA-057 | pass | N test_qdrant_settings_defaults_and_bounds |
| QA-058 | not-automated | Needs Docker container restart; Docker not run |
| QA-059 | pass | Orchestrator: full Docker suite on 2026-12-09 started the stack from this compose file (config valid); healthcheck probe verified against the pinned image |
| QA-060 | pass | Orchestrator: first run showed test waits for qdrant service_healthy ("dependency failed to start" while unhealthy); after the tmpfs fix the suite ran 3492 passed |
| QA-061 | partial | U test_ensure_collection_creates (5 index calls, right keys); real index list not read |
| QA-062 | partial | U test_ensure_collection_on_conflict (indexes recreated on existing collection); real index drop not tested |
| QA-063 | partial | Size mismatch tested (U, I); dot distance not tested |
| QA-064 | pass | T test_fetch_agent_keeps_its_error |
| QA-065 | pass | T test_fetch_agent_keeps_its_error (`_check_tenant(None) is None`); shared rows save path not run |
| QA-066 | pass | N test_llm_config_keeps_its_behaviour (message text and no-URL not asserted) |

Counts: pass 47, partial 16, fail 0, not-automated 3 (total 66; all 70 unit tests passed).
No product bugs found.

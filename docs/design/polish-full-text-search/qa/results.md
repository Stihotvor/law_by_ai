# Results: Polish full-text search

## Memory (2026-12-24, production Compose file, documents of 5,000,000 characters)

| Service | Peak | Old limit | New limit | Note |
|---|---|---|---|---|
| `init` | 144 MiB | 128m | 256m | Killed at 128m while the migration filled two documents. |
| `seed-demo` | 96 MiB | 128m | 128m | |
| `app` | 227 MiB | 256m | 256m | Includes one extra Python process of the test. |
| `celery-worker` | 487 MiB | 304m | 640m | Two real tasks at once. At 304m both child processes were killed. Idle peak: 271 MiB. |
| `postgres` | 128 MiB | 128m | 128m | No kill. Private memory 5 MiB, the rest is file cache and shared buffers. |

The method differs from `specs/T3.md` in one point: the worker tasks ran as real Celery tasks,
sent from another container. A save started with `exec` adds a process to the container and reads too high.

## Cases

Unit run on 2026-12-24: `tests/unit/core/test_polish_text.py` and `tests/unit/plugins`, 325 passed.
Integration tests were not run by the QA engineer. "Run pending" means a test exists and its result is not known.
I = `tests/integration/test_fts_search.py`, U = `tests/unit/`.

| Case | Result | Test or reason |
|---|---|---|
| QA-001 | pass | Docker suite: I `test_inflected_forms_match`. |
| QA-002 | pass | Docker suite: I `test_qa_002_*`. |
| QA-003 | pass | Docker suite: I `test_ambiguous_word_matches_each_base_form`. |
| QA-004 | pass | Docker suite: I `test_qa_004_*`. |
| QA-005 | pass | U `plugins/test_search_documents_qa.py` `[qa_005]`. |
| QA-006 | pass | U `plugins/test_search_documents_qa.py` `[qa_006]`. |
| QA-007 | pass | Docker suite: I `test_qa_007_*`. |
| QA-008 | pass | Docker suite: I `test_words_are_joined_with_and_forms_with_or`. |
| QA-009 | pass | Docker suite: I `test_qa_009_to_012_query_text[qa_009_repeat]`. |
| QA-010 | pass | Docker suite: I `[qa_010_cap]`. Unit cap test passes. |
| QA-011 | pass | Docker suite: I `[qa_011_long_word]`. Unit test passes. |
| QA-012 | pass | Docker suite: I `[qa_012_soft_hyphen_nfd]`. Unit test passes. |
| QA-013 | pass | Docker suite: I `test_qa_013_*`. |
| QA-014 | pass | Docker suite: I `test_qa_014_*`. |
| QA-015 | partial | Passes in the Docker suite, but narrower than the case: `tests/integration/plugins/test_postgres.py::test_search_limit_truncates` (5 documents, limit 3, not 15 and 10). |
| QA-016 | pass | Docker suite: I `test_tenant_read_rules`. |
| QA-017 | pass | Docker suite: I `test_tenant_read_rules`. |
| QA-018 | pass | Docker suite: I `test_qa_018_019_*`. |
| QA-019 | pass | Docker suite: I `test_qa_018_019_*`. |
| QA-020 | pass | Docker suite: I `test_qa_020_*`. |
| QA-021 | pass | Docker suite: I `test_qa_021_*`. |
| QA-022 | pass | Docker suite: I `test_qa_022_*`. |
| QA-023 | pass | Docker suite: I `test_qa_023_*`. |
| QA-024 | pass | Docker suite: I `test_qa_024_*`. |
| QA-025 | partial | Passes in the Docker suite, but narrower than the case: I `test_qa_025_*`. Runs the three commands in process, not in one shell script. |
| QA-026 | pass | Docker suite: I `test_qa_026_*`. |
| QA-027 | partial | Passes in the Docker suite, but narrower than the case: I `test_offline_upgrade_emits_schema_and_comment` (does not count columns or indexes). |
| QA-028 | partial | Passes in the Docker suite, but narrower than the case: I `test_search_uses_the_gin_index` (does not create 20 documents). |
| QA-029 | pass | Docker suite: I `test_qa_029_*`. |
| QA-030 | pass | Docker suite: I `test_analyser_failure_stops_the_write`. Unit load-error test passes; the error is not wrapped. |
| QA-031 | pass | U `plugins/test_search_documents_qa.py`; `RuntimeError` from the load reaches the caller unwrapped. |
| QA-032 | pass | Docker suite: I `test_qa_032_*`. |
| QA-033 | not-automated | Needs an arm64 host and an install. |
| QA-034 | pass | Docker suite: I `test_qa_034_*`. |
| QA-035 | pass | Owner decision 2026-12-24: the pass rule for `postgres` is no kill. Peak 128 of 128 MiB, private memory 5 MiB, the rest is file cache. Other services are at or below 90 percent. |
| QA-036 | pass | `git diff origin/main` on the Compose file changes `init` and `celery-worker` only. |
| QA-037 | not-automated | Quality gate, run by the coordinator. |
| QA-038 | partial | Passes in the Docker suite, but narrower than the case: I `test_qa_038_*` (store filter, not the page UI). |
| QA-039 | pass | Built the runtime image: `THIRD_PARTY_NOTICES.md` is present with the Morfeusz notice. |

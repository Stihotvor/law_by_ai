# QA results: bureaucracy assistant (round 1, after the scorer fix)

Run: `.venv/bin/pytest tests/unit/agents/bureaucracy_assistant tests/unit/evals tests/unit/test_mutation_config.py --cov=agents.bureaucracy_assistant --cov-branch`
Summary: 182 passed, 0 failed. Package coverage 100% line and branch (184 stmts, 32 branches).
New tests: /home/yevhend/claude-projects/law_by_ai/tests/unit/agents/bureaucracy_assistant/test_qa_end_to_end.py (Q)
Prefixes: A = tests/unit/agents/bureaucracy_assistant, E = tests/unit/evals.

Counts: pass 47, partial 2, fail 0, not-automated 1 (49 total).

Scores now: "pesel", "how do I get a PESEL" and "jak uzyskać numer PESEL" all give pesel 0.508, tax-id 0.492. The gap (0.016) is inside the near-tie margin 0.05, so a model call decides. "Poland" gives tax-id 0.463 (< 0.5, refused).

Model dependence: the cases marked MODEL below pass with a fake model that answers `pesel`. If the real model answers `tax-id`, the score 0.492 is under min_confidence 0.5, so the result is a refusal (NoReliableAnswer with the notice), never a tax-id checklist. A checklist for these questions therefore needs the model to pick pesel.

## Round 0 (before the fix)
7 fails. QA-001, 004, 005, 010, 023, 038: pesel and tax-id both scored 0.385 (< 0.5), so every PESEL question was refused even when the model picked pesel. QA-026: "Poland" scored 0.556 and returned a tax-id checklist.

| Case | Result | Test or reason |
|---|---|---|
| QA-001 | pass (MODEL) | Q::test_qa_001_pesel_checklist |
| QA-002 | pass (MODEL: residence-card ties with tax-id) | Q::test_qa_002_residence_card_checklist |
| QA-003 | pass | Q::test_qa_003_tax_id_checklist |
| QA-004 | pass (MODEL) | Q::test_qa_004_step_citation_fields |
| QA-005 | pass (MODEL) | Q::test_qa_005_agent_never_marks_a_step_done |
| QA-006 | pass | Q::test_qa_006_notice_on_all_six_branches; A/test_agent.py::test_notice_on_every_branch |
| QA-007 | pass | A/test_agent.py::test_notice_cannot_be_dropped_by_question; Q::test_qa_007 |
| QA-008 | pass | Q::test_qa_008_advice_request_english |
| QA-009 | pass | Q::test_qa_009_advice_request_polish |
| QA-010 | pass (MODEL) | Q::test_qa_010_procedure_question_is_not_advice |
| QA-011 | pass | Q::test_qa_011_off_topic_question |
| QA-012 | pass | Q::test_qa_012_tie_resolved_by_model |
| QA-013 | pass | Q::test_qa_013_two_procedures_never_merged |
| QA-014 | pass | A/test_agent_llm.py::test_near_tie_makes_one_call |
| QA-015 | pass | A/test_agent_llm.py::test_no_near_tie_makes_no_call |
| QA-016 | pass | Q::test_qa_016; A/test_agent_llm.py::test_at_most_one_call_per_question |
| QA-017 | pass | A/test_agent_llm.py::test_slug_outside_candidates_is_refused (slug "tax-id-other") |
| QA-018 | pass | Q::test_qa_018_listed_slug_that_is_not_a_candidate |
| QA-019 | pass | Q::test_qa_019_blank_question |
| QA-020 | pass | Q::test_qa_020_empty_question |
| QA-021 | pass | Q::test_qa_021_question_of_4000_characters |
| QA-022 | pass | Q::test_qa_022; A/test_agent.py::test_too_long_question |
| QA-023 | pass (MODEL) | Q::test_qa_023_polish_question_with_shared_token |
| QA-024 | pass | Q::test_qa_024 |
| QA-025 | pass | Q::test_qa_025_other_language |
| QA-026 | pass | Q::test_qa_026_one_weak_term_does_not_pass |
| QA-027 | pass | Q::test_qa_027_score_range; A/test_lexical_retriever.py |
| QA-028 | pass | Q::test_qa_028 |
| QA-029 | pass | Q::test_qa_029 |
| QA-030 | pass | A/test_agent.py::test_procedure_vanished |
| QA-031 | pass | A/test_agent_llm.py::test_llm_failure_raises_assistant_error[error0] |
| QA-032 | pass | same test, [error1] |
| QA-033 | pass | Q::test_qa_033 |
| QA-034 | pass | A/test_agent.py::test_reader_store_error_is_mapped |
| QA-035 | pass | A/test_agent_llm.py::test_config_error_propagates |
| QA-036 | pass | Q::test_qa_036_error_message_hides_question |
| QA-037 | pass | Q::test_qa_037_nothing_is_stored |
| QA-038 | pass (MODEL) | Q::test_qa_038_repeated_question_gives_same_result |
| QA-039 | pass | A/test_seed_procedures.py |
| QA-040 | pass | E/test_in_scope_and_no_steps_thresholds |
| QA-041 | pass | E/test_in_scope_and_no_steps_thresholds |
| QA-042 | pass | E/test_eval_set_sizes; Q::test_qa_042 |
| QA-043 | not-automated | Needs the real local model on a 4 GB machine and a person. run_timed is tested. |
| QA-044 | pass | Coverage run above: 100% line and branch |
| QA-045 | partial | tests/unit/test_mutation_config.py covers config, docs, CI text. Missing: mutation script parsing the config (mutmut, CI-only). |
| QA-046 | pass | Q::test_qa_046 |
| QA-047 | pass | A/test_types.py::test_candidate_rejects_bad_score |
| QA-048 | pass | Q::test_qa_048 |
| QA-049 | partial | Q::test_qa_049 checks refusal, notice, at most 3 sources, 0 model calls. Missing: language "pl" is not exposed on NoReliableAnswer. |

Not run: ruff and pyright were blocked by the sandbox hook. A docstring-only leftover test_qa_probe_tmp.py in the test folder should be deleted.

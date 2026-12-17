# QA results: Ask page refusal shows no sources

Run: `.venv/bin/pytest -q tests/unit/ui/test_ask_page.py` in /home/yevhend/claude-projects/law_by_ai, 37 passed, 0 failed.
Test file: /home/yevhend/claude-projects/law_by_ai/tests/unit/ui/test_ask_page.py

### QA-001
- Test: test_refusal_shows_message_hint_and_no_sources_and_saves_one_row
- Result: pass

### QA-002
- Test: test_qa_002_live_refusal_three_sources_no_quote_no_link (new)
- Result: pass

### QA-003
- Test: test_refusal_shows_message_hint_and_no_sources_and_saves_one_row
- Result: pass

### QA-004
- Test: test_qa_004_live_refusal_zero_sources (new)
- Result: pass

### QA-005
- Test: test_qa_005_history_refusal_with_citation_hides_it (new), test_history_refusal_entry_shows_hint_and_no_sources
- Result: pass

### QA-006
- Test: test_history_entry_shows_its_stored_notice
- Result: pass

### QA-007
- Test: test_answer_shows_checklist_confidence_source_and_notice
- Result: pass

### QA-008
- Test: test_history_answer_entry_shows_time_kind_confidence_and_citations
- Result: pass

### QA-009
- Test: test_qa_009_markup_in_refused_question_is_plain_text (new)
- Result: pass

### QA-010
- Test: test_qa_010_repeated_refusal_submission (new)
- Result: pass

### QA-011
- Test: test_blank_question_shows_message_and_keeps_history
- Result: pass

### QA-012
- Test: test_qa_012_history_refusal_and_answer_together (new)
- Result: pass

Store-level checks (stored data unchanged) are covered by the Docker suite, passed in scripts/gate.sh.

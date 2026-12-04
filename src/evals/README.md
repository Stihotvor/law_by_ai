# Evals

Model and retrieval evaluations (ADR-0009), run on Polish legal texts.

- `embedding_evals.py` — embedding model comparison
- `ocr_evals.py` — OCR model comparison
- `hybrid_search_evals.py` — precision/recall on legal queries

## Bureaucracy assistant eval

`bureaucracy_assistant.py` holds 30 English in-scope questions (10 for each of
`pesel`, `residence-card`, `tax-id`), 10 off-topic and 10 advice questions (some Polish). CI runs it on the
deterministic path with a fake model (`tests/unit/evals/test_bureaucracy_assistant_eval.py`).

Manual run with the real local model (not run in CI; the result goes into the test results
of the design record):

1. Start the local model as for the app and set the LLM settings.
2. Build `BureaucracyAssistantAgent` with a real `ChatModel`, `LexicalRetriever` and a
   `ProcedureService` over the seed procedures (see the test for how to load them).
3. Call `evals.bureaucracy_assistant.run_timed(agent, print)`. It prints one line per
   question (ok or FAIL, latency, expected slug) and a summary with the counts and p95.

Targets: at least 27 of 30 in-scope questions right, 20 of 20 with no steps, p95 of 10
seconds or less per question on 4-6 GB RAM.

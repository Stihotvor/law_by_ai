# Evals

Model and retrieval evaluations (ADR-0009), run on Polish legal texts.

The OCR eval is `scripts/eval_ocr.py`.

## Bureaucracy assistant eval

`bureaucracy_assistant.py` holds 30 English and 30 Polish in-scope questions (10 of each for
`pesel`, `residence-card`, `tax-id`), 10 off-topic and 10 advice questions (some Polish). CI runs it on the
deterministic path with a fake model (`tests/unit/evals/test_bureaucracy_assistant_eval.py`).

`scripts/eval_bureaucracy.py` runs all questions, and 10 Ukrainian ones, without a model. It
writes `docs/evals/bureaucracy.md` with the results, the citations and the link status. The
owner fills the Judgement column there. A rerun keeps it.

Manual run with the real local model (not run in CI; the result goes into the test results
of the design record):

1. Start the local model as for the app and set the LLM settings.
2. Build `BureaucracyAssistantAgent` with a real `ChatModel`, `LexicalRetriever` and a
   `ProcedureService` over the seed procedures (see the test for how to load them).
3. Call `evals.bureaucracy_assistant.run_timed(agent, print)`. It prints one line per
   question (ok or FAIL, latency, expected slug) and a summary with the counts and p95.

Targets: at least 27 of 30 in-scope questions right in each language, 20 of 20 with no steps, p95 of 10
seconds or less per question on 4-6 GB RAM.

## Search eval corpus

`search_corpus.py` reads the list of acts (`data/eval/sources.md`), the 60 questions
(`data/eval/queries.jsonl`, the same 20 in Polish, English and Ukrainian) and computes recall@5.
The texts are not in the repository yet: the owner approves the list first.

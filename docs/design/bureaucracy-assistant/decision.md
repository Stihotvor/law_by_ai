# Decision: bureaucracy assistant agent

## Context

Issue: the agent returns an ordered checklist for a question like "how do I get a PESEL". Information only. Every step has a citation and the state `needs_confirmation`. The procedure knowledge base, citation scoring, the notice and the LLM client are on `main`. The knowledge base looks up a procedure by exact slug only and has no retriever, so the agent needs its own matching and a confidence source. See `requirements.md`.

## Options

1. Path 1, rules pipeline: code lexicon decides the match, no LLM. Effort S.
2. Path 2, LLM router: one LLM call picks the slug and gives its own score. Effort S. Weakest: the model fakes the gate.
3. Path 3, hexagonal cascade: a retriever port with a lexical default adapter, one LLM call only for near-ties. Effort M.
4. Path 4, data-first: aliases and Polish text in the procedure data. Effort M, plus a migration and a Polish review.

## Decision

Path 3, with Polish step text deferred (picked at G1).

Fixed points that come from the reviews:
- **Names.** Package `src/agents/bureaucracy_assistant/`. Class `BureaucracyAssistantAgent` (ADR-0008). One sync method `answer(question) -> Checklist | NoReliableAnswer`. No `lang` argument. The agent detects the language and returns it in `Checklist.language`.
- **Result types.** `Checklist` is new. No-answer and advice results reuse `core.citations.NoReliableAnswer` (advice gives an empty `closest_sources`). No new refusal type and no second `NoReliableAnswer`.
- **Port.** `ProcedureRetriever.search(question, limit) -> list[Candidate]`. `Candidate.score` is on an absolute scale: 0.0 when no term overlaps, never normalised against the top hit. The adapter clips the score to at most 1.0, because `decide` raises `ValueError` outside [0, 1]. The default `LexicalRetriever` reads through `ProcedureService` and folds Polish diacritics. The data has no Polish terms, so a Polish question matches only by a shared token such as PESEL, NIP or MOS. Real Polish matching moves to the separate Polish data issue (this was found by the first eval run: 12 of 30 mixed in-scope questions matched, and no constant reached 27).
- **Gate.** The retriever score is `retrieval_score` in `decide()`. `min_confidence` comes from `Settings`. The score formula is tuned on the eval set so that one weak term does not pass the default 0.5.
- **Step join.** The step key is passed as `ScoredHit.document_id`, so a surviving citation maps back to its step. URLs can repeat across steps.
- **Holes.** If `decide()` drops any step, the result is `NoReliableAnswer`. A partial checklist is never returned. In that case `closest_sources` holds the citations that `decide` kept, at most 3.
- **Known limit.** A step accepts an https `source_url` up to 2048 characters and internal hosts, but `decide` drops URLs over 1024 characters and internal hosts. A procedure with such a step always gives `NoReliableAnswer`. The three seed procedures must pass this check in a test. An import-time check is a follow-up.
- **LLM.** At most 1 call. Eligible candidates are those with score >= `min_confidence`. No eligible candidate gives `NoReliableAnswer` with no call. One eligible candidate, or a second eligible candidate not within `NEAR_TIE_MARGIN` of the top, picks the top with no call. The call runs only when two eligible candidates are within the margin, and it picks one of those two slugs. A slug outside the candidates gives `NoReliableAnswer`. The result carries the other candidate as `runner_up`, so the UI can say the question named two procedures. Steps are never merged. `LLMError`, `LLMTimeoutError` and `ProcedureStoreError` become `BureaucracyAssistantError`. `LLMConfigError` is not an `LLMError` and is a setup fault, so it propagates unchanged.
- **Order.** Length check, blank check and the deterministic advice guard run before retrieval and before any LLM call.
- **Notice.** Added by code on every result.
- **Eval.** The 50-question set lives in `src/evals/`. Its deterministic part runs in CI with a fake `ChatModel` as the 27/30 and 20/20 test. The run with the real local model is manual.
- **Mutation scope.** Widen the CI mutation scope to the new package (plan task), because coverage there must be 100% already. The task edits `source_paths` and `pytest_add_cli_args_test_selection` in `pyproject.toml` and the mutation text in `CONTRIBUTING.md` (lines 83-91).

## Consequences

- Polish step text is not in this issue. It needs a separate data issue (aliases or `text_pl`, migration, reviewed Polish text, DBA gate). The UI localises labels from `Checklist.language`.
- The issue text is stale: it says `src/agents` is empty, uses the file `src/agents/bureaucracy.py` and a flat test file. It needs a scope edit.
- A later hybrid search (the search issue) replaces only the `LexicalRetriever` adapter. The agent does not change.
- A procedure added later is matched by its title and step text with no extra table.
- The lexical scorer may miss paraphrases. A miss gives "no reliable answer", never a wrong checklist.
- Known limit: the advice guard is a deterministic phrase list (English and Polish) and it normalises whitespace. A paraphrased advice question with none of the listed phrases (for example "Should I file a complaint about my PESEL application?") is not caught. It may return a checklist from the reviewed procedure with the notice. Questions with a listed phrase return no steps. Wider detection (a classifier or a broader rule) is a design decision for the owner and is not part of this issue.
- p95 latency is a manual measurement, not a CI gate.

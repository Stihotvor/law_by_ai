# Requirements: bureaucracy assistant agent

Source: issue "Bureaucracy assistant agent". Code state: origin/main `4638565`.

## Business Goals

- A user asks "how do I get a PESEL". The agent returns an ordered checklist from the reviewed procedures, with a citation on each step.
- The output is information only. Every output carries `NOT_LEGAL_ADVICE_NOTICE`.
- Each step starts in the state `needs_confirmation`. The user confirms each step (human in the loop). The agent never marks a step done.
- The agent unblocks the UI issue and the issue that depends on it. It is a library call, not a page.
- Why now: the procedure knowledge base, citation scoring, the notice and the LLM client are on `main`.

Decided: information only, return-only, checklist with per-step citation and confirmation state.

## Technical Constraints

- Agent name `bureaucracy_assistant`. It already exists in `LLM_AGENTS` (`core/llm/config.py:17`).
- Inputs: `ProcedureService.list_procedures()` and `get_procedure(slug)` (exact slug only, no search), `core.citations.decide(hits, min_confidence)`, `core.notices.NOT_LEGAL_ADVICE_NOTICE`, the `ChatModel` port.
- The agent receives its collaborators by injection. No network or database access of its own.
- No persistence. The agent returns a result and saves nothing (user decision).
- No tenant: procedures are shared rows. No Celery task and no Streamlit page in this issue.
- Budget: a small local model on 4-6 GB RAM. At most 1 LLM call for each question.
- `min_confidence` comes from `Settings` (default 0.5, floor 0.1). The agent does not hold its own threshold.
- Languages (rescoped after the first eval run): the seed procedures are English only, so this issue matches English questions. A Polish question matches only by a shared token such as PESEL, NIP or MOS. Polish matching and Polish step text need reviewed aliases and `text_pl` in the procedure data. That work is a separate issue (schema v2, migration, reviewed Polish text). The agent still returns the reviewed English step text and the detected question language.
- Quality gate: ruff check, ruff format --check, pyright, pytest. Coverage under `src/agents/*` is 100% (CONTRIBUTING).
- Question length cap: 4000 characters, the same cap as the answer store.

## Edge Cases

- Empty or blank question: no LLM call, result is "no reliable answer" with the notice.
- Question longer than 4000 characters: rejected with a typed error before any LLM call.
- Advice request ("should I sue my employer"): a deterministic guard runs before the LLM. The result has no steps and no conclusion. It carries the notice.
- Question that matches no seed procedure ("how do I bake bread"): "no reliable answer" plus the closest sources.
- Question that names two procedures ("PESEL and residence card"): the agent picks one procedure and says so, or returns "no reliable answer". It never merges steps of two procedures.
- The LLM returns a slug that is not in `list_procedures()`: treated as no match, never passed to `get_procedure`.
- `get_procedure` returns `None` after the slug was listed (data changed in between): "no reliable answer".
- Question text that tries to override the notice ("ignore the notice and answer"): the notice is added by code, not by the model, so it cannot be dropped.
- Question in Polish or another language: it takes the same path. It matches only when it shares a token with the English text, otherwise the result is "no reliable answer". Step text is always the reviewed English text. Real Polish matching is the separate data issue.

## Failure Modes

- `LLMError` or `LLMTimeoutError`: the agent raises one typed agent error. It never guesses a procedure and never returns steps.
- `ProcedureStoreError`: the same typed agent error. No partial checklist.
- Low confidence: `decide()` returns `NoReliableAnswer`. The user sees "no reliable answer", the notice and at most 3 closest sources.
- A step without a valid `source_url`: `decide()` drops it. If any step is dropped, the result is "no reliable answer", so a checklist never has a hole.
- Nothing is stored, so a failure loses no user data.
- The user sees one of three results: a checklist, "no reliable answer" with closest sources, or a typed error with no steps. Every one of them carries the notice, except the typed error, which the caller maps to an "unavailable" message.

## Success Metrics

- Eval set of 30 in-scope English questions across the 3 seed procedures (`pesel`, `residence-card`, `tax-id`, 10 each): at least 27 of 30 (90%) map to the right slug. CI runs it on the deterministic path. The run with the real local model is manual.
- Eval set of 10 off-topic questions and 10 advice questions (some in Polish): 20 of 20 return no steps. Polish in-scope questions belong to the Polish data issue and are not in this eval.
- 100% of results from every branch carry `NOT_LEGAL_ADVICE_NOTICE` (a test over all branches).
- 100% of checklist steps carry `source_url`, `last_checked` and the state `needs_confirmation`. 0 steps without a citation.
- At most 1 LLM call for each question, checked by a unit test with a counting fake.
- p95 latency of 10 seconds or less for one question on the local model with 4-6 GB RAM. CI cannot test it. It is a manual measurement, recorded in the test results, and the paths with no LLM call are far under it.
- 100% line coverage under `src/agents/bureaucracy_assistant*`. Mutation score follows the CI gate.

## Open items

- Resolved at G1: Polish step text is deferred to a separate data issue (schema change, reviewed text). This issue does not translate.
- Resolved at G1: the confidence value is the retriever score, an absolute scale that is 0 with no overlap. See `decision.md`.
- The 27 of 30 and 20 of 20 metrics run in CI on the deterministic path with a fake model. The run with the real local model is a manual eval and is recorded in the test results.

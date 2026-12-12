# Brief: Ask page with cited answers

## Overview
A signed-in user asks a question on a new Ask page. The bureaucracy assistant answers with a checklist of cited steps, or with a refusal. The page shows one confidence score, a source link per step and the not-legal-advice notice. The page saves each result in the answer store and lists the last 20 answers of the user. The work ships in 3 PRs: agent and caps, store accessor and citation component, then the page.

## Analysis
Facts from the code (2026-12-12):
- The agent computes an `Answer` in `_decide` (`agent.py:153`) and drops it in `_checklist` (`agent.py:161-180`). `Checklist` has no confidence and no citations (`types.py:42-51`). The store needs an `Answer` or a `NoReliableAnswer`.
- Every hit of one procedure gets the same score (the candidate score), so all citations carry one confidence. `Answer.confidence` is that value.
- The agent refuses when `decide` drops any step (`agent.py:156-157`). So a checklist always holds all steps of the procedure, and the citations are in step order.
- `QuestionTooLongError` is a subclass of `BureaucracyAssistantError` (`errors.py:4-8`).
- The SQL procedure adapter wraps `SQLAlchemyError` in `ProcedureStoreError` (`procedures.py:62-72`). The agent wraps `ProcedureStoreError` in `BureaucracyAssistantError`. A raw `SQLAlchemyError` reaches the page only from the wiring step (`PostgreSQLStore.initialize`, called by `procedure_repository()`).
- `PostgresAnswerStore` needs an `Engine` (`answers.py:167`). The engine is private (`postgres.py:203`). `procedure_repository()` (`postgres.py:251-260`) is the pattern for an accessor.
- Step key and step text have no cap (`models.py:68-69`). The store caps `document_id` at 64 and `quote` at 4000 (`core/answers.py:21-24`). The 3 seeds are far below: at most 6 steps, keys up to 31 characters, texts up to about 370 characters.
- `get_store()` is a process-wide `st.cache_resource`. The Procedures page builds its service on each rerun for this reason.
- No code builds the agent or `LLMClient` yet. `LLMClient(settings)` does no network I/O at construction and closes as a context manager.
- `tests/unit/agents/bureaucracy_assistant/test_seed_procedures.py` already checks that `decide` keeps every seed step. It does not check the store rules.

## Goals vs Non-Goals
Goals:
- One cited checklist per question, with one confidence, links and the notice.
- Refusals and errors show fixed messages.
- Each result is saved per tenant. History lists the last 20 answers of the user.
- No procedure can be imported that breaks the answer caps.
- One https-only link rule, used by the Procedures page and the Ask page.

Non-goals:
- Checklist progress, legal-document search, a migration, a Celery task, a full checklist from history, a host allowlist for the LLM client.

## Alternatives Weighed

### How the page gets the stored answer
A. Keep the `Answer` on the `Checklist` (chosen).
- Mechanism: add a field `answer: Answer` (no default) to `Checklist`. `_checklist` sets it from the `decide` result.
- Trade-off: one new field and one changed test constructor. The confidence has one source, the scoring rule in `core/citations.py`.
- When it fails: a future agent filters steps after `decide`. Then the checklist and the answer can differ. A unit test that compares step keys and citation `document_id` values guards this.

B. The page rebuilds the `Answer` from the checklist steps.
- Mechanism: the page builds `Citation` objects from steps and takes the confidence from somewhere.
- Trade-off: no agent change. But `Checklist` has no score, so the page must guess or re-run `decide` with the threshold.
- When it fails: always for confidence. The page would compute a value that the agent did not decide. The refinement forbids this.

C. Store the full checklist (new columns or a JSON column).
- Mechanism: a migration adds `procedure_slug`, `procedure_revision` or a checklist payload to `answer`.
- Trade-off: history can rebuild the checklist. It costs a migration, a DBA review and new RLS checks in this slice.
- When it fails: it delays the first user-visible flow. The owner moved it to a follow-up issue.

### Where the import caps live
A. In `ProcedureService.import_procedure` (chosen).
- Mechanism: after the parse, the service checks the step count, the step text length and the step key length. It raises `ProcedureValidationError` with the step key.
- Trade-off: old stored rows stay readable. The rule is in one write path.
- When it fails: a writer that skips the service (direct SQL) can still store a long step. The answer store then refuses the save with `ValueError`, and the page shows "History not saved."

B. In the pydantic model validators.
- Mechanism: `Field(max_length=...)` on `Step.key`, `Step.text` and `Procedure.steps`.
- Trade-off: one place for all paths, also the parser.
- When it fails: `get_procedure` raises on any stored row over the cap. The agent and the Procedures page then fail for that procedure.

### Where the agent call runs
A. In the request (chosen, owner default).
- Mechanism: the page calls `agent.answer` in the script body.
- Trade-off: no queue and no polling UI. The call blocks the script for its duration. The model runs only on a near tie, and the LLM client has a hard deadline.
- When it fails: a slow model on a near tie keeps the page busy up to the deadline.

B. In a Celery task.
- Mechanism: the page queues a task and polls, as the Fetch page does.
- Trade-off: no blocking. It adds a task, a status store, retries and a tenant argument.
- When it fails: for a lexical answer that takes milliseconds, the queue adds more delay than it saves.

## Key Decisions
- The `Checklist` carries its `Answer`. The page saves `checklist.answer` and never computes a confidence.
- Caps are checked at import only. Each constant names the answer cap it must match.
- `PostgreSQLStore.answer_store()` follows `procedure_repository()`.
- One shared citation component holds the https-only link rule and the plain-text rendering.
- The agent runs in the request. Refusals are saved. A near tie with no model shows "The assistant is not available. Try again later."
- History is lossy in this slice. The follow-up issue adds `answer.procedure_slug` and `answer.procedure_revision`.

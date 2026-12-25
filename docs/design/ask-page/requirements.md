# Requirements: Ask page with cited answers

Source: the refined issue (refinement of 2026-12-11, owner defaults, 3-PR split). The plan agent checked each claim against the code on 2026-12-12. No question went to the owner. The owner defaults of the issue apply.

## Business Goals
- A signed-in `user` or `admin` asks a question about a Polish procedure and gets a checklist. Each step has its text, a source link and "verify with the office". The checklist shows one confidence score. Every result shows the not-legal-advice notice.
- Today a `user` sees only static Home text. The backend parts exist (agent, citations, answer store), but no page calls them. This is the first UI of the core MVP flow (charter: citations with confidence and source links).
- The user sees the last 20 own answers (history). Answers are saved per tenant and listed per user.
- Why now: the MVP planning date is 2027-02-28. Legal-document search comes later. The bureaucracy assistant is the only agent that can answer today.

## Scope
- PR 1: the agent keeps its `Answer` on the `Checklist`. `ProcedureService.import_procedure` refuses procedures that break the answer caps. Tests for the 3 seeds.
- PR 2: `PostgreSQLStore.answer_store()`, and a shared citation component (with the shared draft notice) that the Procedures page uses.
- PR 3: the Ask page, the history list, unit tests, one integration test, the e2e run.

## Non-goals
- No checklist progress (no `procedure_progress` table).
- No search over legal documents.
- No migration. History is lossy on purpose: it stores step text as quote, source link and confidence. It does not store title, revision or office hints. A stored answer cannot show again as a full checklist.
- No Celery task. The page calls the agent in the request.
- No change to the LLM client limits (no host allowlist).
- No URL check in the import (see Edge Cases).

## Technical Constraints
- Python 3.13, Streamlit, SQLAlchemy, PostgreSQL. Budget: 4-6 GB RAM, small local model.
- Agent: `BureaucracyAssistantAgent.answer(question) -> Checklist | NoReliableAnswer`. It raises `QuestionTooLongError` above 4000 characters. `QuestionTooLongError` is a subclass of `BureaucracyAssistantError`, so the page must catch it first.
- The model runs only on a near tie: at least 2 candidates reach `min_confidence` and the score gap is at most 0.05. `LLM_BASE_URL` defaults to `http://localhost:11434/v1`. Owner default: a near tie with no reachable model shows "The assistant is not available. Try again later."
- Store: `PostgresAnswerStore.save(user_id, question, result)`. The tenant comes from `get_current_tenant()` only. `user_id` is the session user `id` (a string, `String(64)`). `PostgreSQLStore.answer_store()` returns the concrete `PostgresAnswerStore`.
- Store caps (`src/core/answers.py`): question 1 to 4000 characters, quote at most 4000, `document_id` at most 64, at most 100 citations, list limit 1 to 100.
- Import caps (new, in `src/core/procedures/models.py`): `MAX_STEPS = 100` (matches `MAX_CITATIONS`), `MAX_STEP_TEXT_CHARS = 4000` (matches `MAX_QUOTE_LENGTH`), `MAX_STEP_KEY_CHARS = 64` (matches `MAX_DOCUMENT_ID_LENGTH`). `import_procedure` enforces them. Model validators do not, so `get_procedure` never fails on stored rows. The parser also refuses a file over `MAX_YAML_BYTES` (256 KiB).
- The page builds the answer store on each rerun. It builds the service, the agent and the LLM client only on a submit with a question that is not blank. It never caches them, because `PostgreSQLStore.close()` resets the engine. The LLM client closes at the end of the request (context manager).
- The agent call runs in the script body after the auth and tenant checks, never in a widget callback.
- Quality gate: ruff check, ruff format --check, pyright, pytest, the coverage and mutation gates of CONTRIBUTING.md, and `scripts/e2e.sh` (PR 2 and PR 3 touch `src/ui/`).

## Edge Cases
- Blank question (empty or spaces only): the page shows "Enter a question." and does not call the agent, does not build the LLM client and does not save. The history still shows.
- Plain rerun (no submit): the page shows the history and builds no LLM client.
- Question of 4001 characters: the page shows "The question is too long." and saves nothing.
- Question of exactly 4000 characters: the agent runs and the store accepts it.
- Advice question (for example "should I sue my employer"): the page shows the refusal and the notice, and saves one `no_reliable_answer` row with no citations. The row holds the question text. `ANSWER_RETENTION_DAYS` covers it.
- No procedure reaches `min_confidence` (default 0.5): the page shows the refusal, up to 3 closest sources, and the notice. It saves one `no_reliable_answer` row.
- A step URL that `decide` drops (`_valid_url` in `core/citations.py`: over 1024 characters, not http or https, a private or internal host, userinfo, a non-ASCII netloc, a bad port, whitespace, a control character or a backslash): the agent refuses the whole procedure. This is expected. The import accepts such a URL (up to 2048 characters) and does not change in this slice. A test checks that the 3 seeds have no such URL.
- A near-tie question, for example "How do I get a PESEL number?" (`pesel` 0.674, `tax-id` 0.660): the agent calls the model. With no model it shows "The assistant is not available. Try again later." The seed questions of the tests avoid near ties.
- A source URL that is not `https`: the component shows it as plain text, not as a link.
- Quote, law and title text with markdown or HTML: the page shows them with `st.text`, so nothing renders as markup.
- History with 0 answers: the page shows "No answers yet."
- No tenant in the context: the page shows the shared no-access view before the agent and the history (`list_for_user` returns `[]` with no tenant, so the page checks the tenant itself).
- A user with more than 20 answers: the history shows the newest 20.
- Double submit: two rows are saved. This is accepted.

## Failure Modes
- `QuestionTooLongError`: "The question is too long."
- `BureaucracyAssistantError` (procedure store failed, model call failed, `LLMConfigError` mapped by the agent): "The assistant is not available. Try again later."
- Any other `Exception` from the agent call: "The assistant is not available. Try again later." The page logs the class name only.
- Wiring failure (any `Exception` from `_answer_store()`, `procedure_repository()`, `answer_store()`, `min_confidence` or the LLM client build; for example `SQLAlchemyError`, `SchemaNotAtHeadError`, `ValueError`, `RuntimeError`): "Procedures cannot be read now." The page logs the class name only. A wiring failure can occur on a rerun with no submit, because the answer store is built on every rerun.
- `AnswerStoreError` or `ValueError` from `save`: the page still shows the checklist, logs one line (class name and operation), and adds "History not saved."
- `AnswerStoreError` or `ValueError` from `list_for_user`: "History cannot be read now." The ask form still works.
- No tenant (page check), or `PrincipalRequiredError` from `save`: the page shows the shared no-access view.
- No message shows raw exception text, SQL, a stack trace, a key or a URL of the LLM.

## Success Metrics
- 3 of 3 seed procedures map from the agent result to `validate_answer` with 0 `ValueError` (PR 1 unit test).
- 3 of 3 seed questions score at least 0.5 with no near tie (PR 1 unit test).
- `import_procedure` refuses 101 steps, a step text of 4001 characters and a step key of 65 characters. It accepts 100, 4000 and 64 (6 boundary tests).
- The page unit tests (AppTest, fake agent, fake store) pass 6 of 6 core cases: answer, refusal, too long, LLM error, store error, history.
- 1 integration test passes with the real `PostgreSQLStore`, the real agent and the LLM mocked at the httpx transport.
- The history query uses limit 20, within 1 to 100.
- A clear seed question (no near tie) shows a checklist in under 2 seconds on the Docker stack. The agent makes 0 model calls for it.
- `scripts/e2e.sh` passes after PR 2 and after PR 3.
- The mutation score of the PR 1 code meets the CONTRIBUTING.md gate.

## Open for the owner
- OPEN: the 3 seeds are AI drafts that wait for the owner review. The Ask page shows `PROCEDURE_DRAFT_NOTICE`, the shared constant in `src/ui/components/citations.py` that the Procedures page uses too. The owner removes it in one place after the review. Risk if accepted as is: none for this slice.
- OPEN: the import accepts step URLs that `decide` drops (over 1024 characters, http, private hosts, userinfo, non-ASCII netloc). A follow-up can run the `decide` URL check in the import, or lower `MAX_URL_CHARS` to 1024. Risk: an imported procedure that the agent always refuses.

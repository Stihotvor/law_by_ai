# Decision: Ask page with cited answers

## Overview
Add an Ask page for `user` and `admin`. The page sends a question to the bureaucracy assistant, shows a cited checklist or a refusal, saves the result in the answer store and lists the last 20 answers of the user. No migration. Size L (agents, storage, UI). The 4-path divergence is skipped. The brief holds the alternatives.

Owner questions, decided with the issue defaults:
1. The agent runs in the request, not in Celery.
2. Refusals are saved as `no_reliable_answer` rows. A refusal row stores the question text, also for an advice question. The retention window (`ANSWER_RETENTION_DAYS`, default 90 days) and the daily purge cover these rows as any answer row.
3. A near tie with no reachable or no configured model (default `LLM_BASE_URL` is `http://localhost:11434/v1`) shows "The assistant is not available. Try again later."

Delivery: 3 PRs, in this order. Each PR builds and passes its tests alone.
1. PR 1, agent and caps: `Checklist.answer`, the agent maps `LLMConfigError` to `BureaucracyAssistantError` (the existing test `test_config_error_propagates` changes to assert the new error), the import caps `MAX_STEPS`, `MAX_STEP_TEXT_CHARS` and `MAX_STEP_KEY_CHARS` in `import_procedure`, a seed check against the caps and against the URL check of `decide`, and mapping tests for the 3 seeds with one clear question each (no near tie). This code is in the mutation scope.
2. PR 2, store accessor and citation component: `PostgreSQLStore.answer_store()` and a shared citation component (https-only link rule, plain-text rendering, the shared draft notice constant). The Procedures page uses the component.
3. PR 3, Ask page: the page, the history list, the navigation entry, unit tests, one integration test and the e2e case.

## Goals and Non-Goals
Goals:
- A checklist shows its title, one confidence, and per step the text, a source link and "verify with the office". Every result shows the not-legal-advice notice.
- An advice question shows the refusal and saves one `no_reliable_answer` row.
- Fixed messages for every error. No raw exception text.
- History shows the newest 20 answers of the user in the current tenant, on every rerun.
- The import refuses more than 100 steps, a step text over 4000 characters and a step key over 64 characters.

Non-goals: checklist progress, legal-document search, a migration, a Celery task, a full checklist from history, LLM host allowlist, a change of `MAX_URL_CHARS`, a URL check in the import.

## Technical Plan

```mermaid
flowchart LR
    U[Ask page] -->|1 tenant check| U
    U -->|2 answer_store| AS[PostgresAnswerStore]
    U -->|3 non-blank submit only: build agent| A[BureaucracyAssistantAgent]
    A --> R[LexicalRetriever]
    R --> S[ProcedureService]
    S --> P[(procedure tables)]
    A -.near tie only.-> L[LLMClient]
    A -->|Checklist with answer, or NoReliableAnswer| U
    U -->|4 save checklist.answer or refusal| AS
    AS --> D[(answer, citation, RLS)]
    U -->|5 list_for_user 20, every rerun| AS
    U --> C[citation component]
```

Page flow, in the script body after `app.py` signed the user in and set the tenant (`enter_session`):
1. Read the session user. No user: stop.
2. Check the tenant with `get_current_tenant()`. No tenant: show the shared no-access view and stop. Reason: `list_for_user` returns `[]` with no tenant, so the page would show "No answers yet." instead of the no-access view.
3. Show the title "Ask", the draft notice (`PROCEDURE_DRAFT_NOTICE` from the citation component) and the question form.
4. Build the answer store (`_answer_store()`), once on each rerun. It serves the save and the history.
5. On submit: a blank question shows "Enter a question." and skips the agent and the save. It does not stop the page.
6. On a submit with a question that is not blank: build the service, the agent and the LLM client (`_build_agent()`). Only this step builds an `LLMClient`, so a plain rerun and a blank submit open no httpx client. The client opens as a context manager around `agent.answer(question)` and closes at the end of the request. Catch `QuestionTooLongError` before `BureaucracyAssistantError`, because it is a subclass, then any other `Exception`.
7. Show the result. Then call `store.save(str(user["id"]), question, result)`, where `result` is `checklist.answer` or the `NoReliableAnswer`. The page never passes a tenant.
8. Show the history (`list_for_user(str(user["id"]), 20)`) on every rerun: with no submit, after a blank submit and after an answer.

Error map (fixed texts):

| Cause | Where | Text |
|---|---|---|
| no tenant | page check (`get_current_tenant()`), before the agent and the history | shared no-access view |
| blank question | page check | Enter a question. |
| `QuestionTooLongError` | agent | The question is too long. |
| `BureaucracyAssistantError` | agent (store failed, model failed, model not configured) | The assistant is not available. Try again later. |
| any other `Exception` | agent call (retriever, `get_procedure`, `decide`) | The assistant is not available. Try again later. |
| any `Exception` | wiring: `_answer_store()` (every rerun) and `_build_agent()` (submit only: `procedure_repository()`, `min_confidence`, `LLMClient`), same rule as `_service()` of the Procedures page | Procedures cannot be read now. |
| `PrincipalRequiredError` | `save` (no tenant) | shared no-access view |
| `AnswerStoreError` or `ValueError` | `save` | checklist stays, plus: History not saved. |
| `AnswerStoreError` or `ValueError` | `list_for_user` | History cannot be read now. |

Every caught error logs one line with the class name (and the operation for `AnswerStoreError`). No question text and no quote goes to the log. T5 builds the page flow and lets wiring errors propagate (its tests use fakes that raise nothing). T6 adds every handler of this table.

Accepted limits:
- History is lossy: quote, source link and confidence only. The follow-up issue adds `answer.procedure_slug` and `answer.procedure_revision` (nullable, set together, no foreign key).
- `decide` drops a step whose URL fails `_valid_url` in `core/citations.py`: longer than 1024 characters, a scheme other than http or https, a private or internal host, userinfo in the netloc, a non-ASCII netloc, a bad port, whitespace, a control character or a backslash. The import accepts step URLs up to 2048 characters and does not run this check. So such a procedure imports fine, and the agent then always refuses it. The import validation does not change in this slice. A PR 1 test checks that every step URL of the 3 seeds passes `decide`.
- The retriever reads every procedure on each question (one list query plus one read per procedure). This is fine for 3 seeds. A search index replaces it later.
- A double submit saves two rows.
- Refusal rows hold the question text until the retention purge removes them.

## Alternatives Considered
- The page rebuilds the `Answer` from the steps. Rejected: the page would compute a confidence that the agent did not decide.
- Store the full checklist now (migration). Rejected for this slice: it needs a migration and a DBA review. It is the follow-up issue.
- Caps in the model validators. Rejected: `get_procedure` would fail on stored rows over a cap.
- Agent call in a Celery task. Rejected: a lexical answer takes milliseconds. A queue and polling add more delay and code than they save.
- One link helper per page. Rejected: two copies of the https rule drift apart.
- The page catches `LLMConfigError` itself. Rejected: the agent owns the near-tie call, so the agent maps every model failure to its own error.
- One `_build()` for the store, the agent and the LLM client on each rerun. Rejected (design review): it opens an httpx client on every rerun, also when only the history is needed.
- The draft notice copied into the Ask page. Rejected: one shared constant in the citation component, so the owner removes it in one place.

## Detailed Implementation

### PR 1: agent and caps
Source files:
- `src/agents/bureaucracy_assistant/types.py`: add `answer: Answer` (no default) to `Checklist`, before `runner_up`. Reason: the result carries the decided confidence and citations to the page.
- `src/agents/bureaucracy_assistant/agent.py`: `_checklist` passes the `Answer` from `_decide`. Reason: the agent already computes it at line 153 and drops it. The confidence equals the candidate score, because every hit has `retrieval_score=candidate.score` and no rerank score.
- `src/agents/bureaucracy_assistant/agent.py`: `_pick` also catches `LLMConfigError` and raises `BureaucracyAssistantError`. Reason: `LLMConfigError` is not a subclass of `LLMError`, and `LLMClient.chat` raises it when the model, base URL or key is missing or bad. Without the change a near tie shows a raw exception.
- `src/core/procedures/models.py`: add `MAX_STEPS = 100`, `MAX_STEP_TEXT_CHARS = 4000` and `MAX_STEP_KEY_CHARS = 64` next to `MAX_URL_CHARS`. Each has a short comment that names the answer cap it must match (`MAX_CITATIONS`, `MAX_QUOTE_LENGTH`, `MAX_DOCUMENT_ID_LENGTH` in `src/core/answers.py`). Reason: a checklist must always fit the answer store.
- `src/core/procedures/service.py`: `import_procedure` checks the 3 caps after the parse and before the repository call. A break raises `ProcedureValidationError` with the source, the step key (or none for the step count) and a short reason. Reason: the write path refuses bad data. Reads stay tolerant. The parser refuses a file over `MAX_YAML_BYTES` (256 KiB) first, so the cap tests keep each file small.
- No change to `src/core/procedures/parse.py` and the model validators.

Test files:
- `tests/unit/agents/bureaucracy_assistant/test_types.py`: the `Checklist(` call at line 47 gets an `answer`. Reason: the field has no default.
- `tests/unit/agents/bureaucracy_assistant/test_agent.py`: a checklist has `answer.confidence` equal to the candidate score, and the citation `document_id` values equal the step keys in order. Reason: guards that the checklist and the answer stay equal.
- `tests/unit/agents/bureaucracy_assistant/test_agent_llm.py`: `test_config_error_propagates` (line 146) is replaced by `test_config_error_raises_assistant_error`: a near tie with `LLMConfigError` raises `BureaucracyAssistantError`.
- `tests/unit/agents/bureaucracy_assistant/test_seed_procedures.py`: `SEED_QUESTIONS` holds one question per seed: "How do I get a PESEL as a non-EU citizen?", "How do I get a residence card?" and "How do I get a NIP?". A test proves for every question that the top score is at least 0.5 and that there is no near tie. Then the question gives a `Checklist` with no model call, and `validate_answer(question, checklist.answer)` raises no `ValueError`. Reason: the mapping acceptance of the issue. "How do I get a PESEL number?" is not used: it is a near tie (`pesel` 0.674, `tax-id` 0.660) and calls the model.
- `tests/unit/core/procedures/test_procedure_service.py`: boundary tests (100 and 101 steps with short text, 4000 and 4001 characters in one step, 64 and 65 characters in one step). A test imports the longest seed. A test pins each import cap equal to its answer cap. A test checks that every seed step URL passes `decide`. Nothing is stored on a refusal. Reason: the caps and their match are checked by tests, not only by comments.

### PR 2: store accessor and citation component
Source files:
- `src/plugins/relational_db/postgres.py`: add `answer_store()` with the same body shape as `procedure_repository()` (lines 251-260): ensure the engine, fail if it is missing, return a new `PostgresAnswerStore(self._engine)`. The return type is the concrete `PostgresAnswerStore` (`procedure_repository()` annotates the port `ProcedureRepository`, so only the body shape is the same). Not cached. Reason: the engine is private and `close()` resets it. `answers.py` imports `postgres.py` at module level, so the accessor imports `PostgresAnswerStore` inside the method, and the return annotation uses a `TYPE_CHECKING` import. Reason: no import cycle.
- `src/ui/components/citations.py` (new): `PROCEDURE_DRAFT_NOTICE` (the text of `_NOTICE` from `views/procedures.py`, moved). `show_source(url)` links an `https` URL (the quoting rule now at `views/procedures.py:166-171`) and shows any other value as plain text. `show_citation(citation)` shows the quote, law, article and paragraph with `st.text`, then the source. Reason: one link rule, one escaping rule and one draft notice for all answer surfaces. `core/citations.py` requires the renderer to escape `quote` and `law`.
- `src/ui/views/procedures.py`: replace `_show_source` with `show_source` and `_NOTICE` with `PROCEDURE_DRAFT_NOTICE` from the component. Reason: the Procedures page and the Ask page share the rule and the notice.

Test files:
- `tests/unit/ui/test_citation_component.py` (new): https link, http as text, `javascript:` as text, markdown and HTML in the quote shown as text. Reason: the rule moves, so its tests move with it.
- `tests/unit/ui/test_procedures_page.py`: the source-link and notice cases still pass. Reason: no behavior change.
- `tests/integration/test_answer_store.py`: one case saves and lists through `PostgreSQLStore.answer_store()`. Reason: the accessor wires the real engine and the RLS hook.
- `tests/unit/plugins/test_postgres_answer_store_accessor.py` (new): a missing engine raises `RuntimeError`, as `test_postgres_procedure_repository.py` does. Reason: diff-cover counts unit tests only.

### PR 3: Ask page, history, e2e
Source files:
- `src/ui/views/ask.py` (new): the page flow and the error map above. Helpers: `_answer_store()` (every rerun), `_build_agent()` (service, agent, LLM client, only on a submit with a question that is not blank), ask, show the checklist, show the refusal, save, show the history. The checklist shows the title with `st.text`, one confidence, and per step the text, `show_source` and "Verify with the office:" with the office note. A refusal shows "No reliable answer." and up to 3 closest sources with `show_citation`. The notice shows on every result. History entries show the time, the question with `st.text`, the kind, the confidence and the citations. No user text goes into a markdown label (expander, button, header). Reason: the core MVP flow with fixed messages and safe rendering.
- `src/ui/app.py`: add `_gated("views/ask.py", "Ask", "ask", allowed=anonymous or reader)` after Procedures in `_page_list`. Reason: `user` and `admin` see the page. Others get the no-access view.

Test files:
- `tests/unit/ui/test_ask_page.py` (new): AppTest with a fake agent and a fake store (patch `_answer_store`, `_build_agent`, `get_current_tenant` and `ui.components.auth._store`, as `test_procedures_page.py` does). Cases: answer, refusal (row saved), blank (history still shows, no agent built), plain rerun (no agent built), too long, LLM error, unexpected agent error, wiring error (on submit and on a plain rerun), save error (checklist stays, "History not saved."), history list (limit 20), history error, no tenant (no-access view, no history). Reason: the 6 acceptance cases plus the error map.
- `tests/unit/ui/test_navigation.py`: `test_user_menu`, `test_admin_menu` and `test_unknown_or_missing_role` compare exact page lists. Add Ask after Procedures in each. Reason: navigation by role, and the tests break without the update.
- `tests/integration/test_ask_flow.py` (new): real `PostgreSQLStore`, seeds imported with `ProcedureService`, the real agent with `LexicalRetriever` and `LLMClient(settings, transport=httpx.MockTransport(...))`, a tenant in the context. The PESEL seed question saves an `answer` row with one citation per step and 0 model calls. An advice question saves a `no_reliable_answer` row. `list_for_user` returns both, newest first. Reason: production collaborators, network edge mocked only.
- `tests/e2e/test_ask.py` (new, run by `scripts/e2e.sh`): a `user` signs in, opens Ask, asks "How do I get a PESEL as a non-EU citizen?", sees a source link, the confidence and the notice. The e2e stack already seeds the procedures: the `init` service runs the bootstrap step `procedures`, and the runtime image holds `data/procedures`. Reason: the change touches `src/ui/`.

Not changed: migrations, `src/config/settings.py`, `docker/.env.example`, `src/core/llm/`, `scripts/e2e.sh`, `docker/docker-compose.e2e.yml`.

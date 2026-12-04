# T4b: Near-tie LLM call

## Context
When two procedures score almost the same, the agent asks the model once to pick one. This serves the "question names two procedures" edge case, the budget "at most 1 LLM call" and the LLM failure modes.

## Technical Approach
Edit `src/agents/bureaucracy_assistant/agent.py` (from T4a) and add `tests/unit/agents/bureaucracy_assistant/test_agent_llm.py`.

- After retrieval in `answer`, eligible candidates are those with `score >= min_confidence`. No eligible candidate gives `NoReliableAnswer` with no LLM call. One eligible candidate, or a second eligible candidate not within `NEAR_TIE_MARGIN` (module constant) of the top, picks the top with no LLM call (T4a flow). The single LLM call happens only when two eligible candidates are within the margin. It picks between the top two eligible candidates.
- In that case call `self._chat.chat("bureaucracy_assistant", messages)` exactly once. The agent name is in `LLM_AGENTS` (`core/llm/config.py`). `messages` is a list of `dict[str, str]` (the `ChatModel` port in `core/llm/ports.py`): a system message that asks for one slug from the two, and a user message with the question and both slugs and titles.
- The reply is stripped and compared to the two candidate slugs. A slug outside the two gives `NoReliableAnswer(closest_sources=(), notice=NOT_LEGAL_ADVICE_NOTICE)`. The reply is never passed to `get_procedure`.
- A valid pick continues with T4a steps 5-8 for that candidate. The `Checklist.runner_up` is the slug of the other candidate. The score used for `decide()` is the picked candidate's retriever score.
- Map `LLMError` and `LLMTimeoutError` (`core.llm.errors`) to `BureaucracyAssistantError` with `raise ... from exc`. Let `LLMConfigError` propagate. Error messages hold no question text and no model reply.
- Steps of the two procedures are never merged.
- Tests use a counting fake `ChatModel`. The package needs 100% line coverage (CONTRIBUTING): run `--cov=src/agents/bureaucracy_assistant --cov-fail-under=100`.

Tuning values: `NEAR_TIE_MARGIN` and the prompt text. Coder proposes, tuned on the T5 eval set.

## Acceptance Criteria
```gherkin
Scenario: Near tie makes one call
  Given the top two candidates score 0.62 and 0.60
  When answer is called
  Then the chat fake is called exactly once with agent name "bureaucracy_assistant"

Scenario: No near tie makes no call
  Given the top two candidates score 0.9 and 0.2
  When answer is called
  Then the chat fake is called zero times

Scenario: Valid pick sets runner_up
  Given a near tie between pesel and residence-card and the model replies "residence-card"
  When answer is called
  Then the result is a Checklist with slug "residence-card" and runner_up "pesel"
  And the steps are the steps of residence-card only

Scenario: Slug outside the candidates
  Given a near tie and the model replies "tax-id-other"
  When answer is called
  Then the result is a NoReliableAnswer and get_procedure is not called with that slug

Scenario: LLM failure
  Given the chat fake raises LLMError or LLMTimeoutError
  When answer is called
  Then BureaucracyAssistantError is raised and no steps are returned

Scenario: Config error propagates
  Given the chat fake raises LLMConfigError
  When answer is called
  Then LLMConfigError is raised unchanged

Scenario: At most one call per question
  Given any question in the tests of this file
  When answer is called
  Then the chat fake call count is 0 or 1

Scenario: Notice on the LLM branches
  Given the valid pick and the slug-outside-candidates branches
  When answer is called
  Then every result has notice equal to NOT_LEGAL_ADVICE_NOTICE

Scenario: Coverage gate
  Given the tests of T4a and T4b
  When pytest runs with --cov=src/agents/bureaucracy_assistant --cov-fail-under=100
  Then it passes
```

## Definition of Done
- The task's `done_when` check passes.
- Tests exist for every scenario and pass.
- The quality gate reports pass or skipped (never fail).
- No `OPEN:` item remains.

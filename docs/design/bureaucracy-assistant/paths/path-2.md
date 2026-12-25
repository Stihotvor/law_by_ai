# Path 2: LLM router

Lens: one structured LLM call picks the procedure.

## Idea
One `ChatModel.chat("bureaucracy_assistant", ...)` call gets the question and the `(slug, title)` list. It returns JSON `{"slug": str|null, "score": 0..1, "lang": "en"|"pl"}`. Code validates it, loads the reviewed procedure and feeds the score to `core.citations.decide`.

## Layout (`src/agents/bureaucracy_assistant/`, all new)
- `errors.py`: `AssistantError` (wraps `LLMError`, `LLMTimeoutError`, `ProcedureStoreError`), `QuestionTooLongError`.
- `guard.py`: `is_advice_request(q) -> bool`, deterministic, runs before the LLM.
- `router.py`: `build_messages`, `parse_route(raw, valid_slugs) -> Route | None` (strict JSON, slug whitelist, score in [0,1]).
- `models.py`: `ChecklistStep`, `Checklist`, `NoAnswer`, `Refusal`.
- `agent.py`: `BureaucracyAssistant(chat, procedures, min_confidence)`, `answer(question)`.

## Flow
1. Blank gives `Refusal`. Over 4000 characters raises `QuestionTooLongError`. The advice guard gives `Refusal`. None of these call the LLM.
2. `list_procedures()`, then one `chat` call. The question is sent as quoted data.
3. `parse_route` rejects bad JSON, an unknown slug, a null slug and a bad score. Each gives `NoAnswer`.
4. `get_procedure(slug)`. `None` gives `NoAnswer`. One `ScoredHit` per step with `retrieval_score = score`, then `decide()`.
5. The notice is added by code on every branch.

## Polish and confidence
- Polish: the same call also returns `steps_pl`. Code keeps only existing step keys and falls back to English. The reviewed English text is kept next to the translation.
- Confidence: the model's self-reported score. Small models are poorly calibrated. It is weak evidence until calibrated on the eval set.

## Fit, effort, risk
- Exactly 1 call. Short prompt, so a small model is enough.
- Effort: S.
- Risk: the uncalibrated score may let off-topic questions pass, so 20 of 20 is unproven. Polish in the same call makes output longer and slower, and replaces reviewed text. Valid JSON from a small model is not certain.
- Gives up: a real retrieval score, an independent check on the model's pick, reviewed Polish text. A confident wrong slug is not caught.

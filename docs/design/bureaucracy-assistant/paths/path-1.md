# Path 1: rules pipeline

Lens: code decides the match. No LLM in matching.

## Idea
Code normalises the question and scores each procedure from `list_procedures()` against a keyword table held in code (English and Polish terms). The best score is the `retrieval_score` for `core.citations.decide`. Base path makes 0 LLM calls.

## Layout (`src/agents/bureaucracy_assistant/`, all new)
- `errors.py`: `BureaucracyAssistantError`, `QuestionTooLongError`.
- `guard.py`: `is_advice_request(text) -> bool` (EN and PL patterns).
- `lexicon.py`: `LEXICON: Mapping[slug, Rule]`, with `strong` and `weak` term sets.
- `matcher.py`: `normalize`, `score(question, rule) -> float`, `match(question, summaries) -> Match`.
- `models.py`: `ChecklistStep`, `Checklist`, `NoAnswer`, `AssistantResult`.
- `agent.py`: `BureaucracyAssistant(procedures, min_confidence, chat=None)`, `ask(question, lang="en")`.

## Flow
1. Blank gives `NoAnswer`. Over 4000 characters raises `QuestionTooLongError`. The advice guard runs next and a hit gives `NoAnswer`.
2. `list_procedures()`, then score each slug. Score is 0.0 with no term hit. Otherwise 0.5 plus 0.3 for a strong term plus 0.1 for each extra term, capped at 1.0. Weights are tunable.
3. Two slugs at or above `min_confidence` give `NoAnswer` (never merge).
4. `get_procedure(slug)`. `None` gives `NoAnswer`. One `ScoredHit` per step, then `decide()`.
5. `Answer` gives a `Checklist` with the notice added by code. `NoReliableAnswer` gives `NoAnswer` with at most 3 sources.

## Polish and confidence
- Polish: the matcher accepts Polish terms. Step text stays reviewed English. The result sets `language="pl"` and uses static Polish labels from code.
- Confidence: the deterministic match score, the same for all steps of a procedure.

## Fit, effort, risk
- 0 LLM calls. Latency in milliseconds. 100% coverage is easy.
- Effort: S.
- Risk: recall on unseen wording, a hand-kept lexicon that goes stale, and a score that is not a calibrated probability. A new procedure needs a lexicon entry.
- Gives up: semantic matching, Polish step text, automatic coverage of new procedures.

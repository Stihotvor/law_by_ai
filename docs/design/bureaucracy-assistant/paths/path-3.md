# Path 3: hexagonal cascade

Lens: retrieval sits behind a port. The LLM is only a tie-break and a translator.

## Idea
`BureaucracyAssistant` depends on a `ProcedureRetriever` port that returns scored candidates. The default adapter is a lexical scorer. The single LLM call happens only when the top two scores are within a margin, or when the question is Polish. A later hybrid search replaces the adapter and the agent does not change.

## Layout (`src/agents/bureaucracy_assistant/`, all new)
- `ports.py`: `ProcedureRetriever.search(question, limit) -> list[Candidate]`. `Candidate(slug, title, score, evidence_url, quote)`.
- `lexical.py`: `LexicalRetriever(service)`, scores title and step text with Polish diacritic folding. It reads each procedure through `get_procedure`.
- `guard.py`: `is_advice(question)`, `detect_language(question)`.
- `prompts.py`: one prompt for tie-break and translation.
- `models.py`: `ChecklistStep(text_en, text_shown, translated, ...)`, `Checklist`, `NoReliableAnswer`, `Refusal`.
- `errors.py`, `agent.py`: `BureaucracyAssistant(retriever, procedures, chat, min_confidence, margin)`.

## Flow
1. Length check, blank check, advice guard. No LLM and no retrieval on these.
2. `retriever.search(question, limit=3)`.
3. `ScoredHit` per candidate, then `decide()`. A `NoReliableAnswer` returns here, so off-topic questions never reach the LLM.
4. If `top1 - top2 < margin`, the single LLM call picks between the two slugs. A slug outside the candidates gives no answer.
5. `get_procedure(slug)`, `decide()` over the step URLs, then the notice is added by code.

## Polish and confidence
- Polish: the LLM translates step text at answer time, only for Polish questions. Each step keeps `text_en` and sets `translated=True`. Tie-break and translation share one prompt, so the cap of 1 call holds. A malformed reply keeps English.
- Confidence: the retriever score, normalised to [0,1]. A hybrid adapter returns the same shape later.

## Fit, effort, risk
- At most 1 call. None on guard, blank, no-match or clear-winner English paths.
- Effort: M (six small modules plus margin tuning).
- Risk: lexical recall and Polish inflection, advice guard misses, a combined prompt that a small model may not handle. A lexical false positive on an off-topic question.
- Gives up: semantic matching until the hybrid adapter lands. Translated text is marked but is not reviewed text.

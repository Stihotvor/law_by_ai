# Path 4: data-first

Lens: the knowledge lives in the procedure data, not in agent code. This path grows scope into the merged knowledge base.

## Idea
Procedure schema version 2 adds `aliases` (English and Polish phrases) to each procedure and `text_pl` to each step, reviewed with the English text. The agent is a deterministic alias scorer plus `decide()` and the notice. Polish comes from reviewed data, so it needs no LLM.

## Scope growth (stated)
Changes `src/data/models.py` (`Procedure.aliases`, `ProcedureStep.text_pl`), the `core/procedures` YAML import and validation (v2 required, v1 rejected after the seed bump), the 3 seed files in `data/procedures/`, and adds one Alembic migration. File names other than the repository adapter are assumptions.

## Layout (`src/agents/bureaucracy_assistant/`)
`guard.py`, `matcher.py` (`score(question, procedure)`, diacritic folding), `agent.py`, `types.py`, `errors.py`. Agent: `BureaucracyAssistant(procedures, min_confidence, chat=None)`.

## Flow
1. Length, blank and advice guard first.
2. `list_procedures()`, score each procedure by its aliases, take the top two. Two above threshold within a margin give no answer (never merge).
3. `get_procedure(slug)`, one `ScoredHit` per step with the match score, then `decide()`.
4. `detect_lang` picks `text_pl` or English text. Code adds the notice and the state `needs_confirmation`.
5. Optional single LLM call, off by default, only to rephrase the intro line. The LLM never picks a slug or edits step text.

## Polish and confidence
- Polish: reviewed `text_pl` from data. Falls back to English when null.
- Confidence: alias overlap fraction in [0,1], the same for all steps of a procedure.

## Fit, effort, risk
- The 27 of 30 gate is measured on the deterministic scorer, so it is repeatable without a model. Latency is milliseconds.
- Effort: M (schema, migration, importer, 3 seeds, Polish review, tests).
- Risk: alias recall and eval overfit. Unreviewed `text_pl` breaks the "reviewed text" claim. Migration and importer changes touch other consumers of `Procedure`.
- Gives up: paraphrase understanding, LLM Polish for new procedures (each needs reviewed aliases and Polish), and the issue's narrow scope.

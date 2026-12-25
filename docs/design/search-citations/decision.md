# Decision: search-citations

## Overview

The Search page shows an answer with citations instead of a plain list. It calls
`CitedAnswerService` and the shared component `show_citation(citation, score=True)`.

## Contract

| Call | Output or failure | What the user sees |
|---|---|---|
| `evaluate(query, filters, limit=10)` | `Answer` | per citation: confidence, quote, title, link, details |
| | `NoReliableAnswer` with hits | "No reliable answer." and no sources |
| | `NoReliableAnswer` without hits | "No results." |
| `save(user_id, query, answer)` | any error | "History not saved." The answer stays on the page. |

`show_citation` links an `https` address only. Another address shows as text.

## Rules

- The notice `NOT_LEGAL_ADVICE_NOTICE` shows on every answer and every refusal. Tests check it
  for an answer, for a refusal and for zero hits.
- Hits below `MIN_CONFIDENCE` are not shown. A refusal hides its sources, as on the Ask page.
- A submit saves the answer or the refusal, once. A facet choice searches again and saves
  nothing, so one question gives one history entry. The Ask page shows the history.

## Open

The confidence is the provisional search score. An evaluation must check the score and
`MIN_CONFIDENCE` before users can rely on the number.

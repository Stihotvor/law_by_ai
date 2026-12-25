# Decision: cited-search-answers

## Overview

`CitedAnswerService` in `src/core/search/cited_answers.py` turns a question into an `Answer`
with quotes, or into a `NoReliableAnswer`, and saves it. It joins three parts that exist: the
hybrid search, `core.citations.decide` and the answer store. The MVP answer has no text from
a language model (owner decision).

## Contract

| Call | Inputs | Output | Errors |
|---|---|---|---|
| `evaluate(question, filters=None, limit=10)` | the rules of `HybridSearch.search` | `CitedAnswer(result, found)`; saves nothing | `ValueError`, `SearchUnavailableError` |
| `save(user_id, question, answer)` | id of a user of the current tenant | `StoredAnswer` | `AnswerStoreError`, `PrincipalRequiredError`, `ValueError` |
| `answer(user_id, question, filters=None)` | as above | `StoredAnswer` | all of the above |

Checked against `validate_answer`:

| Rule of the store | Why it holds |
|---|---|
| question at most 4000 characters, not blank | the search has the same limit |
| at most 100 citations | the search returns at most 50 hits, one citation each |
| an `Answer` has at least one citation | `decide` makes an `Answer` only with one |
| quote at most 4000 characters | a chunk has at most 1200 |
| label at most 200 characters | a longer title is cut, with "…" at the end |
| document id at most 64 characters | the same width as `legal_document.id` |

## Rules

- `evaluate` and `save` are separate, so a page can show an answer when saving fails, and can
  search again after a filter change without a new history entry.
- One source down: the other one answers, and `found.unavailable` names the missing one.
  All sources down: `SearchUnavailableError`, and nothing is saved.
- The confidence is the search score. It is provisional and has not been evaluated.
- The title of the document goes into the `law` label of the citation.

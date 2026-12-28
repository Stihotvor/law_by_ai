# Dated answers: the page "Law on a date"

## Requirements
- A reader enters a question and the date of the case, and reads the articles as they read on
  that date (ADR-0020).
- A wait shows its steps.
- A written text is optional, off by default, and never replaces the articles.
- A wording that needs review is never presented as certain.

## Decision
- A new page, not a part of Ask: Ask answers from approved procedures, this page from article
  versions. Signed-in users only.
- The date has no default. The latest date allowed is the last day that any stored build covers.
- Six articles at most are shown, each with its interval and a warning unless it is verified.
- `LAW_ANSWERS_WRITTEN=true` lets the `legal_research` model write at most three sentences from
  four certain wordings of 3,000 characters, the sizes of `evals/hosted-llm.md`. The reader
  picks the language. The prompt also asks for `[n]` citations, which the measurement did not.
  A text with no citation or a wrong one is dropped. A request for advice gets no text.
- Nothing is stored. The quota per user is the one of Ask, counted separately.

## Not in this step
- Following references between articles, so an answer reads only what the search finds.
- A store of past questions, and one for shown transitional provisions.

## Test cases
| Case | Expected |
| --- | --- |
| No builds stored | A fixed text, no form |
| Blank question or no date | An error, no search |
| Writing off | Articles only, no model call |
| Wording in review | Shown with a warning, not sent to the model |
| Model fails, or cites nothing or a missing source | Articles only, with the reason |
| Quota spent or limiter down | No search |

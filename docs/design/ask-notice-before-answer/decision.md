# Decision: Ask page shows the legal notice before the first answer

## Problem
`/ask` showed "not legal advice" only under an answer. A user must see it before the first
question, because the product gives information, not advice (`docs/intention.md`, ADR-0015).

## Decision
`_page()` in `src/ui/views/ask.py` shows `st.info(NOT_LEGAL_ADVICE_NOTICE)` between the draft
notice and the question form, on every run. The notice under each live result and the stored
notice of each history entry do not change.

The text is the existing constant in `src/core/notices.py`. Its wording does not change: it is
stored with each answer, and one constant is an acceptance criterion.

## Alternatives
- Show it only while the history is empty. Rejected: a user with old answers also asks new
  questions, and the page would jump after the first answer.
- A second, shorter text for the empty page. Rejected: two texts can drift apart.

## Contract (checked against the code)
| Call | Input | Output | Errors |
| --- | --- | --- | --- |
| `st.info(NOT_LEGAL_ADVICE_NOTICE)` | fixed text, no user data | a banner | none |

The banner comes after the sign-in and tenant checks, so the no-access view does not change.

## QA cases
| Case | Test |
| --- | --- |
| Empty page: one notice, above the question box | `test_legal_notice_shows_before_the_first_answer`, `test_legal_notice_shows_above_the_question_box` |
| After an answer or a refusal: two notices | `test_answer_shows_checklist_confidence_source_and_notice`, `test_refusal_shows_message_hint_and_no_sources_and_saves_one_row` |
| Plain rerun after an answer: one notice | `test_legal_notice_stays_above_the_form_after_an_answer` |
| Blank question: one notice | `test_legal_notice_stays_after_a_blank_question` |
| Real browser, before and after an answer | `tests/e2e/test_ask.py` |

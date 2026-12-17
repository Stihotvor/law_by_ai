# Requirements: Ask page refusal shows no sources

## Business Goals
- A refusal on `/ask` must not look like an answer. The charter says the product must not mislead.
- Now, because a live test with an off-topic question showed three unrelated PESEL steps with source links under "No reliable answer".
- Decided (architect, unattended run): hide the closest sources on a refusal, live and in history.

## Technical Constraints
- Change only `src/ui/views/ask.py` and `tests/unit/ui/test_ask_page.py`.
- Keep `_REFUSAL = "No reliable answer."` and the history label "No reliable answer".
- Add one line under the refusal text: `No source matches this question. Try other words, or ask the office.`
- Keep the not-legal-advice notice on a refusal: `st.info` live, `st.text` in history.
- No change to `decide()`, `NoReliableAnswer`, the stored data or the schema. `closest_sources` is still stored for audit and evals.
- Quality gate: ruff check, ruff format --check, pyright, pytest.

## Edge Cases
- Off-topic question: refusal text, the new line and the notice show. No quote and no source link show.
- Refusal with zero closest sources: same screen.
- Answer (checklist) screen and answer history entries do not change.
- Markup in the question still shows as plain text.

## Failure Modes
- A stored refusal that holds citations never renders them. A stored refusal with a notice shows its stored notice.
- No new error path. No new log line.

## Success Metrics
- Unit tests (AppTest) pass: a live refusal and a history refusal show no quote and no source link, and show the refusal text, the new line and the notice.
- Existing answer tests pass unchanged.

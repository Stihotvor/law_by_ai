# Hosted answer models, first run

Run on 28 December 2026 with the Gemini API free tier, on public law text and test questions.
Same 30 questions, two sources and prompt as `lite-llm.md`. Claude marked the answers with one
strict pass. Nobody checked the marks.

| Model | pl | en | uk | Total |
| --- | --- | --- | --- | --- |
| gemini-3.5-flash-lite | 0.70 | 0.40 | 0.90 | 20 of 30 |
| gemini-2.5-flash | 0.80 | 0.20 | 0.80 | 18 of 30 |
| gemini-3.5-flash-lite, answer language named | 0.90 | 0.90 | 0.80 | 26 of 30 |
| Best local model (LFM3 1.7B, `lite-llm.md`) | 0.40 | 0.30 | 0.10 | 8 of 30 |

- Without the language named, English questions were often answered in Polish, the language of the
  sources. The third row adds `Write the answer in <language>.` after the question. That change
  was made after seeing the first two rows.
- About 9 of the 30 questions have sources that do not answer them fully. Saying so counts as
  correct, so the totals overstate how often a user gets an answer.
- Gemini 3.8 and 3.6 Flash timed out or were overloaded, so they are not measured.
- Not measured yet: questions about a date, and local models of about 4 billion parameters.
- The free tier may use what is sent to improve Google's products, and Google's terms require the
  paid tier for an app offered to users in the EU. This run is not a basis for serving users.

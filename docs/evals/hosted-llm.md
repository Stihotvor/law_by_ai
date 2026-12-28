# Hosted and 4B answer models

Run on 28 December 2026 on public law text and test questions. The hosted models ran on the Gemini
API free tier. The local models ran on llama.cpp `llama-server`, 4 threads, CPU only, without
thinking, at most 200 written tokens (`lite-llm.md`). Claude marked every answer with one strict
pass. Nobody checked the marks.

## Result

The measure is 27 questions per language: the 7 benchmark questions that their two sources answer,
and 20 dated questions. The bar to show a written answer is 0.80 in each language. The runs of the
three models in the first table name the answer language after the question.

| Model | pl | en | uk | Total of 81 | Passes |
| --- | --- | --- | --- | --- | --- |
| gemini-3.5-flash-lite (hosted) | 0.89 | 0.81 | 0.81 | 68 | all three, en and uk with none to spare |
| Qwen 3.5 4B, Q4_K_M | 0.89 | 0.81 | 0.70 | 65 | pl and en, en with none to spare |
| Bielik 4.5B v3.0, Q4_K_M | 0.70 | 0.63 | 0.00 | 36 | none |

| Model | 7 answerable questions × 3 | 20 dated questions × 3 | Both dates right, of 30 pairs |
| --- | --- | --- | --- |
| gemini-3.5-flash-lite | 17 of 21 | 51 of 60 | 22 |
| Qwen 3.5 4B | 13 of 21 | 52 of 60 | 22 |
| Bielik 4.5B | 10 of 21 | 26 of 60 | 8 |
| LFM3 1.7B (`lite-llm.md`, language not named) | 6 of 21 | not run | not run |

- The dated questions are 10 changed Civil Code articles, each asked for a date before and after the
  change. The model got the right article in the wording in force on that date. This does not test
  whether search finds it.
- Most dated questions are yes or no, so guessing scores well. The last column counts a pair only
  when both dates are right.
- Qwen often cites wrong provisions, once the Criminal Code for a family question, even where the
  yes or no is right. The marks do not fully punish this.
- Bielik's Ukrainian answers are unreadable.
- Peak memory was 3.2 GB for each 4B model. This is not checked against the 6 GB budget with the
  rest of the stack. A local answer took about 30 seconds on 4 CPU cores.
- Gemini 3.8 and 3.6 Flash timed out or were overloaded, so they are not measured.
- The free tier may use what is sent to improve Google's products, and Google's terms require the
  paid tier for an app offered to users in the EU. This run is not a basis for serving users.

## First run, 30 questions

Same questions, sources and prompt as `lite-llm.md`. About 9 of the 30 have sources that do not
answer them fully, and saying so counted as correct.

| Model | pl | en | uk | Total |
| --- | --- | --- | --- | --- |
| gemini-3.5-flash-lite | 0.70 | 0.40 | 0.90 | 20 of 30 |
| gemini-2.5-flash | 0.80 | 0.20 | 0.80 | 18 of 30 |
| gemini-3.5-flash-lite, answer language named | 0.90 | 0.90 | 0.80 | 26 of 30 |
| Best local model (LFM3 1.7B, `lite-llm.md`) | 0.40 | 0.30 | 0.10 | 8 of 30 |

Without the language named, English questions were often answered in Polish, the language of the
sources. Naming it was added after seeing the first two rows.

# English and Ukrainian questions in Search

## Problem
The texts are Polish. The score of a hit is the mean of the word share and the cosine
similarity. For an English or Ukrainian question the word share is about 0, so the score stays
under the 0.5 minimum and Search refuses.

## Measured before the change
53 acts, EmbeddingGemma 2 (8-bit), 20 questions with a known act and 12 that the corpus does
not answer (7 off topic, 5 legal), in each language.

| Question | pl | en | uk |
|---|---|---|---|
| expected act cited (of 20) | 15 | 0 | 0 |
| unanswerable question answered (of 12) | 6 | 1 | 0 |

Best cosine of a question: answerable 0.65 to 0.84, off topic up to 0.63, legal but not
covered 0.66 to 0.74. No limit separates the last two groups.

Vector score alone, by its limit (expected act reached in en, uk / unanswerable in en, uk):
0.66: 20, 18 / 5, 5. 0.68: 18, 16 / 4, 4. **0.70: 16, 16 / 1, 2.** 0.72: 12, 12 / 0, 0.

## Decision
1. A question is judged by a pure function in `core/search`:
   - *surely foreign*: at least half of the words are Cyrillic, or it holds, outside quotation
     marks, an English function word that Morfeusz does not know ("how", "the", "what" ...);
   - *probably foreign*: Morfeusz knows fewer than half of its words;
   - otherwise *Polish*.
2. Polish: the score is unchanged.
3. Surely foreign, with a vector similarity `s`: the score is `clamp(s - T + 0.5)`. The word share
   is not used, because "do", "a" or "I" are also Polish words and match by accident.
4. Probably foreign: `max(old score, clamp(s - T + 0.5))`, so a misjudged Polish question
   loses nothing.
5. `T = 0.72`, setting `SEARCH_FOREIGN_MIN_SIMILARITY` (0.5 to 1.0), passed into `HybridSearch`
   as an argument. The cut is `T` only when `MIN_CONFIDENCE` is 0.5; a lower minimum lowers it.
   `T` belongs to the embedding model.

0.72 and not 0.70: at 0.70 three uncovered legal questions pass in EN and UK. A refusal is
better than a wrong quote.

## Result
Before and after tables: `docs/evals/search.md`. Expected act cited in EN and UK: 0 and 0 of 20
before, 11 and 12 after (held out, of 10: 2 and 0 before, 8 and 9 after). Uncovered legal
questions answered after: none of 5 in EN and UK, and 1 and 2 of 10 held out. Polish numbers are
identical.

## Not chosen
- The vector rule for Polish too: more Polish questions that the corpus does not answer would pass.
- Polish glossary words for the word share: it covers only the listed phrases.
- Translating the question with a language model: needs a model call and more memory.

## Limits
- `T` was chosen on the 96 questions of the first measurement. A held-out set
  (`data/eval/search_heldout.jsonl`, per language 10 answerable and 10 uncovered legal
  questions, written before its first run) checks it. `T` is not tuned on that set.
- Another foreign language with Latin letters is only "probably foreign".
- Polish questions are not changed, and many uncovered legal questions pass in Polish today.
  That needs its own ticket.

## Tests and eval
- Unit tests first: the language rule (Polish without diacritics, ZUS PUE, PIT-37, Polish with a
  foreign name, English with a Polish word) and the score.
- `scripts/eval_search.py run` decides through `CitedAnswerService.evaluate` with the limit of
  the page and `MIN_CONFIDENCE`. Per language it reports: expected act cited and cited first,
  answerable questions answered without the expected act, unanswerable questions answered
  (legal and off topic apart) and citations outside the expected acts.
- The run fails when EN or UK answers more unanswerable questions than the recorded number.
- Polish numbers must be the same before and after.

## Approval
Opus architect review, in place of the owner: approved with eight changes, all above.

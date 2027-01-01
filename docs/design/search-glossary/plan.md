# Legal terms for English and Ukrainian questions

## The problem
"Law on a date" joins two rankings: vectors and Polish words. An English or Ukrainian
question gets nothing from the word ranking, because its words are not Polish. Some articles
are then missed. Art. 118 of the Civil Code (limitation) is the known one.

## The change
A small fixed glossary maps English and Ukrainian legal phrases to Polish words. The Polish
words are added to the word ranking of the question. Nothing else changes.

```mermaid
flowchart LR
    question[Question] --> vectors[Vector ranking]
    question --> glossary[Glossary: phrase to Polish words]
    glossary --> words[Word ranking]
    question --> words
    vectors --> join[Join by rank]
    words --> join
```

- **Module.** `core/law_versions/glossary.py`: a tuple of `(patterns, Polish words)` and
  `polish_terms(question) -> str`. Patterns are whole words, case blind. Ukrainian patterns
  allow case endings. Pure code, no model, no storage.
- **Search.** `LawWordingSearch._join` makes one call,
  `question_words(f"{polish_terms(query)} {query}")`. One call keeps the cap of 32 words.
  Polish words go first because the analyser reads only the first 1,000 characters. No match
  gives `""`; the words come out in a fixed order without repeats.
- **Matching.** The question is normalised (NFC), soft hyphens are dropped and the
  apostrophes `'`, `’` and `ʼ` are one. No English pattern is also a Polish word.
- **Two words each.** Every entry gives at least 2 different concepts, not two forms of one
  word, so that an entry can find an article alone.
- **Same rules as today.** An article still needs 2 of the words. The first 3 certain vector
  hits keep their places. A word hit is still only a wording in force on the day.
- **Vectors down.** An English or Ukrainian question with a glossary phrase now gets word
  results where it got an error.
- **Terms.** Legal concepts of the civil, family, labour and tax law that is loaded, and
  family reunification. No article numbers. No phrase whose words are the subject of a whole
  act (residence and work permits, visas, return decisions, equal treatment): the first
  measurement showed that such words fill the ranking with other articles of that act and
  push the right one out of the first 15.

## Limits
A phrase that is not in the glossary gets no help. A wrong or too common phrase can push a
weak article into places 4 to 6, and into places 1 to 3 when the vectors give fewer than 3
certain hits. The fourth source of a written answer can change.

## Tests first
Unit: phrases in both languages, case endings, apostrophes, composed and decomposed letters,
no match inside other words, a Polish question gives no terms, every entry gives 2 or more
words. Search: an article found only through the glossary is ranked; with the vectors down an
English phrase returns hits; without a phrase or word hit the error still passes on.

## Gate before merge
Six laws, 8-bit EmbeddingGemma 2, before and after.

1. `scripts/eval_law_search.py` on the 42 articles. English and Ukrainian gain, no column of
   the language table falls, Polish is unchanged.
2. A second set of 16 articles (en, uk), frozen before the glossary was written. It is run by
   calling `evals.law_search.measure` from a throwaway script, and its numbers go in the
   pull request. It must gain in the first 6 and fall in no column, the written answer too.
3. Four off-topic questions (en, uk), before and after.

The glossary is written by someone who has seen the questions of set 1, so set 1 is not a
clean test. If set 2 does not pass, the change is dropped.

## Result
Six laws, 8-bit EmbeddingGemma 2, questions asked for 2024-04-01, before and after run on the same machine. Full ranks are in
`docs/evals/law-search.md`. Counts are first 4 / first 6 / first 15 / read by a written answer.

| Set | Language | Before | After |
| --- | --- | --- | --- |
| 1 (42 articles) | pl | 33 / 34 / 38 / 28 | 33 / 34 / 38 / 28 |
| 1 | en | 27 / 30 / 36 / 22 | 29 / 33 / 36 / 25 |
| 1 | uk | 29 / 34 / 36 / 25 | 32 / 37 / 37 / 28 |
| 2 (16 articles) | en | 7 / 9 / 11 / 7 | 10 / 11 / 13 / 10 |
| 2 | uk | 11 / 12 / 12 / 11 | 11 / 13 / 14 / 11 |

The four off-topic questions give the same articles before and after.

Art. 118 (limitation) moves from 6 to 4 in Ukrainian. In English it is still not in the
first 15: many articles of the Civil Code speak of limitation.

The first measurement failed the gate (en, first 15: 36 to 34). The phrases for the subject
of a whole act were removed after it, so set 1 was used to choose the terms.

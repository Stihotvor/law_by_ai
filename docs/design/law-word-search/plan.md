# Word search for law articles

## The problem
"Law on a date" finds articles by vectors only. Art. 118 of the Civil Code (limitation
period) does not reach the first 6 for some Polish and English questions.

## The change
A second ranking by Polish words, joined with the vector ranking by rank.

```mermaid
flowchart TB
    question[Question and day]
    vectors[Vector ranking of articles in force]
    words[Word ranking of articles in force]
    join[Join by rank]
    result[Named articles first, then the joined list]

    question --> vectors --> join
    question --> words --> join
    join --> result
```

- **Storage.** `law_version.search_vector tsvector NULL`: lemmas (Morfeusz, `core.polish_text`)
  of the headings above the article (weight A) and of its text (weight D). NULL when the
  article has no text. The store sets it on insert. The migration adds the column and fills
  every stored row (run by the owner; the app role still only reads and adds). No index:
  the ranking reads the articles in force on the day, a few thousand rows.
- **Upgrade.** The worker is stopped for the migration and starts on the new code, or new rows
  get no word vector. A change of the lemma rules needs a new fill migration.
- **Ranking.** Question words become lemmas; a short Polish stop list (`po`, `się`, `czy`,
  `jaki`, ...) is dropped: a word goes if any of its lemmas is in the list. The list also
  holds the short words that English shares with Polish (`a`, `i`, `do`, `to`, `on`, `my`).
  An article needs 2 different words of the question (1 if the
  question has only one), so one common word gives no result. Each word counts
  `ln(1 + articles / articles with the word)`, so rare words count more. Ties: `ts_rank`
  divided by length, then law and article.
- **Join.** Reciprocal rank fusion (`core.search.ranking.fuse`) of the two article lists.
  The first 3 vector hits that need no check keep their places, so words only add to what
  the vectors found. A written answer reads 4 articles: these 3 and one from the joined list.
  A hit found by words only has no similarity (`LawHit.similarity` becomes optional; no
  page reads it). The 0.x similarity cut stays for vectors only.
- **Vectors down.** A `SearchSourceError` of the embedder or vector store is logged and the
  word ranking answers. If it finds nothing, the error passes on, so the page says
  "cannot be searched" and not "nothing found". Named articles still come first.

## Limits
A hit found by words passes no similarity cut, so two common words can give a result where
the page said "nothing found" before.
English and Ukrainian questions get no help: the words are Polish.
Morfeusz does not join the verb `przedawniać` with the noun `przedawnienie`, so art. 118 is
not certain to gain. No synonym list here.

## Tests first
Unit: join, stop list and 2-word rule, weights, vectors down. Integration (PostgreSQL):
word ranking of the day and the newest build only; the migration fills stored rows and
keeps them.

## Gate before merge
The 36 questions (pl, en, uk) on the real Civil Code with EmbeddingGemma 2: the totals in
the first 6 and first 15 do not fall, and no language gets worse. Art. 118 before and after,
and 2 or 3 off-topic questions.

## Result
Civil Code on 2024-01-01 (1308 wordings), EmbeddingGemma 2 8-bit, the questions of
`questions.json`. Expected article of 36 (pl, en, uk) in the first 4 (what a written answer
reads), 6 (what the page shows) and 15:

| Search | First 4 | First 6 | First 15 | Art. 118 rank pl, en, uk |
| --- | --- | --- | --- | --- |
| Vectors only (before) | 23 (8, 6, 9) | 27 (10, 8, 9) | 31 (11, 9, 11) | 3, not in 50, 3 |
| Plain join of both lists | not measured | 27 (10, 8, 9) | 32 (12, 9, 11) | 7, not in 50, 3 |
| Words at half weight | 24 (9, 6, 9) | 28 (11, 8, 9) | 32 (12, 9, 11) | 5, not in 50, 3 |
| 4 vector hits kept | 23 (8, 6, 9) | 28 (11, 8, 9) | 32 (12, 9, 11) | 3, not in 50, 3 |
| 3 vector hits kept (chosen) | 26 (11, 6, 9) | 28 (11, 8, 9) | 32 (12, 9, 11) | 3, not in 50, 3 |

**The word search does not help art. 118, and no longer harms it.** The question shares only
`rok` and `roszczenie` with the article (`przedawnia` is not `przedawnienie`). The gain is on
other Polish questions (art. 556, 673, 941, 991). The four off-topic questions give the same
articles as before.

The number of kept hits was picked on these 36 questions, so the gain is not a clean test.
The questions of `docs/design/place-in-search/design.md` were not saved; these are new ones,
so the two tables do not compare.

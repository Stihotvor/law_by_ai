# The verb of "limitation" in a Polish question

## The problem
A question on "Law on a date" that says "przedawnia się" ranks art. 118 of the Civil Code
poorly. Morfeusz reduces that verb to `przedawniać`. Art. 118 and most of the title on
limitation use the noun `przedawnienie`, a different base form, so the word ranking does not
count the word. For "Po ilu latach przedawnia się roszczenie?" art. 118 is 37th by words.

## The change
`question_words` (`src/core/law_versions/search.py`): a word of the question that is this verb
also counts as its noun.

| Word of the question | Base forms searched |
| --- | --- |
| the verb (`przedawnia`, `przedawniają`, `przedawni`) | `przedawniać`, `przedawnić`, `przedawnienie` |
| the noun (`przedawnienie`) and the participle (`przedawniony`) | unchanged |
| the verb beside the noun | both become the three forms, so one concept counts once |

The noun already carries `przedawnić`; only `przedawniać` is withheld from it. One direction only. With the noun also matching the verb, art. 118 fell from 18th to 20th for
the English question, whose glossary words hold the noun.

Only this verb, because it is the only measured gap. No change to stored data, no migration.

## Limits
- English stays out of the first 15: the vector ranking does not find art. 118 at all.
- A question that asks by "time" and not by "term" gains less.

## Tests first
- Unit: each verb form gives the noun; the noun, the participle and other words are unchanged;
  verb beside noun counts once and still
  finds a verb-only article.
- Integration (PostgreSQL): a verb question finds an article that holds only the noun.

## Gate before merge
`scripts/eval_law_search.py` before and after on the six laws: no question and no language
ranks worse. Plus verb questions about other limitation articles, to see over-tuning.

## Result
Six laws, day 2024-04-01, EmbeddingGemma 2 8-bit. The eval moved on one question only: art. 118
in Polish. Polish went from 31 to 32 of 42 in the first 4 and from 35 to 36 in the first 6.
English and Ukrainian are unchanged.

| Question | Expected | Rank before | Rank after |
| --- | --- | --- | --- |
| Po ilu latach przedawnia się roszczenie? | art. 118 | 7 | 4 |
| Po jakim czasie przedawniają się roszczenia majątkowe? | art. 118 | 49 | 10 |
| After how many years does a claim become time-barred? | art. 118 | not in 15 | not in 15 |
| Через скільки років спливає позовна давність? | art. 118 | 4 | 4 |
| Kiedy przedawnia się roszczenie stwierdzone wyrokiem sądu? | art. 125 | 1 | 1 |
| Po jakim czasie przedawnia się roszczenie o naprawienie szkody wyrządzonej czynem niedozwolonym? | art. 442^1 | 1 | 1 |
| Czy przedawnia się roszczenie o zniesienie współwłasności? | art. 220 | 1 | 1 |
| Po jakim czasie przedawniają się roszczenia ze stosunku pracy? | Labour Code art. 291 | 1 | 1 |
| Kiedy przedawniają się roszczenia sprzedawcy z umowy sprzedaży? | art. 554 | not in 50 | 47 |
| Kiedy przedawnia się prawo do zachowku? | art. 1007 | 4 | **6** |

The loss on art. 1007 is an accepted exception to the gate above: it uses the verb itself, and the articles with the noun now
count the word too, so the word weighs less. It stays among the 6 hits that the page shows, but
with written answers on (off by default) it drops out of the 4 articles that the model reads. Adding the noun as a separate word instead was
worse (art. 1007 12th, art. 118 7th and 18th).

After this measurement art. 554 and art. 1007 were added to `data/eval/law_search.json` in three
languages, so that the gap and the loss stay visible. `docs/evals/law-search.md` is written from
the new set (44 questions a language); its totals do not compare with the 42 above.

# Article versions from amending acts

First step of multi-hop answering over time: know the wording of an article on a date.

## Decision

Consolidated texts are checkpoints. The changes of the amending acts between two checkpoints
are replayed on the first one, and the second one checks the result
(`src/core/law_versions/`). An instruction or a date that the rules do not parse is reported,
not guessed. Nothing is stored yet: storage, graph and search come next and need an ADR.

## Trial on the Civil Code (DU/1964/93)

    python scripts/law_versions.py DU/1964/93 DU/2023/1610 DU/2024/1061 --out law-versions

| Checkpoints | Operations applied | Articles that differ |
| --- | --- | --- |
| 2023-07-28 to 2024-06-19 | 20 of 20 | 1 of 1,296 |
| 2022-06-02 to 2023-07-28 | 48 of 54 | 16 of 1,295 |

The rules were written against the first period. The second one was run afterwards and then
led to fixes (number words in dates, repeal of a sentence), so neither is a clean test.

## Known limits

- A consolidated text prints wording that is not yet in force. An insert that is already
  printed gets its start date from the amending act; a replacement printed early is not handled.
- Not parsed: a change of one word "in the various cases", the repeal of a whole division.
- The source HTML has defects: art. 82 of the Civil Code is inside a heading in DU/2023/1610.
- The two newest consolidated texts of the Civil Code are only PDF.
- An exception that names a letter or a paragraph leaves that date unknown, so the change
  waits for review.
- Constitutional Tribunal judgments and corrections are not read.
- A match proves the wording, not the date. Dates need a check by a person.

## Storage

`core.law_versions.build` gives each wording a status. `verified` means that the last
wording of the article agrees with the next consolidated text; it does not check the dates
or the wordings in between. `review` marks an article with a failed change, an unknown date
or a difference. `PostgresLawVersionStore.at` answers nothing for a day before the first
consolidated text or after `known_until`.

The store adds a build and never updates one. The app role could add rows for any law, so
"only the indexing job writes" is a rule of the code, as for procedures.

Civil Code, 2023-07-28 to 2024-06-19: 1,309 rows for 1,296 articles, 1,308 verified and 1
in review, about 0.7 MB.

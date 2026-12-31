# Article versions from amending acts

First step of multi-hop answering over time: know the wording of an article on a date.

## Decision

Consolidated texts are checkpoints. The changes of the amending acts between two checkpoints
are replayed on the first one, and the second one checks the result
(`src/core/law_versions/`). An instruction or a date that the rules do not parse is reported,
not guessed. Storage and search are described below and in ADR-0020.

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

`core.law_versions.build` gives each wording a status. `verified` means that the wording is
in the first consolidated text, or is the last one and agrees with the next text. A wording
between them is `unverified`. `review` marks an article with a failed change, a replacement
that changed nothing, an unknown date or a difference; `doubt` keeps which of these it was, and
admins read the list on the page "Wordings to review". `start_basis` is `unknown` for a
wording of the first text and `parsed` for a date read from an amending act. No date is
`checked` yet. `PostgresLawVersionStore.at` answers nothing for a day before the first text
or after `known_until`.

The store adds a build and never updates one. It refuses a build that starts later than
the stored one. The app role could add rows for any law, so "only the indexing job writes"
is a rule of the code, as for procedures.

## Weekly update

`core.law_versions.update.build_law` replays each pair of consolidated texts with HTML,
joins the periods, and then replays from the newest text to today. `known_until` stops the
day before the first later change that is unread, undated or not tied to an article. A
start date is `checked` when the API gives the same date for the amending act. The worker
runs `update_law_versions` on Sunday for the laws of `LAW_VERSIONS`. Not built: a file of
hand corrections for review rows, and PDF texts as a second check.

Civil Code, 2022-06-02 to 2023-07-28: 1,334 rows, of which 27 are in review.

## Search on a day

Contract: `LawWordingSearch.search(query, on, limit=10)` gives `LawHit` (law, article version,
`known_until`, similarity), best first. A bad query or limit raises `ValueError`; the errors
of the embedder and the stores pass through.

Each distinct wording of an article is embedded once, in pieces of the size of a document
chunk, in its own Qdrant collection (`<collection>_law--<model>-<size>`). The weekly job
adds what is missing. The vector store proposes wordings and PostgreSQL keeps the one in
force on the day. Old wordings stay in the collection.

A second ranking by Polish words is joined by rank (`docs/design/law-word-search/plan.md`).

Limits: the word ranking helps Polish questions only. Only the nearest 100 pieces are looked
at, so many wordings of one article can crowd out others. A day without a covering build
gives no hit, the same as no match. No page calls the search yet. Quality is not measured.

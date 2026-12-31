# Load the laws of the charter

## Aim

An installation can load the laws of the four areas of `docs/intention.md`, not only the
Civil Code, by setting one `LAW_VERSIONS` line. Nothing is approved by this: a wording that
the build cannot vouch for stays in review, and the pages say so.

## What the trial builds showed

Built on 2026-12-31 from the Sejm ELI API with `build_law`, without a database.

| Law | Key | First text | Covered from | Covered to | Articles | In review |
| --- | --- | --- | --- | --- | --- | --- |
| Civil Code | DU/1964/93 | DU/2022/1360 | 2022-06-02 | 2025-07-12 | 1301 | 22 |
| Family and Guardianship Code | DU/1964/59 | DU/2020/1359 | 2020-07-14 | 2025-10-07 | 247 | 7 |
| Labour Code | DU/1974/141 | DU/2023/1465 | 2023-06-13 | 2024-08-08 | 513 | 3 |
| Personal income tax | DU/1991/350 | DU/2024/226 | 2024-02-06 | 2024-06-10 | 269 | 28 |
| Act on foreigners | DU/2013/1650 | DU/2023/519 | 2023-01-24 | 2024-08-08 | 626 | 155 |
| Equal treatment act | DU/2010/1700 | DU/2023/970 | 2023-05-09 | 2025-05-31 | 27 | 11 |

The Tax Ordinance (DU/1997/926) is left out of the line: from DU/2022/2651 it covers only 21
days, and from DU/2021/1540 (to 2022-12-20) it has 168 of 730 articles in review.

No law reaches today. A build stops the day before the first later amendment that the
Sejm publishes without HTML, or that the parser cannot date or tie to an article. The page
"Law on a date" accepts a date up to the latest day that any law covers and lists a law that
ends earlier as not searched. Closing this gap needs another source of text or parser work,
and is not part of this task.

A side effect: an article named without its law is found only when every loaded law covers
the date, with these laws 2024-02-06 to 2024-06-10.

## Choice of the first text

A later first text puts fewer wordings in review but covers a shorter past. The first text
is the oldest one, not older than the one needed for a usable result, that keeps the review
list short: for example the income tax act has 138 of 280 articles in review from
DU/2022/2647 and 28 of 269 from DU/2024/226. Once a build is saved, the store refuses a
build that starts later, so the first text is not moved later afterwards.

## Changes

1. `core/law_versions/amendments.py`: the dash after the year in a title is optional. The
   Labour Code is listed as "... r. Kodeks pracy" and its amending acts write
   "... r. - Kodeks pracy", so no amendment was recognised. From DU/2022/1510 the change
   takes the articles in review from 97 to 72.
2. `tasks/law_versions.py`: one `SejmActSource` for each law. The source keeps the bytes of
   every act it read. One source for all the laws kept about 360 MB and peaked at 436 MB
   in a worker limited to 896 MB. `close()` also drops what was read, so it is free while the
   wordings are embedded.
3. `docker/.env.example`: the ready `LAW_VERSIONS` line, still commented out.
4. `docs/operations.md`: the laws, the table above, the side effect, how long the first run takes.

## Tests

- Unit: an amending act matches a title with and without the dash, both ways.
- Unit: each law gets its own source, and each source is closed.
- The `.env.example` line parses with `Settings.law_versions`.

## Not measured

The time and memory of embedding the wordings of these laws.

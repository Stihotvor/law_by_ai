# What changed in a law between two dates

## Goal
A signed-in user picks a loaded law and two dates on the Changes page and sees the
articles whose wording differs. Each article opens its diff. Nothing is claimed that the
stored history does not support.

## Design
- `core/law_versions/compare.py`, a pure function
  `compare_dates(versions, known_until, start, end)` over the newest build of one law.
- `PostgresLawVersionStore.build(law_key)` returns that build and its `known_until` in one
  query. No migration.
- `ui/views/changes.py`: a second tab "Law between two dates" beside the document list.

## Rules
- `start < end`. `end` is at most `known_until`. `start` is at least the first day of the
  history (the smallest `valid_from`). Otherwise the page names the covered days and
  compares nothing.
- Each article and day has a wording, no wording, or an unknown one.
  - A row with text is a wording. A row without text, or with "(uchylony)", is no wording.
  - A day with no row is no wording only when it is before the first row of the article,
    that row has no text and it is not `review`. This is how a later consolidated text
    records an article that it adds. Any other missing row is unknown.
- A comparison is certain only when both days are known, neither row is `review`, and no
  row has an end date that is not known (`valid_to` is set and `next_start` is unknown or
  nothing). An uncertain article is listed under "Cannot be told", also when the texts
  are equal.
- Certain: no wording on both days, or equal texts (`wording_key(normalize(...))`, so two
  printings are one wording) are no change. Else **Added** (no wording before),
  **Repealed** ("(uchylony)" after), **No longer in the text** (no text after), else
  **Changed**.
- A listed `unverified` wording carries a warning. The page counts the unlisted articles
  that rest on one, and shows the count of "Cannot be told" beside "no differences".
- Only the two days are compared. The page says that a change undone in between is not
  listed.

## Tests first
Unit: added, changed, repealed, removed, same text in two printings, review, unknown end,
open rows, missing row before, after and between rows, no wording on both days, dates outside the history. Store: `build` on PostgreSQL. Page: AppTest for the
list, the diff, the refused dates and markup in texts.

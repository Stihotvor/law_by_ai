# Wordings that need review

## Goal
An admin can see which article wordings are uncertain and why, and open the sources.
The page only reads. Readers with the role `user` do not see it.

## The reason is not stored today
`law_version.status = 'review'` says that a wording is doubtful, not why. So the build
keeps the reason:
- new column `law_version.doubt` (text, not null, default empty) and field
  `ArticleVersion.doubt` (last field, default empty);
- `build_versions`: for a failed change "<act> <place>: <replay reason>", for a difference
  "differs from the next consolidated text", for a replacement that a consolidated text
  already prints "the consolidated text already prints a later replacement";
- `update._join` and the tail of `build_law` carry the reason wherever they carry `review`;
- `doubt` is empty when the status is not `review`.

Old rows have no reason. The page says "Not recorded until the next update". The update
task saves a new build when the reason differs, so the rows fill by themselves.

## Read
`PostgresLawVersionStore.under_review() -> list[InForce]`: rows with status `review` of
the newest build of each law, ordered by law, article position, start. It gives
`next_start` with the same subquery as `in_force`.

## Page
`src/ui/views/law_review.py`, URL `law-review`, gated like Failed tasks
(`require_admin`, hidden no-access page for others), wide layout.
One table (`st.dataframe`): law, article, start, end, why, set by, official source
(link), the article on that day (link to the Law on a date page).
- Start: "already on D" when the start is unknown, else D.
- End: empty when open, the last day when the next start is known, else "not known".
- The source link is the one of the Law on a date card; the function moves to
  `ui/components/official.py` and both pages use it.
- Fixed text when the store fails; the log holds the class name only.

## Tests, written first
Unit: reasons from `build_versions` and `_join`; the page (table, empty, store error,
user refused); navigation. Integration: the migration and `under_review` (newest build
only, review rows only).

## Not included
Marking a wording as reviewed, editing, export.

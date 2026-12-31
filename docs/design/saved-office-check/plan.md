# Keep the office note and check date on saved checklists

## Goal
A checklist from the history, on the page and in the download, shows "Verify with the office"
and "Last checked" for each step, as a new checklist does. Today they are not stored.

## Change
1. `core/citations.py`: `ScoredHit` and `Citation` get two optional fields,
   `verify_with_office: str | None` and `last_checked: date | None`. `decide` copies them.
   Search leaves them empty.
2. The Ask agent sets them from the procedure step. A Polish question stores the same note
   as the page shows.
3. Migration after `d7a1c9e4b260`: `citation` gets two nullable columns,
   `verify_with_office text` and `last_checked date`, with one CHECK: both empty, or both set
   and the note not blank. Existing rows stay as they are, with both empty. Grants and row
   level security of the table cover the new columns.
4. The answer store writes and reads them. `validate_answer` rejects a half-set pair and a
   blank note before the database does.
5. The Ask history and the saved download show the two lines when they are stored. An old
   answer shows neither.

## Choices
- The values are copied at the time of the answer. A later change of the procedure does not
  change a saved answer. The history never reads the current procedure.
- Columns on `citation`, not a new table: each saved step is one citation row.
- No length limit on the note. A procedure has none either (only the 256 KiB file limit), so
  a lower limit here could stop an approved checklist from being saved.
- The CHECK names the nulls, because a CHECK passes on NULL: both NULL, or both NOT NULL and
  the note not blank. `CitationRow` carries the same columns and CHECK.
- The CHECK is added `NOT VALID` and validated in a second transaction. The first one is
  already committed if the validation times out, so the upgrade can run again
  (`ADD COLUMN IF NOT EXISTS`, `DROP CONSTRAINT IF EXISTS`).
- The downgrade stops, changing nothing, while a row holds a value. It lifts `FORCE ROW LEVEL
  SECURITY` to count, locks the table, and restores it.
- The stored note is untrusted text: `st.text` on the page, `_plain()` in the download.

## Tests first
- Unit: `decide` keeps the fields; the agent sets them; the pair rule; page and download show
  the lines for a new row and not for an old one.
- Integration: store round trip with and without values; the CHECK rejects a half pair; the
  migration keeps an existing citation row, runs again from a half-done state, and the
  downgrade guard works as the owner and restores FORCE.

## Review
An architect review (Opus) approved the plan with the points above. Eugen lets it stand in
for their plan and diff approval.

## Not in scope
Filling old answers from the procedure (the stored revision's steps are not certain to match).

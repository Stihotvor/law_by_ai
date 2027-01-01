# Warn on a saved answer from an older procedure revision

## Problem
A saved answer keeps the steps of the revision it was built from. The history prints that
revision number and never says when a newer approved revision has corrected the steps.

## Rules
- A history entry on Ask whose saved revision is older than the current approved revision
  of that procedure shows a warning that names the newer revision.
- The download of that answer carries the same warning.
- A current entry, a refusal and an entry without a procedure show nothing new.
- If the procedures cannot be read, the history still shows. Each entry with a procedure
  says that its version cannot be checked.

## Decision
The check runs when the page is shown, with one `list_procedures()` call (approved
revisions only, so a draft never warns). Nothing new is stored, and no schema changes.
The saved steps stay unchanged, because they record what the user was told.

## Tests
Unit tests of the page for each rule, and one browser test: ask, approve a newer
revision, see the warning in the history.

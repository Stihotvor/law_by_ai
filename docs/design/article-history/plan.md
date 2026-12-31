# Article history on "Law on a date"

## Need
The page shows the one wording of an article that was in force on the asked day. The reader
cannot see the other wordings, or what changed between them.

## What changes
- Each article on the page (found, "show more" and referred to) gets a "History" button.
- It opens a window with every wording of the article in the newest build of its law,
  oldest first, and the day up to which amendments are included (from the same build).
- Each wording shows its dates, the acts that set it, and the warning when its status is
  "review" or "unverified".
- From the second wording on, the window shows the line diff against the wording before it
  (`difflib.unified_diff`, shown as code). The full text is under an expander.
- Two neighbours with the same text say so and show no diff.

## What the window must not claim
- When the next wording has an unknown start, its first day is the day of a consolidated
  text, not the day of the change. The earlier wording then has no end date and says so, and
  the diff is called a difference between the recorded texts.
- When two wordings do not touch, the window says that nothing is recorded between them and
  shows the full text, not a diff.
- A closed wording that no next one touches has no end date: the window says that the text
  of that day does not have the article, and that the real end date is not known.
- A wording with no text is not "in force": "No wording from ... to ...". For "review" no
  text is recorded; otherwise the article was not in the law, as far as the loaded texts show.
- The history starts at the first loaded text, and the window says so. With any "review"
  wording it says that changes can be missing and dates can be wrong.

## Parts
- `PostgresLawVersionStore.history(law_key, article) -> list[InForce]`: newest build only,
  ordered by `valid_from`, `position`. An unknown article gives an empty list. A bad law key
  raises `ValueError` (`check_law_key`).
- `src/ui/views/law.py`: the button and the window. A read error shows the fixed
  "cannot be searched" text and logs the class name only. Texts are shown with `st.text` or
  `st.code`, never as markdown.

No migration and no new index: the read uses the primary key `(law_key, recorded_at, article, ...)`.

## Limits
The history is what the newest build holds. The oldest wording can be older than its date
("already on"). Diffs are by line, so one changed word marks the whole paragraph.

## Tests (written first)
- `tests/integration/test_law_version_store.py`: order, newest build only, unknown article.
- `tests/unit/ui/test_law_page.py`: dates, warnings, diff, no-text wording, read failure.
- `tests/e2e/test_law_page.py`: open the window and see the diff.

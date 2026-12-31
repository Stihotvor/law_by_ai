# End dates on article cards

## Problem
A card on "Law on a date" shows "In force from X to Y" for every wording with an end.
Y is often only the day of a consolidated text: the day the change was noticed, not the day it
happened. The loaded texts do not support such an end date.

## Rule (the same as in the history window)
An end date is shown only when a next wording starts on it and that start is known.

| Next wording | The card shows |
| --- | --- |
| none, open wording | "In force from X" |
| starts on `valid_to`, start known | "In force from X to Y" |
| starts on `valid_to`, start unknown | "In force from X" and "The next wording was found in the text of D. The real date of the change is not known." |
| nothing starts on `valid_to`, or only an unknown start with no text | "In force from X" and "The text of D does not have this article. The real end date is not known." |

## Design
- `InForce` and `LawHit` get `next_start: StartBasis | None`: how the start of the wording that
  begins on `valid_to` is known. `None` means no wording begins there. A row with no text and an
  unknown start does not count: the text of that day lacks the article. The field has no default,
  so it cannot be forgotten.
- `PostgresLawVersionStore.in_force` fills it with a subquery on the same build (same law,
  `recorded_at` and article). No migration.
- `LawWordingSearch` copies it onto its hits.
- `ui/views/law.py`: the card and the "Local version" window use the rule. The history window
  and the card share the two sentences and the check (`next_start` in `core/law_versions/build.py`).

## Review
An architect review (Opus) asked for the no-text case, in the history window too, and no default.
With these it approves the plan.

## Not changed
The stored dates and which wording is found for a day.

## Tests (first)
- Integration: `in_force` gives `next_start` for each of the four rows, from the newest build only.
- Unit: search copies it; the card shows each of the four rows.

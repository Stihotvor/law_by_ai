# Text comparison

Task 4 of the UI design book (decision 5): show changes inside the text, with a switch to side
by side, wherever the app compares two texts.

## Where

| Place | Input | Unchanged text |
| --- | --- | --- |
| Law on a date, article history | two stored wordings | folded, can be opened |
| Changes, Law between two dates | two stored wordings | folded, can be opened |
| Changes, Documents | unified diff from the version repository | a note between the parts |
| Procedures, revision diff and draft review | unified diff of the revision YAML | a note between the parts |

The article history also gets the list of wordings from the approved picture: pick one and
see it compared with the wording before.

## Parts

- `core/textdiff.py`: pure. Aligns lines, then words inside a changed line. The result is rows
  of `(same | removed | added, text)` pieces.
- `ui/components/comparison.py`: turns rows into HTML for `st.html` and draws the switch.

## Rules

- Every piece of text is HTML-escaped. Law, document and procedure texts are never markup.
- Removed text is struck through and added text is underlined, so colour is not the only sign.
- A line that introduces a changed point (such as `§ 1: ...:`) stays visible.
- Work is bounded: a changed line looks for its partner among the next 20 lines only, and a
  very long line is shown as removed and added without a word comparison.

No change to stored data, the version store or the procedure service.

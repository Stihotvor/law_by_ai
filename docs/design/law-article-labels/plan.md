# Labels, tables and formulas in article texts

## Fault
Article texts come from `core/law_versions/html.py`. It prints the unit types of the Sejm HTML
("para", "pass", "pint", "lett"), superscripts as `2_1`, tables as one line and formulas as LaTeX.

## Change
- Labels: `§`, `ust.`, `pkt`, `lit.`, `rozdział`, also in the reasons on Wordings to review.
- Superscripts: `pkt 2¹`, `art. 6b³`.
- A data table is one line per row, cells between `|`, `-` for an empty cell. Merged cells are
  written once. Layout tables stay plain text.
- A formula is plain text on its own line: `((a + b)*1,3) / (a + b + c + d)`.
- The vector collection gets a new text form (`-3`), so old vectors do not take places in a
  search.

## Upgrade
Stored builds are append-only. The next law update adds a new build and embeds it. No migration.

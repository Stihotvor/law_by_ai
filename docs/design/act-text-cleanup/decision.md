# Fetched act text: glued words and footnotes

## Fault
The HTML text of a Sejm act (for example DU/2010/1700) had words run together
("Ustawaz dnia", "r.o wdrożeniu") and each footnote in the middle of its sentence.

## Causes
1. The heading is three `<span>`s that only the page style puts on separate lines.
2. Each footnote marker holds its full text as a hidden tooltip. The page also
   lists all footnotes at its end.
3. Where a footnote holds a list, the API closes the tooltip too early and the
   rest of the list lands in the next heading.

## Decision
`agents/fetch/formats/_acts.py`, used by the HTML parser:

- a new line before each heading span, a space before each table cell;
- a marker is written `[1)]`; the footnote text stays only in the list at the
  end, under the added line `Przypisy`;
- the tooltip and the stray list items are left out only when every one of them
  is found in that list. Otherwise (broken markup, no list) nothing is hidden on
  that page.

PDF text and web pages fetched by address are not changed. The table of contents
stays. Law article versions use their own parser.

## Check
For DU/1964/93, DU/2010/1700, DU/2022/2000, DU/2023/900 and DU/2024/1000 every
text node of the page is still in the new text.

## Upgrade
Stored documents keep the old text until the act is fetched again. The new text
then needs approval.

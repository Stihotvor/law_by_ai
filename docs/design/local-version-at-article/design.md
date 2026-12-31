# Local version opens at the article

## Need
"Local version" on a search result opens the whole law at its top. The reader must scroll to
find the article that holds the found text. A page that is not a Sejm act also has a button
labelled "Official source", which claims too much.

## What changes
- A click on "Local version" hands the result's quote to the Documents page in the browser
  session. The quote is an exact slice of the document text.
- The opened view finds the quote and shows the text from the last `Art. N` line at or before
  it. A quote starts with up to 150 characters shared with the chunk before, often the end of
  the previous article, so an `Art. N` line that close inside the quote wins.
- A text with no such line starts at the line of the quote.
- A "Show from the start of the document" switch gives the whole text.
- A quote that is not in the text (the text changed, or the page was reloaded) shows the
  document from the start, as before.
- The button to a page that is not a Sejm act is labelled "Source".

## Not changed
"Local version" on "Law on a date" opens a window with that one article only, so it is
already at the article.

## Limits
A quote can cover several articles. The view starts at the one where the quote begins (after
the shared characters), which is not always the one that matches the search best. The other
articles follow below, and the switch shows the text above.

## Tests
`tests/unit/ui/` (Documents page, Search page, citation component) and
`tests/e2e/test_search_page.py`.

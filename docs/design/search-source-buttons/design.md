# Source buttons on search results

## Need
A reader of a search result wants to read the loaded document and to check the official text.
The old "Source" link opened whatever address the document was loaded from.

## What the page does
Each result has:
- **Local version**: opens the Documents page with that one document (`?document=<id>`).
  The page shows it read-only with its full text, and "All documents" goes back to the list.
  The store reads it, so tenant rules apply: a foreign or missing id shows "Document not found."
- **Official source**: for a Polish act from the Sejm ELI API or ISAP it opens the readable HTML
  text of the act, with a **PDF** button beside it (some acts have only a PDF). Any other
  `https` address opens as it is, on a button labelled "Source". Any other value shows as plain text.

The Ask, Procedures and document list views keep their "Source" link.

## Limits
- "Local version" opens at the found article; see `local-version-at-article`.
- The official buttons show the published text of the act, the same text that the fetch loads,
  not a later consolidated text.

## Tests
`tests/unit/ui/` (citation component, Search page, Documents page) and
`tests/e2e/test_search_page.py`.

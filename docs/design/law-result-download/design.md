# Download a Law on a date result

## Need
A reader wants to keep or send what the page showed: the date, the laws searched, the articles
with their warnings and official links, and the information-only notice.

## Plan
`src/ui/views/law.py` gets a pure function that writes the shown result as Markdown, and a
`Download as Markdown` button (`st.download_button`, `on_click="ignore"`) in the result, only
when articles were found. File name: `law-on-YYYY-MM-DD.md`.

Content, in page order:
- title, the information-only notice, "The law as it read on <day>."
- laws searched (title, or the id when there is none), laws left out for the date, the partly-indexed note,
  the transitional provisions note
- each article on screen (the first six, the rest after "Show more", and referred-to ones with
  "Referred to by"): title, article and law id, location, in-force line, "Wording set by",
  status warning, the article text, what the official act is, and the HTML and PDF links
- per article "Amendments included up to <day>": the file outlives the page, and an open
  in-force line must not read as "still in force today"
- one line each when the page shows a written answer, or has more articles behind "Show more",
  so the file does not look complete when it is not

The page and the file share the helpers for the article lines, the laws searched, the act and
the warnings, so they cannot say different things. An architect agent approved this plan.

## Choices
- The question and the model's written text are left out. The question can hold personal facts,
  and the ask lists neither.
- The article text goes in a `text` code fence, longer than any backtick run inside it, so
  Markdown cannot renumber "1)" lists or render markup. Cost: a renderer does not wrap long lines.
- Titles, locations and sources are escaped and kept to one line.

## Tests
Unit tests in `tests/unit/ui/test_law_page.py`: content, order, warnings, links, the fence,
"Show more", no question in the file, no button when nothing is found.

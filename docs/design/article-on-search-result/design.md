# Each search quote names its article

## Need
A search result shows a quote and the law's title. The reader cannot see which article the
quote comes from.

## What changes
- A pure helper `core/search/article_label.py`: `article_label(text, quote) -> str | None`.
- `CitedAnswerService` gets an optional `texts(document_id) -> str | None` and sets
  `ScoredHit.article`. `ui/search_service.py` passes `store.get_document(id)["content"]`
  (same tenant read rule as the search). The Search page already shows `Citation.article`,
  and the answer store already saves it, so neither changes.

## Rules of the label
A wrong article is worse than none, so every doubt gives no label.
- An article heading is a line that starts `Art. N.` (also `N` with a letter or superscript).
- A quote starts with up to 150 characters shared with the chunk before. The first article is
  the first heading within them, else the last heading before the quote.
- A quote that runs on shows a range: `Art. 117-119`.
- The unit is the nearest line above the first article that is only Część, Księga, Tytuł,
  Dział, Rozdział or Oddział with a number: `Art. 118 (Dział VI)`. `Dział II - Name` lines
  are a table of contents. A range that crosses into another unit names none.
- Headings and units inside matched „…” are new wording of an amending law and do not count.
  An unpaired mark is ignored.
- A law numbers its articles upwards. No label for a heading off the longest upward run
  (a PDF prints `Art. 22¹` as `Art. 221`; new wording with no closing mark).
- No unit when a heading in a form that is not read (`Dział II. Umowy`) lies after it.
- No label when the quote occurs twice, after an annex or the publisher's notes, when there is no
  article (preamble), or when the text cannot be read. The search never fails for a label.

## Limits
A stray `„` closed by a later stray `”` hides the headings between them.

Each search reads the text of up to 10 documents.

## Tests
`tests/unit/core/search/test_article_label.py` (also a quote before any article),
`tests/unit/core/search/test_cited_answers.py`, `tests/unit/ui/test_search_service.py`.

# Link to an article on Law on a date

## Need
A reader wants to bookmark or share the article they found.

## Decision
- The address holds the law, the article and the date: `/law?law=DU/1964/93&article=118&date=2024-01-01`.
- The question is left out. It can hold personal details, and addresses end up in histories and logs.
- Opening the address shows that article as it read on that day, above the form. It reads the
  database only: no search, no model and no quota.
- The page is gated as before, so a visitor signs in first.
- A value that is not a law key, an article number or a day in the allowed range is ignored.
- Each article card has a **Link** button that shows the address to copy.
- A new question clears the address.

## Not done
The address does not restore a whole search result, and a search does not fill it in: the
**Link** button gives it. A later build of the law can change what an old link shows.

## Tests
`tests/unit/ui/test_law_page.py` for the parameters and the button, `tests/e2e/test_law_page.py`
for opening a link before sign-in.

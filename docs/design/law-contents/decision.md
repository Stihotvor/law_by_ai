# Read a law by its contents

## Need
A reader wants to open an article of a loaded law without writing a question. It must work with
no model server.

## Decision
- The page "Law on a date" has two tabs: **Ask a question** (the form and its results, as before)
  and **Read a law**. A linked article and the list of loaded laws stay above the tabs.
- **Read a law** has: a law, a date (no default) and an article. The article box is searchable,
  and each entry shows the headings above the article. There is no separate chapter filter,
  because the stored headings are not clean enough to group by.
- The list comes from a new read, `contents(law_key, on)`: `(article, location)` of each article
  of the newest build that is in force on that day, with the same date rule as `in_force`. It
  holds the articles with a text, and those marked for review with no text: for these it is not
  known whether the law had them. It is ordered by article number in Python. `position` orders
  the wordings of one article only, so it cannot order the law.
- An article is opened the way a linked article is: the same card (or "no text is recorded"),
  the day, and the note on transitional provisions. Its buttons have their own keys, because the
  same article can also be among the question results.
- A day with no wording of the law says so and names the law's own last day.
- The date box allows the same days as the question form.
- A change of a choice clears a linked article from the address.
- A refused or empty question does not hide the second tab.
- It reads the database only: no search, no model and no quota.

## Not done
No tree view, no chapter filter and no reading of a whole chapter on one screen. The choice is not put in the
address; the **Link** button gives it.

## Tests
`tests/integration/test_law_version_store.py` for `contents`, `tests/unit/ui/test_law_page.py`
for the tab, `tests/e2e/test_law_page.py` for one article opened from the list.

# Guidance when Search finds nothing

## Problem
"No results." and "No reliable answer." are dead ends. The reader cannot tell whether the law
they need is loaded at all.

## Decision
Under either message the Search page shows:
- that Search looks only in approved documents,
- the laws that "Law on a date" has, each with the date its amendments reach, and that an unlisted law is not covered by it,
- a link to "Law on a date".

The list comes from the store call that Home and Law on a date already use. It is shared data
with no tenant. Titles can hold markup, so they are shown with `st.text`.

The list is not what Search looks in, so the text says which page each statement is about.
If the list cannot be read, a fixed text shows and the link stays. With no law loaded, there is
no link.

Rejected: one component shared with Home. It saves three lines and widens the change.

## Tests
Unit (`tests/unit/ui/test_search_page.py`): no hits, weak hits, a normal answer, no law loaded,
list failure. Browser (`tests/e2e/test_search_page.py`): the link shows with no results.

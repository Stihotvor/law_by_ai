# Open an article by its number

## Problem
On "Law on a date" a question such as "art. 118 KC" goes through meaning search only, so the
named article may be low in the list or missing.

## Done when
- A question that names an article shows it first, with the wording in force on the date.
- PL, EN and UK forms work.
- A number that no law has, or a law that is not clear, gives the normal search result.

## Design
`core/law_versions/named.py` reads the question. `LawWordingSearch.search` puts the named
articles before the meaning hits. The page and `answer.py` do not change. No new stored data.
The rule is strict on purpose: when in doubt, nothing extra is shown.

- Article forms: `art.`, `artykuł…`, `article`, `стаття…`, `ст.` and a whole number: `118`,
  `5a`, `22¹` or `22^1`. A form that could be cut short (`22(1)`, `22-1`, `5 a`,
  `22 ze zn. 1`) is not picked.
- Law named: an abbreviation or a code name in PL, EN or UK, directly next to the article.
  Another word between them means no name. After the name (or after the number, when the name
  is first) only the end, another article or a known safe word may follow.
- No law named and a digit is left over (`art. 22 1`): no pick.
- No law named: the article is picked only when every other word of the question is a known
  neutral word (what, say, co, mówi, що, …), every loaded law covers the date, and exactly one
  of them has that number (a repealed article counts).
- A named hit has similarity 1.0 and is shown also when meaning search finds nothing.
  Meaning hits follow, without duplicates, up to `limit`.
- A wording that needs review keeps its status, so the warning shows and no model reads it.

## Tasks
1. Tests: `test_named.py` and `test_search.py`.
2. `named.py`, then the lookup in `search.py`. `VersionReader` gains `laws` and `loaded`, which
   the store has.

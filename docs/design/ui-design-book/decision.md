# UI and UX design book

Approved by the owner on 1 January 2027, one decision at a time. No app page has changed yet.
The app gives legal information, not advice, about Polish law.

## Why

A manual test found the interface inconsistent and hard to use:

- Three pages take a question (Search, Ask, Law on a date), so a question goes into the wrong one.
- Long notices and full law titles push the form off the screen. All buttons look alike.
- Changes between wordings show as a code diff.
- One long Procedures page mixes reading, review and upload.

## Patterns

| Pattern | Meaning here | Source |
| --- | --- | --- |
| One clear question | One thing asked, one main button, never asked twice | [GOV.UK question pages](https://design-system.service.gov.uk/patterns/question-pages) |
| Numbered steps | A procedure is an ordered list of steps | [GOV.UK step by step](https://design-system.service.gov.uk/patterns/step-by-step-navigation) |
| No dead ends | A refusal offers the next action | [Baymard](https://baymard.com/blog/no-results-page) |
| Law at a point in time | Dated articles, dated addresses, compare wordings | [legislation.gov.uk](https://www.legislation.gov.uk/search/point-in-time) |
| Short first | Details open on demand | common practice |
| Filters beside results, errors at the field | Same control everywhere, typed text stays | common practice |

## Decisions

The pictures show the options with invented or shortened sample content.

| No. | Question | Decision | Picture |
| --- | --- | --- | --- |
| 1 | Frontend | Stay with Streamlit | [1](mockups/1-law-on-a-date.png) |
| 2 | Buttons on an article | Option B: History and Official text are buttons; Open in new tab, Copy address and PDF are links; no Local version button, the card shows the full text | [2](mockups/2-buttons.png) |
| 3 | Where a person starts | Option A: one question box; answers grouped as steps, law, documents | [3](mockups/3-entry.png) |
| 4 | How an answer looks | Option A: one page, steps, then law, then documents, long parts folded | [4](mockups/4-answer.png) |
| 5 | Changes between wordings | Changes inside the text, with a switch to side by side | [5](mockups/5-changes.png) |
| 6 | Where an admin approves | Option B: one To approve list for drafts and documents; law wordings can be opened there, not approved | [6](mockups/6-admin.png) |
| 7 | Menu | Option A: short menu | [7](mockups/7-menu.png) |
| 8 | Page rules | The rules below | |

Button rule (from decision 2): one filled button for the main action of a screen, outlined
buttons for frequent actions, links for rare ones, red text with a confirm step for delete.

Menu (decision 7): Ask (the home page), Procedures, Laws, Documents; for admins To approve,
Add a document, Failed tasks, Users; then Account. The counts and health of Home move to Ask
and To approve. Changes is reached from Laws and Documents.

## Page rules

| Topic | Rule |
| --- | --- |
| Order on a page | Title, then the form or main action, then results |
| Legal notice | One short grey line under the title, once per page |
| Warnings | A coloured box only when this result needs care, such as an uncertain wording |
| Dates the law does not reach | The law part says how far the texts go and offers that date. The app never changes the date by itself |
| Law names | A short name everywhere; full title and number in the details |
| Filters | A Filters button beside the list, active filters shown, one Clear filters button |
| Forms | Error at the field in plain words, typed text stays, an upload box empties after success |
| Delete and reject | Red text, then a confirm step. An approved document offers Delete, not Reject |
| No answer | Say what was searched; link the covered procedures and the laws |
| Saved answers | Each shows its question and says when a newer procedure revision exists |
| Health line | Bottom of the menu for admins; other users see it only when a model server is down |

Short names: Kodeks cywilny, Kodeks rodzinny i opiekuńczy, Kodeks pracy, ustawa o PIT,
ustawa o cudzoziemcach, ustawa o równym traktowaniu.

## Visual base

Apple's design guidance is used for principles only. Apple's fonts and symbols are
[licensed for Apple platforms only](https://www.developer.apple.com/fonts/). The app uses
Source Sans (SIL Open Font License) and Material Symbols (Apache 2.0), both shipped with
Streamlit, so no new files or outside requests.

Streamlit 1.69 is enough: theme settings, three button types, `:material/` icons, popovers and
`st.html` for the text comparison (every law text in it must be HTML-escaped). Limits: no
built-in danger button, no script in `st.html`, and little control over phone layout.

## Language

Labels must allow Polish text, often longer than English. Polish first; English and Ukrainian
later. The answer language is decided in a separate language decision record.

Draft Polish labels: Zapytaj (Ask), Ustawy (Laws), Do zatwierdzenia (To approve), Historia,
Tekst urzędowy (Sejm), Otwórz w nowej karcie, Kopiuj adres, Wyczyść filtry.

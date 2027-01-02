# Article details and sources on the page "Law on a date"

The card buttons described here were replaced; see `article-card-buttons`.

Status: approved.

## The problem

A reader sees an article but not which law it is, where it stands in that law, or where the
official text is. The one button opens raw data. The reader also cannot tell that only some
laws were searched.

## What the reader gets

Each article shows:

- the name of the law,
- its place in the law, for example Księga TRZECIA / Tytuł VI,
- the dates of this wording and the act that set it,
- a button **Local version**: a window with the stored text and these details,
- a button **Official source**: the official web page, with a PDF link beside it.

Above every result: "Searched only: (names of the laws). Other laws may apply."

## Where it comes from

```mermaid
flowchart TB
    sejm["Sejm API<br/>the official texts"]
    worker["Weekly job<br/>builds article versions"]
    db["PostgreSQL<br/>versions, law name, place, official text"]
    page["Page: Law on a date"]
    reader(("Reader"))

    sejm -->|texts and headings| worker
    worker -->|saves| db
    db -->|reads| page
    page --> reader
    reader -.->|opens Official source| sejm
```

The weekly job already reads the official texts. It now also keeps three things for each
wording: the law's name, the headings above the article, and the consolidated text that
prints this wording.

## Which official text the button opens

1. The newest consolidated text that prints this wording, dated inside its interval.
2. If none does (a recent change), the act that changed the article. The page says so.
3. If neither is known, the original act.

## Rules

- A missing law cannot be detected, so the page names the laws that have a text for the date.
- The result says which date it answers.
- An article that moved while its wording stayed the same shows both places.
- The result stays on the screen while the reader opens a window. It is kept for this
  browser session and this user only, and is not saved.
- Versions built before this change have no name or place. The page shows the law's ID
  until the job runs again, and offers no official text for them.

## Test cases

| Case | Expected |
| --- | --- |
| Article under headings | The headings, outermost first |
| Wording printed by a consolidated text | Official source opens that text |
| Wording newer than every consolidated text | Official source opens the amending act, and says so |
| Open the Local version | A window with the text and details; the result stays |
| Another user signs in on the same tab | No earlier result |
| Nothing found | The "Searched only" line is still shown |

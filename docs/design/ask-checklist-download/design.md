# Download the Ask checklist

## Goal
A reader takes a checklist away from the Ask page as a Markdown file, for example to print it.

## What the file holds
| | New checklist | Saved answer (history) |
|---|---|---|
| Date | the day it was asked | the day it was answered (UTC) |
| Title | the procedure title | the procedure slug and revision |
| Question, confidence | yes | yes |
| Steps with a source link | yes | yes (the stored citations) |
| "Verify with the office", "Last checked" | yes | yes, if the answer was saved with them |
| "Not legal advice" and "drafted by an AI" notices | yes | yes |

A refusal has no download.

## Choices
- A saved answer is exported as stored. The page does not mix it with the current procedure,
  which may have changed since.
- Markdown in the question, title or step text is escaped, so it cannot become a link or HTML.
  Only an `https` source becomes a link, as on the page.
- The download button does not rerun the page.
- No change to stored data, the agent or the database.

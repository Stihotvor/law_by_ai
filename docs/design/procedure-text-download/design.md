# Polish step text and download on Procedures

## Goal
A reader of the Procedures page sees the Polish text of a step and takes the procedure away as a
Markdown file.

## What changes
Only the page and the Markdown builder. No store, service, data or schema change. No new step
wording.

1. **Polish text.** Below the English text of a step the page shows `text_pl` with the label
   "Polish:", when the shown revision has it. A step without it looks as today.
2. **Download.** A "Download as Markdown" button under the steps of the selected procedure, for
   every signed-in user. The click does not rerun the page.

## What is "reviewed text"
The page reads `ProcedureService.get_procedure`, which returns the newest **approved** revision.
So `text_pl` is shown only after an admin approved it. A draft never reaches the reader view or
the file. The seed files hold no `text_pl`, and the drafts in `text-pl-draft/` are not loaded.

## What the file holds
The procedure title, slug and revision; the "not legal advice" and "drafted by an AI" notices;
for each step the English text, the Polish text if present, "Verify with the office",
"Last checked" and the source link. Aliases are left out: no user sees them.
All procedure text is escaped, and only an `https` source becomes a link (the rules of the Ask
download, which the builder shares). File name: `procedure-<slug>-r<revision>.md`.

## Calls
| Call | Output | Errors |
|---|---|---|
| `procedure_markdown(procedure: Procedure)` (new, pure) | `str` | none; the model already checked the fields |

## Tests
Unit: Polish shown or not shown; file content, escaping, non-https source; no button when the
procedure is missing or unreadable. Browser: upload and approve a version 2 procedure, see the
Polish text, download the file.

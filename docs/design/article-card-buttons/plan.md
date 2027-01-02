# Article card buttons

Task 2 of `docs/design/ui-design-book/tasks.md`: decision 2 with the verb labels of decision 9.
The card is the one of "Law on a date".

| Action | Kind | What it does |
| --- | --- | --- |
| Show history | Button | Opens the history window, as before |
| Open official text (Sejm) | Button, opens the Sejm | The act named in the caption under the card |
| Open in new tab | Blue link | The article on the asked day, by its address |
| Copy address | Blue link | Opens the window that shows that address with a copy icon |
| Open PDF | Blue link | The PDF of the same act |

- "Local version" and its window are removed: the card already shows the full text.
- A wording with no recorded act has no official text or PDF action, and the caption says why.
- The actions wrap onto a second line when the window is narrow.
- The page cannot write to the clipboard by itself (no script, design book), so "Copy address"
  takes two clicks: the link, then the copy icon.
- Search, Documents and the downloaded file keep their own links.

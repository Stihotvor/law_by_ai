# One question box (design book, task 6)

Design: `docs/design/ui-design-book/` (decisions 3 and 4, page rules). The Ask page takes one
question and answers in three groups on one page: steps, law, documents. Search and Law on a
date stay as they are; the menu task removes what the box replaces.

## Page

1. Title "What do you need to know?" (the menu still says Ask), one grey line (information,
   not advice), then the form: Question (4,000 characters), Date of the case (today in Warsaw), button "Find an answer".
2. **Steps to follow**: the procedure checklist as today. The first two steps show; "Show all N
   steps" shows the rest. The draft
   notice of the procedures is under the group heading. Ticks, download and delete as today.
3. **What the law says**: articles as they read on the date, each folded ("Art. 55 · short name"),
   opening to the article card of Law on a date.
   A wording that is unverified or needs review says so in its folded label. Six, then "Show more", then referred articles.
4. **Documents**: quotes of approved documents, each folded ("title · source"), with confidence, the weak match and
   partial search warnings, "Local version" and the official source.
5. Saved checklists, history and erase, unchanged.

## Contract

| Call | Input | Output | Errors, and what the page does |
| --- | --- | --- | --- |
| `BureaucracyAssistantAgent.answer` | question, not blank, up to 4,000 | `Checklist` or `NoReliableAnswer` | any: fixed "assistant is not available" in the steps group; the other groups still run |
| `law_version_store().known_until()`, `.loaded()`, `.laws(on)` | date | date or none; `(key, title, until)`; `(key, title)` covering `on` | any: fixed text in the law group |
| `answer_on_date(search, None, question, on, "pl")` | question up to 4,000 (`MAX_QUERY_CHARS`), date with at least one covering law | `DatedAnswer` with no written text | any: fixed text in the law group |
| `get_answer_service().evaluate(question, limit=10)` | question up to 4,000 | `CitedAnswer` | `ValueError`, `SearchUnavailableError`, any: fixed text in the documents group |
| `search_reader().documents(ids, DocumentFilters(status="approved"))` | ids of the kept quotes | readable approved documents | any: no quotes shown, fixed text. A quote whose document is gone or has a new `last_updated` is dropped |
| `AnswerStore.save` | one result per question | row | unchanged |

- One submit counts **once** against the Ask quota; over it, nothing runs. "Show the law on X"
  searches again and counts once.
- The written law text (`LAW_ANSWERS_WRITTEN`) is not used on this page: the design shows articles
  only. The question goes to no LLM except the existing tie break of the procedures.
- **Dates**: the date box accepts today and later days. When no loaded law covers the date, the law
  group says how far each law goes and offers two buttons: the newest date any loaded law reaches
  (laws left out are named) and the latest date every loaded law reaches (one button when the two
  are equal, owner decision pending). A date before every text says there is no wording. The date
  never changes by itself; a button searches only the law group again for the stored question and
  saves nothing. The case date stays: the law group then says which day its law is shown for and
  keeps the other offer. "All laws" is written only when every loaded law covers that day. The
  kept question shows above the groups, and each submit forgets the old answer. Steps and
  documents are not dated; a grey line says so when the date is not today.
- A failure to build the agent or a search client shows its fixed text in its own group only.
- **History** keeps one result, as today's columns allow: the checklist when there is one, else the
  document quotes, else a refusal. A refusal is kept only when no part failed and no article was
  found; a date that no law covers is not a failure. Articles are not saved (Law on a date saves
  nothing today).
- The three results stay in the session for their user, so a tick or a dialog does not run the
  searches again. Each run drops a document quote whose document is no longer readable and
  approved.
- Article links ("Open in new tab", "Copy address") point at the Law on a date page.
- Titles in folded labels are escaped (`plain`), because a label reads Markdown.

## Code

- `ui/components/law_card.py`: the article card, its dialogs and scope lines, moved from
  `views/law.py` without change.
- `ui/components/document_hit.py`: one document hit, moved from `views/search.py`.
- `ui/components/answer_groups.py`: the law and document groups of the Ask page.
- `views/ask.py`: the form, the steps group, save, history.

## Tests

Unit (AppTest) for the three groups, the date rule, folding, the save rule, the quota and each
failure; existing law and search page tests must pass unchanged after the move. Browser: one
question shows the three groups; the existing Ask browser tests updated.

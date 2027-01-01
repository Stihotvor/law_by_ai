# Help the reader after Ask refuses

## Need
Ask refuses a question that no approved procedure covers. The reader sees only "Ask the
relevant office" and does not learn what Ask can answer or where else to look.

## Decision
- Under a live refusal, after the notice, the page shows **Ask covers these procedures:** and the
  title of each approved procedure that has an alias (`ProcedureService.list_procedures`, shown with
  `st.text`). Ask never matches a procedure without one, so it is not listed.
- It then links to **Search** and **Law on a date** (`st.page_link`). The question is not carried
  over: it never goes into a page address.
- It shows no citation, source link or score for the refused question.
- With no such procedure it says so. If the list cannot be read, it says so, the links still show
  and the refusal is still saved: a failure here never stops the page. The log holds the class
  name only.
- A refused entry in the history stays as it is, so the list is not repeated per entry.
- The refusal itself, the stored answer and the agent do not change.

## Tests
`tests/unit/ui/test_ask_page.py` for the list, the links, the empty and failed list, and no list
after an answer. `tests/e2e/test_ask_matching.py` checks it in the browser.

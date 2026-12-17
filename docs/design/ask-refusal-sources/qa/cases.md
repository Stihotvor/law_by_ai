# QA cases: Ask page refusal shows no sources

### QA-001 Live off-topic refusal shows text, hint and notice
- Covers: Success Metrics (live refusal), Edge Case off-topic question
- Type: functional
- Given the agent returns a refusal for the question "What is the best pizza in Warsaw?" with 2 closest sources "Closest one" and "Closest two"
- When the user submits the question on the Ask page
- Then the page shows "No reliable answer.", the line "No source matches this question. Try other words, or ask the office." and the not-legal-advice notice

### QA-002 Live refusal shows no quote and no link
- Covers: Success Metrics (live refusal), Edge Case off-topic question
- Type: functional
- Given the agent returns a refusal for "What is the best pizza in Warsaw?" with 3 closest sources, each with a quote and a source link
- When the user submits the question
- Then 0 quotes and 0 source links show on the page

### QA-003 Live refusal still saves closest sources
- Covers: Technical Constraints (stored data unchanged)
- Type: functional
- Given the agent returns a refusal with the closest sources "Closest one" and "Closest two"
- When the user submits the question
- Then exactly 1 row is saved and it holds both closest sources

### QA-004 Live refusal with zero closest sources
- Covers: Edge Case refusal with zero closest sources
- Type: edge
- Given the agent returns a refusal with 0 closest sources
- When the user submits the question "Hello?"
- Then the page shows the refusal text, the hint line and the notice, and no quote or link

### QA-005 History refusal with a stored citation hides it
- Covers: Success Metrics (history refusal), Failure Mode stored refusal with citations
- Type: failure
- Given a stored refusal entry for "Can I fly to Mars?" that holds 1 citation with quote "Art. 5 text" and a link
- When the page shows the history and the user opens the entry
- Then the entry shows the label "No reliable answer", the question, the hint line and the stored notice, and the quote "Art. 5 text" and the link do not show

### QA-006 History refusal shows its stored notice
- Covers: Failure Mode stored refusal with a notice
- Type: functional
- Given a stored refusal entry with the stored notice "Stored notice text. Not legal advice."
- When the user opens the entry in history
- Then the text "Stored notice text. Not legal advice." shows as plain text

### QA-007 Live answer screen unchanged
- Covers: Edge Case answer screen does not change, Success Metrics (existing tests)
- Type: functional
- Given the agent returns a checklist answer with 2 steps, confidence 0.82 and 2 citations
- When the user submits "How do I get a PESEL?"
- Then the confidence, both steps and both citations with quote and link show, and the hint line does not show

### QA-008 History answer entry unchanged
- Covers: Edge Case answer history entries do not change
- Type: functional
- Given a stored answer entry with confidence 0.82 and 2 citations
- When the user opens the entry in history
- Then the confidence and both citations show, and the hint line does not show

### QA-009 Markup in a refused question shows as plain text
- Covers: Edge Case markup in the question
- Type: security
- Given the agent returns a refusal and the question is "<b>bold</b> **x** [link](http://evil.example)"
- When the user submits the question and later opens the history entry
- Then the question shows literally as typed in both views, with no bold text and no clickable link

### QA-010 Repeated refusal submission
- Covers: Failure Mode no new error path
- Type: failure
- Given the agent returns a refusal with 2 closest sources
- When the user submits the same off-topic question twice
- Then each submit shows the refusal text, the hint line and the notice once, with no error message and no source link

### QA-011 Empty question
- Covers: Failure Mode no new error path
- Type: failure
- Given the Ask page is open and the question field is empty
- When the user submits it
- Then the page shows no new error and no source link, and no refusal row is saved with sources displayed

### QA-012 History with refusal and answer entries together
- Covers: Success Metrics (existing tests pass)
- Type: edge
- Given a history with 1 refusal entry with 1 citation and 1 answer entry with 1 citation
- When the page shows the history and the user opens both entries
- Then the answer entry shows its 1 citation link and the refusal entry shows 0 links

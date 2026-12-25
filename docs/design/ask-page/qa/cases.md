# QA cases: Ask page with cited answers

## PR 1: agent and caps

### QA-001 PESEL seed question gives a checklist
- Covers: Success Metrics (3 of 3 seeds map), PR 1
- Type: functional
- Given the 3 seed procedures are imported and the user asks "How do I get a PESEL as a non-EU citizen?"
- When the assistant answers
- Then it returns a checklist with confidence at least 0.5, one citation per step, and 0 model calls

### QA-002 Residence card seed question gives a checklist
- Covers: Success Metrics (3 of 3 seeds score at least 0.5)
- Type: functional
- Given the 3 seeds are imported and the question is "How do I get a residence card?"
- When the assistant answers
- Then the checklist confidence is at least 0.5 with no near tie and 0 model calls

### QA-003 Tax ID seed question gives a checklist
- Covers: Success Metrics (3 of 3 seeds score at least 0.5)
- Type: functional
- Given the 3 seeds are imported and the question is "How do I get a NIP?"
- When the assistant answers
- Then the checklist confidence is at least 0.5 with no near tie and 0 model calls

### QA-004 All 3 seed answers pass answer validation
- Covers: Success Metrics (0 ValueError for 3 of 3)
- Type: functional
- Given the 3 checklists from QA-001 to QA-003
- When each answer is validated against its question
- Then 0 of 3 validations raise a ValueError

### QA-005 Checklist confidence equals the candidate score
- Covers: PR 1 (Checklist keeps its Answer)
- Type: functional
- Given the PESEL question returns a checklist for the `pesel` procedure with a candidate score of 0.674
- When the checklist is read
- Then the answer confidence equals 0.674 and the citation document ids equal the step keys in order

### QA-006 Near tie with missing model setting
- Covers: Failure Modes (BureaucracyAssistantError), Edge Cases (near tie)
- Type: failure
- Given "How do I get a PESEL number?" (`pesel` 0.674, `tax-id` 0.660) and no model configured
- When the assistant answers
- Then it raises the assistant error, not a raw configuration error

### QA-007 Import accepts exactly 100 steps
- Covers: Success Metrics (6 boundary tests)
- Type: edge
- Given a procedure file with 100 steps of 10 characters each
- When an admin imports it
- Then the import succeeds

### QA-008 Import refuses 101 steps
- Covers: Success Metrics (6 boundary tests)
- Type: edge
- Given a procedure file with 101 steps of 10 characters each
- When an admin imports it
- Then the import fails with a validation error that names the source, and nothing is stored

### QA-009 Import accepts a step text of 4000 characters
- Covers: Success Metrics (6 boundary tests)
- Type: edge
- Given a procedure with one step whose text has 4000 characters
- When an admin imports it
- Then the import succeeds

### QA-010 Import refuses a step text of 4001 characters
- Covers: Success Metrics (6 boundary tests)
- Type: edge
- Given a procedure with one step whose text has 4001 characters
- When an admin imports it
- Then the import fails with a validation error that names the step key, and nothing is stored

### QA-011 Import accepts a step key of 64 characters
- Covers: Success Metrics (6 boundary tests)
- Type: edge
- Given a procedure with one step key of 64 characters
- When an admin imports it
- Then the import succeeds

### QA-012 Import refuses a step key of 65 characters
- Covers: Success Metrics (6 boundary tests)
- Type: edge
- Given a procedure with one step key of 65 characters
- When an admin imports it
- Then the import fails with a validation error and nothing is stored

### QA-013 Stored rows over a cap still read
- Covers: Technical Constraints (reads stay tolerant)
- Type: edge
- Given a stored procedure row with a step text of 4001 characters
- When a caller reads the procedure
- Then the read succeeds with no error

### QA-014 Import refuses a file over 256 KiB
- Covers: Technical Constraints (MAX_YAML_BYTES)
- Type: failure
- Given a procedure file of 262145 bytes
- When an admin imports it
- Then the import fails before any step check

### QA-015 Seed step URLs pass the citation URL check
- Covers: Edge Cases (step URL dropped by decide)
- Type: functional
- Given the 3 seed procedures
- When every step URL goes through the citation URL check
- Then 0 URLs are dropped

### QA-016 Step URL with a private host makes the agent refuse
- Covers: Edge Cases (step URL dropped by decide)
- Type: edge
- Given an imported procedure with a step URL "https://10.0.0.5/form" and a matching question
- When the assistant answers
- Then it refuses the whole procedure with a no reliable answer result

### QA-017 Non-admin import is refused
- Covers: Technical Constraints (writes need the admin principal)
- Type: security
- Given a caller with the `user` role
- When the caller imports a valid procedure
- Then the import is refused and nothing is stored

## PR 2: store accessor and citation component

### QA-018 Answer store accessor saves and lists
- Covers: PR 2 (answer_store accessor)
- Type: functional
- Given the real database, tenant "tenant-a" in context and user id "u-1"
- When an answer is saved and then listed for "u-1" with limit 20
- Then the list holds that one answer

### QA-019 Accessor with no engine fails
- Covers: PR 2 (answer_store accessor)
- Type: failure
- Given a store whose engine is missing
- When the caller asks for the answer store
- Then a RuntimeError is raised

### QA-020 https source shows as a link
- Covers: Edge Cases (non-https source)
- Type: functional
- Given a citation with source "https://www.gov.pl/web/gov/pesel"
- When the component shows it
- Then the user sees a link to that address

### QA-021 http source shows as plain text
- Covers: Edge Cases (non-https source)
- Type: edge
- Given a citation with source "http://example.pl/form"
- When the component shows it
- Then the address shows as plain text with no link

### QA-022 javascript source shows as plain text
- Covers: Edge Cases (non-https source)
- Type: security
- Given a citation with source "javascript:alert(1)"
- When the component shows it
- Then the value shows as plain text with no link

### QA-023 Markup in quote and law shows as text
- Covers: Edge Cases (markdown or HTML)
- Type: security
- Given a citation with quote "**bold** <script>x</script>" and law "[a](http://b)"
- When the component shows it
- Then the user sees the raw characters and nothing renders as bold, script or link

### QA-024 Procedures page keeps its notice and links
- Covers: PR 2 (shared notice)
- Type: functional
- Given the Procedures page with one seed procedure
- When a user opens it
- Then the draft notice and the https source links show as before

## PR 3: Ask page

### QA-025 Clear question shows a checklist
- Covers: Business Goals, Success Metrics (6 core cases: answer)
- Type: functional
- Given a signed-in `user` with a tenant and the question "How do I get a PESEL as a non-EU citizen?"
- When the user submits
- Then the page shows the title, one confidence score, per step the text, a source link and "Verify with the office:", and the not-legal-advice notice

### QA-026 Clear question answers in under 2 seconds
- Covers: Success Metrics (under 2 seconds, 0 model calls)
- Type: performance
- Given the Docker stack with 3 seeds and "How do I get a residence card?"
- When the user submits
- Then the checklist shows in under 2 seconds and the model receives 0 calls

### QA-027 Answer is saved with one citation per step
- Covers: Business Goals (saved per tenant)
- Type: functional
- Given the PESEL checklist with 5 steps
- When the page shows it
- Then one answer row for the user holds 5 citations

### QA-028 Advice question shows refusal and saves a row
- Covers: Edge Cases (advice question), Success Metrics (refusal case)
- Type: functional
- Given the question "should I sue my employer"
- When the user submits
- Then the page shows "No reliable answer." and the notice, and one `no_reliable_answer` row with the question text and 0 citations is saved

### QA-029 Low score shows refusal with up to 3 sources
- Covers: Edge Cases (no procedure reaches min_confidence)
- Type: edge
- Given the question "How do I register a dog in Gdansk?" scoring below 0.5 for all seeds
- When the user submits
- Then the page shows the refusal, at most 3 closest sources and the notice, and saves one `no_reliable_answer` row

### QA-030 Blank question of spaces
- Covers: Edge Cases (blank question)
- Type: edge
- Given the question is 5 spaces
- When the user submits
- Then the page shows "Enter a question.", the agent and LLM client are not built, nothing is saved, and the history still shows

### QA-031 Empty question
- Covers: Edge Cases (blank question)
- Type: edge
- Given an empty question
- When the user submits
- Then the page shows "Enter a question." and nothing is saved

### QA-032 Plain rerun builds no LLM client
- Covers: Edge Cases (plain rerun)
- Type: functional
- Given a user with 3 saved answers
- When the page loads with no submit
- Then the history shows 3 entries and no LLM client is built

### QA-033 Question of 4001 characters
- Covers: Edge Cases (too long), Failure Modes (QuestionTooLongError)
- Type: edge
- Given a question of 4001 characters
- When the user submits
- Then the page shows "The question is too long." and saves nothing

### QA-034 Question of 4000 characters
- Covers: Edge Cases (exactly 4000)
- Type: edge
- Given a question of 4000 characters
- When the user submits
- Then the agent runs and one answer row is saved

### QA-035 Near tie with no model
- Covers: Edge Cases (near tie), Business Goals
- Type: failure
- Given "How do I get a PESEL number?" and no reachable model at the default model address
- When the user submits
- Then the page shows "The assistant is not available. Try again later." and saves nothing

### QA-036 Near tie with a working model
- Covers: Edge Cases (near tie)
- Type: functional
- Given the same question and a model that picks `pesel`
- When the user submits
- Then the page shows the PESEL checklist

### QA-037 Model call fails
- Covers: Failure Modes (BureaucracyAssistantError)
- Type: failure
- Given a near tie question and a model that returns HTTP 500
- When the user submits
- Then the page shows "The assistant is not available. Try again later." with no raw error text

### QA-038 Unexpected agent error
- Covers: Failure Modes (any other Exception)
- Type: failure
- Given the agent raises a RuntimeError with text "secret-db-host:5432"
- When the user submits
- Then the page shows "The assistant is not available. Try again later." and "secret-db-host" shows nowhere on the page

### QA-039 Wiring failure on submit
- Covers: Failure Modes (wiring failure)
- Type: failure
- Given building the agent raises SchemaNotAtHeadError
- When the user submits "How do I get a NIP?"
- Then the page shows "Procedures cannot be read now."

### QA-040 Wiring failure on plain rerun
- Covers: Failure Modes (wiring failure on rerun)
- Type: failure
- Given building the answer store raises an SQLAlchemyError
- When the page loads with no submit
- Then the page shows "Procedures cannot be read now." with no stack trace

### QA-041 Save fails, checklist stays
- Covers: Failure Modes (AnswerStoreError on save)
- Type: failure
- Given the store raises AnswerStoreError on save
- When the user submits a clear question
- Then the checklist shows, followed by "History not saved."

### QA-042 Save raises ValueError
- Covers: Failure Modes (ValueError on save)
- Type: failure
- Given the store raises ValueError on save
- When the user submits a clear question
- Then the checklist shows and "History not saved." shows

### QA-043 History read fails
- Covers: Failure Modes (list_for_user error)
- Type: failure
- Given the store raises AnswerStoreError on list
- When the user submits a clear question
- Then the page shows "History cannot be read now." and the checklist and form still work

### QA-044 No tenant
- Covers: Edge Cases (no tenant), Failure Modes (no tenant)
- Type: security
- Given a signed-in user with no tenant in context
- When the user opens Ask
- Then the shared no-access view shows, with no "No answers yet.", no form and no history

### QA-045 Save with no principal
- Covers: Failure Modes (PrincipalRequiredError)
- Type: failure
- Given the store raises PrincipalRequiredError on save
- When the user submits a clear question
- Then the shared no-access view shows

### QA-046 No history
- Covers: Edge Cases (0 answers)
- Type: edge
- Given a user with 0 saved answers
- When the user opens Ask
- Then the page shows "No answers yet."

### QA-047 History shows the newest 20
- Covers: Edge Cases (more than 20), Success Metrics (limit 20)
- Type: functional
- Given a user with 25 saved answers
- When the user opens Ask
- Then the history lists 20 entries, newest first, and the list query used limit 20

### QA-048 History is per user
- Covers: Business Goals (listed per user)
- Type: security
- Given users "u-1" and "u-2" in tenant "tenant-a", each with 2 answers
- When "u-1" opens Ask
- Then the history shows only the 2 answers of "u-1"

### QA-049 History is per tenant
- Covers: Business Goals (saved per tenant)
- Type: security
- Given user id "u-1" has an answer in "tenant-a" and none in "tenant-b"
- When "u-1" opens Ask in "tenant-b"
- Then the history shows "No answers yet."

### QA-050 Double submit saves two rows
- Covers: Edge Cases (double submit)
- Type: edge
- Given the PESEL question
- When the user submits it twice
- Then 2 answer rows exist

### QA-051 History entry content
- Covers: Non-goals (lossy history)
- Type: functional
- Given a saved checklist answer
- When the history shows it
- Then the entry shows the time, the question, the kind, the confidence and the citations with step text, and shows no title or office note

### QA-052 Markup in question shows as text
- Covers: Edge Cases (markdown or HTML)
- Type: security
- Given the question "<b>PESEL</b> [x](http://evil) how?"
- When the user submits and the history later shows it
- Then the question shows as raw characters in the result and in the history, and no label holds user text

### QA-053 No raw error data in any message
- Covers: Failure Modes (no raw text)
- Type: security
- Given the LLM key "sk-test-123" and base URL "http://llm.internal:11434/v1" with the model failing
- When the user submits a near tie question
- Then neither the key nor the URL shows on the page or in the log

### QA-054 Log holds no question text
- Covers: Failure Modes (log class name only)
- Type: security
- Given the agent raises an error for the question "How do I get a NIP?"
- When the user submits
- Then the log line holds the error class name and not the question text

### QA-055 Navigation for user and admin
- Covers: Scope (navigation entry)
- Type: functional
- Given a `user` and an `admin` signed in
- When each opens the menu
- Then both see "Ask" after "Procedures"

### QA-056 Unknown role
- Covers: Scope (navigation by role)
- Type: security
- Given a user with an unknown role
- When the user opens the Ask address
- Then the no-access view shows, never the form or history

### QA-057 Integration flow with real store and mocked model transport
- Covers: Success Metrics (1 integration test)
- Type: functional
- Given the real database, 3 imported seeds, tenant "tenant-a", and a model transport that counts calls
- When the PESEL seed question and then "should I sue my employer" are asked
- Then one answer row has one citation per step, one `no_reliable_answer` row exists, the model count is 0, and the list returns both newest first

### QA-058 End-to-end browser run
- Covers: Success Metrics (e2e passes after PR 2 and PR 3)
- Type: functional
- Given the e2e stack with seeds and a signed-in `user`
- When the user opens Ask and submits "How do I get a PESEL as a non-EU citizen?"
- Then the page shows a source link, the confidence and the notice

### QA-059 Draft notice shows on every result
- Covers: Business Goals (notice), Open for the owner (draft notice)
- Type: functional
- Given OPEN: the seeds wait for the owner review, so the shared draft notice stays
- When a checklist and then a refusal show
- Then both show the not-legal-advice notice and the shared draft notice

### QA-060 Mutation gate for PR 1 code
- Covers: Success Metrics (mutation score)
- Type: performance
- Given the PR 1 code in the mutation scope
- When the mutation run finishes
- Then the score meets the gate in CONTRIBUTING.md (OPEN: the numeric threshold is not in the requirements)

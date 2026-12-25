# QA cases: procedure upload page

### QA-001 Admin uploads a new valid procedure
- Covers: T4, Success Metrics (AppTest valid upload), edge: first upload of a slug
- Type: functional
- Given an admin is signed in and no procedure with slug "pesel" exists, and file "pesel.yaml" holds a valid procedure with 3 steps
- When the admin uploads "pesel.yaml" and clicks the save button
- Then the page shows slug "pesel", revision 1 and the text "new revision"

### QA-002 Identical re-upload is unchanged
- Covers: edge: re-upload of identical content, Success Metrics (unchanged)
- Type: edge
- Given "pesel" is stored at revision 1 from "pesel.yaml"
- When the admin uploads the same "pesel.yaml" again and saves
- Then the page shows revision 1 and the text "unchanged", and the history still lists 1 row

### QA-003 Changed content creates revision 2
- Covers: T6, Success Metrics (integration test)
- Type: functional
- Given "pesel" is stored at revision 1 and the admin edits the text of one step in "pesel.yaml"
- When the admin uploads the edited file and saves
- Then the page shows revision 2 and "new revision"

### QA-004 History lists two rows newest first
- Covers: T1, T6, Success Metrics (list_revisions 2 rows)
- Type: functional
- Given "pesel" has revisions 1 (admin "anna") and 2 (admin "boris")
- When the admin views the history of "pesel"
- Then 2 rows show, revision 2 first, each with actor name and a time with a time zone, and no file content

### QA-005 History for unknown slug is empty
- Covers: Success Metrics (0 rows for unknown slug)
- Type: edge
- Given no procedure has slug "no-such-slug"
- When the admin requests the history of "no-such-slug"
- Then 0 rows return and no error shows

### QA-006 History is capped at 100 rows
- Covers: Success Metrics (at most 100 rows)
- Type: performance
- Given "tax-id" has 120 stored revisions
- When the admin views its history
- Then exactly 100 rows show, newest first, with revision 120 on top and revision 21 last

### QA-007 History for exactly 100 and 101 revisions
- Covers: Success Metrics (100 cap), boundary
- Type: edge
- Given "a-100" has 100 revisions and "a-101" has 101 revisions
- When the admin views both histories
- Then "a-100" shows 100 rows ending at revision 1 and "a-101" shows 100 rows ending at revision 2

### QA-008 Procedure with no revision rows
- Covers: edge: procedure with no revision rows
- Type: edge
- Given a procedure "orphan" exists after a manual database edit removed all its revision rows
- When the admin views its history
- Then an empty list shows and the page does not crash

### QA-009 Malformed slug in history lookup
- Covers: T2 (bad slug gives empty list)
- Type: failure
- Given the admin is signed in
- When the admin requests the history for slug "../Bad Slug!"
- Then an empty list returns and the store is not queried

### QA-010 History is admin-only
- Covers: T2 (admin check first), Technical Constraints
- Type: security
- Given a caller with no admin principal
- When the caller requests the history of "pesel"
- Then a sign-in or admin error returns and no rows are shown

### QA-011 Non-admin opens the page
- Covers: edge: non-admin opens the page URL, Success Metrics (non-admin blocked)
- Type: security
- Given a signed-in user with role "user"
- When the user opens the procedures page URL
- Then the page shows "Admin role required." and no import or history call happens (0 calls)

### QA-012 Non-admin has no menu entry
- Covers: Technical Constraints (registered for admins only)
- Type: security
- Given a signed-in user with role "user"
- When the user looks at the page navigation
- Then no procedures entry shows, while an admin sees it

### QA-013 Anonymous visitor
- Covers: Technical Constraints (require_admin first)
- Type: security
- Given no user is signed in
- When the visitor opens the procedures page URL
- Then the login form shows and nothing is stored

### QA-014 Empty file
- Covers: edge: empty file
- Type: edge
- Given a file "empty.yaml" of 0 bytes
- When the admin uploads and saves it
- Then a procedure-level error says the top level must be a mapping, and nothing is stored

### QA-015 Non-UTF-8 file
- Covers: edge: non-UTF-8 bytes, Success Metrics (non-UTF-8 rejected)
- Type: edge
- Given "latin.yaml" holds the bytes 0xFF 0xFE 0x80 0x81
- When the admin uploads and saves it
- Then a procedure-level error says the file is not valid UTF-8, with no file content in the text, and nothing is stored

### QA-016 Binary file named yaml
- Covers: edge: binary file
- Type: edge
- Given "image.yaml" holds a 2 KiB PNG image
- When the admin uploads and saves it
- Then a procedure-level error shows, no stack trace shows, and nothing is stored

### QA-017 JSON content in a yaml file
- Covers: edge: file named .yaml holding JSON or garbage
- Type: edge
- Given "data.yaml" holds the text `["a","b"]`
- When the admin uploads and saves it
- Then a procedure-level error says the top level must be a mapping, with no step key

### QA-018 Garbage text in a yaml file
- Covers: edge: garbage
- Type: edge
- Given "junk.yaml" holds the text `{{{ ::: ]]`
- When the admin uploads and saves it
- Then a procedure-level error shows and no raw file text shows

### QA-019 File over 256 KiB
- Covers: edge: file over 256 KiB, Success Metrics (rejected before parse)
- Type: edge
- Given "big.yaml" is 262145 bytes (256 KiB plus 1 byte)
- When the admin uploads and saves it
- Then an error says the file is too large, the parser is not run, and nothing is stored

### QA-020 File of exactly 256 KiB
- Covers: edge: size boundary
- Type: edge
- Given "limit.yaml" is a valid procedure of exactly 262144 bytes
- When the admin uploads and saves it
- Then the file is accepted and the result shows a revision

### QA-021 File over 1 MB upload limit
- Covers: Decision (maxUploadSize 1)
- Type: security
- Given "huge.yaml" is 2 MB
- When the admin tries to upload it
- Then the upload widget refuses it with a size message and no import happens

### QA-022 Upload limit configured
- Covers: T5
- Type: functional
- Given the repository config file for Streamlit
- When the server setting for maximum upload size is read
- Then it equals 1 (MB), and the runtime Docker image holds that config file in the app directory

### QA-023 Wrong extension is not trusted
- Covers: Technical Constraints (type filter is not a control)
- Type: security
- Given "notes.txt" holds a valid procedure YAML and "evil.yaml" holds 300 KiB of text
- When the admin submits each file
- Then "notes.txt" is judged by its content, and "evil.yaml" is rejected for size

### QA-024 Malformed YAML gives procedure-level error
- Covers: edge: malformed YAML, Failure Mode: validation error
- Type: failure
- Given "bad.yaml" has an unclosed bracket on line 4
- When the admin uploads and saves it
- Then a procedure-level error shows with no step key, nothing is stored, and the page accepts a new upload

### QA-025 Duplicate keys
- Covers: edge: duplicate keys
- Type: edge
- Given "dup.yaml" has the key "title" twice
- When the admin uploads and saves it
- Then a procedure-level error shows and nothing is stored

### QA-026 Non-mapping root
- Covers: edge: non-mapping root
- Type: edge
- Given "list.yaml" has a list at its top level
- When the admin uploads and saves it
- Then a procedure-level error shows with no step key

### QA-027 Schema error in a named step
- Covers: edge: schema error in step N, Success Metrics (error by step key)
- Type: failure
- Given "pesel.yaml" has step key "apply-online" with its required "text" field missing
- When the admin uploads and saves it
- Then the error shows under step "apply-online" and nothing is stored

### QA-028 Schema error in a step with a bad key
- Covers: edge: step key bad, shown as steps[i]
- Type: edge
- Given the second step of "pesel.yaml" has the key "Bad Key!"
- When the admin uploads and saves it
- Then the error names "steps[1]" and nothing is stored

### QA-029 Future last_checked date
- Covers: edge: future last_checked
- Type: edge
- Given a step has last_checked 2099-01-01 (today is 2026-12-01)
- When the admin uploads and saves it
- Then a validation error names that step and nothing is stored

### QA-030 Non-https source URL
- Covers: edge: non-https source_url
- Type: security
- Given a step has source_url "http://example.gov.pl/page"
- When the admin uploads and saves it
- Then a validation error names that step and nothing is stored

### QA-031 Error text never repeats content
- Covers: edge: error text no content, Failure Mode: user never sees file content
- Type: security
- Given a file with a step field holding the text "SECRET-PESEL-90010112345" in a wrong type
- When the admin uploads and saves it
- Then the shown error does not contain "SECRET-PESEL-90010112345" and the raw file is not displayed

### QA-032 Long or hostile file name
- Covers: Decision (file name is user-controlled; the page never shows it)
- Type: security
- Given a bad file named with 200 characters plus "**[x](javascript:alert(1))**.yaml"
- When the admin uploads and saves it
- Then the file name never appears in any error text, so no link or bold rendering from the name is possible (page test: tests/unit/ui/test_procedures_page.py test_step_error_shows_key_and_reason_as_plain_text)

### QA-033 Store error shows generic message
- Covers: Failure Mode: ProcedureStoreError, Success Metrics (store error message)
- Type: failure
- Given the database is stopped
- When the admin uploads a valid file and saves
- Then a short generic message shows with no SQL, no host and no file content, and the admin can click save again

### QA-034 Retry after store recovery
- Covers: Failure Mode: retry
- Type: failure
- Given QA-033 happened and the database starts again
- When the admin saves the same file again
- Then the result shows revision 1 and "new revision"

### QA-035 Lock timeout
- Covers: Failure Mode: lock timeout 5 s
- Type: failure
- Given another session holds the lock on slug "pesel" for more than 5 seconds
- When the admin uploads "pesel.yaml" and saves
- Then within about 5 seconds the generic store message shows and no revision is added

### QA-036 Schema not at head or bad pool setting
- Covers: Decision (wiring errors map to generic message)
- Type: failure
- Given the database schema is behind the latest migration
- When the admin opens the page and saves a file
- Then the same generic store message shows, with no class name or SQL on screen

### QA-037 Session lost during save
- Covers: Failure Mode: PrincipalRequiredError, Success Metrics
- Type: failure
- Given the admin session expired after the page loaded
- When the admin clicks save
- Then a sign-in message shows, the page stops, and nothing is stored

### QA-038 History failure after a good save
- Covers: Decision (history read fails after save)
- Type: failure
- Given the save succeeds and the history read then fails
- When the admin saves a valid file
- Then the page shows the result (slug and revision) plus a history error message

### QA-039 Two admins upload the same slug at once
- Covers: edge: concurrent upload
- Type: edge
- Given admins "anna" and "boris" hold different valid files for slug "pesel" (none stored)
- When both click save within the same second
- Then both pages show a result, one shows revision 1 and the other revision 2, and the history has 2 rows

### QA-040 Two admins upload identical content at once
- Covers: edge: concurrent upload
- Type: edge
- Given "anna" and "boris" hold the same valid file (none stored)
- When both click save at the same time
- Then one shows revision 1 "new revision", the other shows revision 1 "unchanged", and the history has 1 row

### QA-041 Failed upload leaves older revisions intact
- Covers: Failure Mode: append-only, must survive
- Type: failure
- Given "pesel" is at revision 2
- When the admin uploads an invalid file for "pesel" and then views the history
- Then revisions 1 and 2 still show unchanged and no revision 3 exists

### QA-042 Undo a wrong upload
- Covers: Failure Mode: undo by uploading old YAML
- Type: functional
- Given "pesel" has revision 1 (file A) and revision 2 (file B, wrong)
- When the admin uploads file A again
- Then the result shows revision 3 "new revision" and revisions 1 and 2 stay in the history

### QA-043 Repeated clicks on save
- Covers: negative: repeated action
- Type: edge
- Given a valid file is selected and not yet stored
- When the admin clicks save 3 times in a row
- Then 1 revision is stored and later results show "unchanged"

### QA-044 Save with no file chosen
- Covers: negative: missing data
- Type: failure
- Given the admin opened the page and chose no file
- When the admin clicks save
- Then the page asks to choose a file, and nothing is stored

### QA-045 No stack trace on any failure
- Covers: Failure Mode: no stack trace, SQL, content or path
- Type: security
- Given the failures from QA-015, QA-019, QA-033 and QA-037
- When the admin reads each page result
- Then none shows a stack trace, SQL text, file content or a server path

### QA-046 Upload time for a 256 KiB file
- Covers: Success Metrics (under 2 seconds)
- Type: performance
- Given a valid file of 262144 bytes on the dev stack
- When the admin uploads and saves it
- Then the result shows in under 2 seconds (one manual measure)

### QA-047 Page works on a small host
- Covers: Technical Constraints (4-6 GB RAM, no new dependency)
- Type: performance
- Given the app runs with a 4 GB memory limit
- When the admin uploads the 256 KiB file 10 times in a row
- Then every upload completes and memory use stays within the limit

### QA-048 Database role cannot change old revisions
- Covers: Failure Mode: append-only
- Type: security
- Given the app database role and a stored revision of "pesel"
- When the app role tries to update or delete that revision row
- Then the database refuses the change

### QA-049 History limit outside range
- Covers: T1 (limit 0 and 101 raise ValueError)
- Type: failure
- Given the revision query is called directly with limit 0, then with limit 101
- When each call runs
- Then each raises a value error and no query runs

### QA-050 Docs page builds
- Covers: T6 (docs page)
- Type: functional
- Given the docs page for the procedures page is in the docs menu
- When the strict docs build runs
- Then it passes with 0 warnings

### QA-051 Procedures page needs no tenant
- Covers: Technical Constraints (shared data)
- Type: functional
- Given an admin with no tenant and another admin of tenant "acme"
- When each uploads a valid file and reads the history
- Then both see the same shared procedure and the same history

### QA-052 Store rebuilt after close
- Covers: Decision (staleness), T3
- Type: edge
- Given the store was closed after the page rendered once
- When the admin saves a valid file on the next rerun
- Then the save works on a fresh connection with no dead-engine error

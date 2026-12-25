# QA cases: procedures reader page and init seed

### QA-001 Fresh stack seeds 3 procedures
- Covers: R1, M1, C1
- Type: functional
- Given a new stack with an empty procedure table and the 3 seed files (PESEL, residence card, tax ID)
- When the init program runs to the end
- Then the procedure table holds exactly 3 rows, the revision table holds exactly 3 rows, and the log shows `step=procedures result=created`

### QA-002 Second init run changes nothing
- Covers: M2, E1
- Type: functional
- Given a stack that init already seeded (3 procedures, 3 revisions) and unchanged files
- When the init program runs again
- Then the revision table still holds 3 rows and the log shows `step=procedures result=exists`

### QA-003 Changed seed file adds a revision
- Covers: E2
- Type: functional
- Given a seeded stack where the PESEL file has a changed office note and its latest revision is by `system:seed`
- When the init program runs
- Then PESEL goes from revision 1 to revision 2 and the log shows `result=created`

### QA-004 Partly seeded stack
- Covers: E3
- Type: edge
- Given a stack where only PESEL exists and the residence card and tax ID rows are missing
- When the init program runs
- Then 2 new procedures are written and the log shows `result=created`

### QA-005 Admin upload survives init
- Covers: E9, C1
- Type: edge
- Given the PESEL latest revision was uploaded by admin "anna.admin" and the PESEL seed file differs
- When the init program runs
- Then PESEL keeps its revision number and content, and the log shows `step=procedures skipped=1` with no slug in it

### QA-006 Missing data directory
- Covers: E4, F2
- Type: failure
- Given an image where the procedures data directory does not exist
- When the init program runs
- Then it exits with code 4 and the log names only the cause class

### QA-007 Data directory with no YAML
- Covers: E4
- Type: failure
- Given a procedures directory with 0 files ending in `.yaml`
- When the init program runs
- Then it exits with code 4

### QA-008 One invalid file blocks all writes
- Covers: E5, F2
- Type: failure
- Given 3 seed files where the tax ID file has a step with a `http://` source link
- When the init program runs on an empty procedure table
- Then 0 procedures are written, the exit code is 4, and the log shows `result=failed error=<class>` with no URL or file text

### QA-009 Duplicate slug
- Covers: E5
- Type: failure
- Given 2 seed files that both use the slug "pesel"
- When the init program runs
- Then nothing is written and the exit code is 4

### QA-010 Postgres fails mid-seed
- Covers: F1
- Type: failure
- Given the database rejects the write of the second file after the first file was saved
- When the init program runs
- Then the exit code is 4, and a rerun after the database recovers writes the remaining files and reports the first file as unchanged

### QA-011 Log holds no content
- Covers: F2, security
- Type: security
- Given a seed file whose office note is "SECRET-NOTE-123" and which fails the store write
- When the init program runs
- Then the log contains no "SECRET-NOTE-123" and no URL

### QA-012 Runtime image has the seed data
- Covers: C3
- Type: functional
- Given the built runtime image
- When the folder `/app/data/procedures` is listed
- Then it holds 3 YAML files

### QA-013 Seed script prints skipped count
- Covers: C2
- Type: functional
- Given the PESEL latest revision is by an admin and the CLI seed script runs
- When the script finishes
- Then it prints a skipped count of 1

### QA-014 Init uses the app role
- Covers: C4
- Type: security
- Given a fresh stack
- When init seeds procedures
- Then the first revision of each procedure shows actor `system:seed`, and the seed connects as the app role, not the owner role

### QA-015 User reads 3 procedures
- Covers: R2, M3, E7, C5
- Type: functional
- Given 3 procedures and a signed-in user "marek" with role user
- When he opens the Procedures page
- Then the table has 3 rows with title, slug, revision and update time, the page shows 0 upload widgets and no history table, and no revision list call is made

### QA-016 Admin sees history and upload
- Covers: R3, M3
- Type: functional
- Given 3 procedures and a signed-in admin "anna.admin"
- When she opens the page and selects PESEL
- Then the table has 3 rows, 1 upload form is shown, and a history table lists each revision of PESEL

### QA-017 Fixed AI notice
- Covers: Decided notice
- Type: functional
- Given a signed-in user or admin
- When the page renders
- Then the text "These procedures were drafted by an AI and wait for the owner review. Verify with the office before you act." is shown

### QA-018 Steps shown in full
- Covers: R2
- Type: functional
- Given PESEL is selected and its step 1 has an office note, a last checked date and an `https` source link
- When the page renders
- Then each step shows its key as the heading, text, office note, last checked date, and the source link as a link

### QA-019 Non-https link is not a link
- Covers: C6
- Type: security
- Given a step whose source URL is `http://example.pl/x` (bypassing the model by a fake)
- When the page renders
- Then no clickable link is shown for that step

### QA-020 Markdown and HTML stay plain
- Covers: C6
- Type: security
- Given a step text `**bold** <script>alert(1)</script>` and an office note `<b>x</b>`
- When the page renders
- Then the exact characters are shown as plain text with no bold and no script element

### QA-021 Empty table, user
- Covers: E6
- Type: edge
- Given 0 procedures and a signed-in user
- When the page renders
- Then "No procedures yet." is shown and no upload form exists

### QA-022 Empty table, admin
- Covers: E6
- Type: edge
- Given 0 procedures and a signed-in admin
- When the page renders
- Then "No procedures yet." and 1 upload form are shown

### QA-023 Slug vanishes
- Covers: E8
- Type: edge
- Given "pesel" is in the list but `get_procedure` returns nothing for it
- When the page renders
- Then "Procedure not found." is shown and no error trace appears

### QA-024 Store error on page
- Covers: F3
- Type: failure
- Given the store raises an error when the list is loaded
- When the page renders
- Then "Procedure store error. Try again later." is shown and the log holds only the exception class name

### QA-025 Session lost during admin action
- Covers: F4
- Type: failure
- Given an admin whose session expires before she uploads
- When she submits the upload
- Then "Session expired. Sign in again." is shown and the page stops

### QA-026 Upload changed YAML
- Covers: M4
- Type: functional
- Given an admin and PESEL at revision 1
- When she uploads a PESEL YAML with one changed step text
- Then PESEL is at revision 2

### QA-027 Upload identical YAML
- Covers: M4, negative
- Type: edge
- Given an admin and PESEL at revision 2
- When she uploads the same YAML again
- Then PESEL stays at revision 2

### QA-028 Upload invalid YAML
- Covers: C6, negative
- Type: failure
- Given an admin and a file with a missing title
- When she uploads it
- Then a fixed error message appears with no file content and no revision changes

### QA-029 Upload by user rejected
- Covers: C4, C5, security
- Type: security
- Given a signed-in user "marek"
- When he calls the import without the admin principal
- Then it is refused and no revision is written

### QA-030 Unsigned visitor
- Covers: Auth
- Type: security
- Given no session
- When a visitor opens the Procedures page
- Then the login form is shown and no procedure data appears

### QA-031 User sees page in navigation
- Covers: Decided one page
- Type: functional
- Given a signed-in user (not admin)
- When the app navigation renders
- Then the Procedures entry is present

### QA-032 Performance of seed step
- Covers: Init cost
- Type: performance
- Given 3 seed files and a healthy local database
- When init runs the procedures step
- Then the step ends in under 5 seconds. OPEN: no time limit is stated in the requirements, 5 seconds is assumed.

### QA-033 First run logs skipped zero and exit 0
- Covers: T3 first run, C1
- Type: functional
- Given an empty database and the 3 seed files
- When init runs
- Then the log has `step=procedures skipped=0`, then `step=procedures result=created`, and the exit code is 0

### QA-034 Postgres down before the procedures step
- Covers: T3 Postgres down, F1
- Type: failure
- Given Postgres does not answer
- When init runs
- Then init retries and exits with code 3, not 4

### QA-035 Default data directory
- Covers: T3 default directory
- Type: functional
- Given init is started with no directory option in the runtime image
- When the procedures step runs
- Then it reads the 3 files in `/app/data/procedures`

### QA-036 Store error shows SeedError in log
- Covers: T3 store error, F2
- Type: failure
- Given the store refuses the write of the PESEL file
- When init runs
- Then the exit code is 4 and the log has `step=procedures result=failed error=SeedError`

### QA-037 List shows revision 1 and stored time
- Covers: T2 list returns revision and time
- Type: functional
- Given PESEL imported once on 2026-12-10 at 09:00 UTC
- When the procedure list is read
- Then PESEL shows revision 1 and update time 2026-12-10 09:00 UTC

### QA-038 Revision grows in the list
- Covers: T2 revision grows
- Type: functional
- Given PESEL imported twice with different step text
- When the procedure list is read
- Then PESEL shows revision 2 and an update time not earlier than after the first import

### QA-039 Summary without revision is refused
- Covers: T2 model is strict
- Type: failure
- Given a list item with slug "pesel" and title "PESEL" but no revision
- When it is validated
- Then a validation error is raised

### QA-040 No schema change
- Covers: T2 no schema change
- Type: functional
- Given the change set of this work
- When the files under the migrations folder are compared with main
- Then 0 migration files are added or changed

### QA-041 Seed error names the file only
- Covers: T1 store error
- Type: failure
- Given the store fails while it saves `pesel.yaml` with office note "SECRET-NOTE-123"
- When the seed runs
- Then the error names `pesel.yaml` and does not hold "SECRET-NOTE-123"

### QA-042 Seed script on identical rerun
- Covers: T1 script, negative
- Type: edge
- Given no admin upload and the 3 files already seeded
- When the seed script runs
- Then it prints `skipped=0`

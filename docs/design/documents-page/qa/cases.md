# QA cases: Documents page

### QA-001 Default list shows newest 20 and total
- Covers: Edge Cases (empty search), Success Metrics (page size 20)
- Type: functional
- Given tenant A user signed in, 45 readable documents, no search, no filter
- When the user opens the Documents page
- Then the page shows the 20 newest documents and the total "45"

### QA-002 Second page
- Covers: Success Metrics (page size 20)
- Type: functional
- Given 45 readable documents
- When the user goes to page 2
- Then the page shows documents 21 to 40 of the newest-first order

### QA-003 Search by title
- Covers: Business Goals (browse)
- Type: functional
- Given documents titled "Kodeks rodzinny" and "Ustawa o podatku", search text "rodzinny"
- When the user submits the search
- Then only "Kodeks rodzinny" is listed and the total is 1

### QA-004 Percent in search is literal
- Covers: Edge Cases (search with %)
- Type: edge
- Given titles "Rate 5% tax" and "Rate 50 tax"
- When the user searches "5%"
- Then only "Rate 5% tax" is listed

### QA-005 Underscore and slash in search are literal
- Covers: Edge Cases (search with _ or /)
- Type: edge
- Given titles "a_b", "axb" and "a/b"
- When the user searches "a_b"
- Then only "a_b" is listed, and a search "a/b" lists only "a/b"

### QA-006 Search of 200 characters accepted
- Covers: Success Metrics (caps, search 0 to 200)
- Type: edge
- Given a search text of exactly 200 letters "a"
- When the user submits it
- Then the page shows a result or "No documents match." and no error

### QA-007 Search of 201 characters refused
- Covers: Edge Cases (search too long)
- Type: failure
- Given a search text of 201 letters "a"
- When the user submits it
- Then the page shows "Search text is not valid."

### QA-008 Search with NUL refused
- Covers: Edge Cases (NUL character)
- Type: failure
- Given a search text "abc" followed by a NUL character
- When the user submits it
- Then the page shows "Search text is not valid."

### QA-009 Empty search accepted
- Covers: Success Metrics (search 0 characters)
- Type: edge
- Given an empty search text and 45 readable documents
- When the user submits it
- Then the page shows 20 rows, not all 45

### QA-010 Status filter options
- Covers: Edge Cases (unknown status)
- Type: functional
- Given the Documents page is open
- When the user opens the status filter
- Then the only options are "All", "Needs review" and "Approved"

### QA-011 Filter by Needs review
- Covers: Technical Constraints (facets status)
- Type: functional
- Given 3 "needs_review" and 4 "approved" documents
- When the user picks "Needs review"
- Then 3 documents are listed and the total is 3

### QA-012 Filter by source
- Covers: Technical Constraints (facets source)
- Type: functional
- Given 2 documents from source "sejm-eli" and 5 from "tavily"
- When the user picks source "sejm-eli"
- Then 2 documents are listed and the total is 2

### QA-013 Filter change returns to page 1
- Covers: Edge Cases (filter change)
- Type: edge
- Given the user is on page 3 of 60 documents
- When the user picks status "Approved"
- Then the page shows page 1

### QA-014 Offset past the end
- Covers: Edge Cases (offset past end)
- Type: edge
- Given 25 documents match and the request asks for offset 100
- When the store lists with that offset
- Then the rows are empty and the total is 25

### QA-014a Page clamps past the end
- Covers: Edge Cases (offset past end)
- Type: edge
- Given 25 documents match and the page index is past the last page
- When the page loads
- Then the page clamps to page 2 and shows the remaining 5 rows and the real total 25

### QA-015 Total above reachable window
- Covers: Edge Cases (total above window), Success Metrics (offset 10000)
- Type: edge
- Given 10021 readable documents
- When the user opens the Documents page
- Then the page shows "Narrow the search to see more documents."

### QA-016 Source list capped at 100
- Covers: Edge Cases (more than 100 sources), Success Metrics (sources 100)
- Type: edge
- Given 101 distinct sources "src-001" to "src-101"
- When the user opens the source filter
- Then it shows 100 sources sorted by name and "src-101" is absent

### QA-017 Source list of 100 shows all
- Covers: Success Metrics (sources 100, inside)
- Type: edge
- Given exactly 100 distinct sources
- When the user opens the source filter
- Then all 100 sources are shown

### QA-018 Store limit boundary
- Covers: Success Metrics (limit 1 to 50)
- Type: edge
- Given a list read with limit 1 and 50 (inside) and with limit 0 and 51 (outside)
- When each call runs
- Then limit 1 and 50 return rows and limit 0 and 51 are refused with a value error

### QA-019 Store offset boundary
- Covers: Success Metrics (offset 0 to 10000)
- Type: edge
- Given a list read with offset 0 and 10000 (inside) and with offset -1 and 10001 (outside)
- When each call runs
- Then offset 0 and 10000 succeed and -1 and 10001 are refused with a value error

### QA-020 Unknown status refused by store
- Covers: Edge Cases (unknown status)
- Type: failure
- Given a list read with status "rejected"
- When the call runs
- Then it is refused with a value error before any query

### QA-021 Tenant leak in list
- Covers: Success Metrics (tenant leak), Failure Modes (tenant leak)
- Type: security
- Given tenant B owns 5 documents, tenant A owns 2, 3 are shared
- When a user of tenant A lists documents
- Then 5 rows (2 own and 3 shared) are returned and 0 of tenant B

### QA-022 Tenant leak in total
- Covers: Success Metrics (tenant leak count)
- Type: security
- Given tenant B owns 5 documents, tenant A owns 2, 3 are shared
- When a user of tenant A reads the total
- Then the total is 5, not 10

### QA-023 Tenant leak in sources
- Covers: Success Metrics (tenant leak sources)
- Type: security
- Given tenant B has a document from source "secret-src" and tenant A has none
- When a user of tenant A opens the source filter
- Then "secret-src" is absent

### QA-024 Tenant leak by id
- Covers: Failure Modes (tenant leak)
- Type: security
- Given a document of tenant B and a user of tenant A
- When tenant A opens the detail of that id
- Then the page shows "Document not found."

### QA-025 List does not read content
- Covers: Success Metrics (store queries, no content), Technical Constraints (budget)
- Type: performance
- Given a document with 5 MB of content
- When the list query runs and its selected columns are checked
- Then the column "content" is not selected

### QA-026 Detail shows text up to 100000
- Covers: Success Metrics (detail text 100000, inside)
- Type: edge
- Given a document with exactly 100000 characters of content
- When the user opens its detail
- Then all 100000 characters show and no shortened note appears

### QA-027 Detail text shortened
- Covers: Edge Cases (content over 100000)
- Type: edge
- Given a document with 100001 characters of content
- When the user opens its detail
- Then the first 100000 characters show and the note "Text shortened. Open the source for the full text." appears

### QA-028 Markdown and HTML shown raw
- Covers: Edge Cases (markdown or HTML), Technical Constraints (rendering)
- Type: security
- Given a title "<script>alert(1)</script> **bold**" and content "[x](javascript:alert(1))"
- When the user opens the list and the detail
- Then the raw characters show, no script runs and no bold or link renders

### QA-029 Https source is a link
- Covers: Technical Constraints (https only source link)
- Type: functional
- Given source_url "https://isap.sejm.gov.pl/doc/1"
- When the user opens the detail
- Then the URL shows as a clickable link

### QA-030 Non-https source is plain text
- Covers: Edge Cases (non-https source_url)
- Type: security
- Given source_url "javascript:alert(1)" on one document and "http://example.pl/a" on another
- When the user opens each detail
- Then each URL shows as plain text and not as a link

### QA-031 User sees no review buttons
- Covers: Business Goals (testable item), Success Metrics (browser)
- Type: security
- Given a signed-in `user` and a "needs_review" document
- When the user opens the detail
- Then no Approve and no Reject button shows

### QA-032 Admin approves
- Covers: Business Goals (approve)
- Type: functional
- Given an admin and a "needs_review" document "Doc 1"
- When the admin clicks Approve and then Confirm
- Then "Doc 1" has status "approved" in the list

### QA-033 Approve is idempotent
- Covers: Edge Cases (approve of approved row)
- Type: edge
- Given an "approved" document and an admin
- When the admin approves it again
- Then no error shows and the status stays "approved"

### QA-034 Admin rejects
- Covers: Business Goals (reject), Failure Modes (reject deletes)
- Type: functional
- Given an admin and a document "Doc 2"
- When the admin clicks Reject and then Confirm
- Then "Doc 2" is gone from the list after the rerun and one reject audit row exists

### QA-035 Approve works across tenants
- Covers: Technical Constraints (approve is global)
- Type: functional
- Given an admin of tenant A and a shared "needs_review" document
- When the admin approves it
- Then its status is "approved"

### QA-036 Approve by non-admin refused
- Covers: Failure Modes (PrincipalRequiredError)
- Type: security
- Given a `user` principal and a "needs_review" document
- When the principal calls approve
- Then the call is refused and the status stays "needs_review"

### QA-037 Expired session on approve
- Covers: Failure Modes (expired session)
- Type: failure
- Given an admin whose session expired and the detail is open
- When the admin clicks Approve and then Confirm
- Then the page shows "Session expired. Sign in again." and stops

### QA-038 Non-admin principal on reject
- Covers: Failure Modes (non-admin principal)
- Type: failure
- Given a non-admin principal and the detail is open
- When the caller clicks Reject and then Confirm
- Then the page shows "Session expired. Sign in again." and the row stays

### QA-039 Row rejected by another admin
- Covers: Edge Cases (rejected while open), Failure Modes (missing row)
- Type: failure
- Given admin 1 has the detail of "Doc 3" open and admin 2 rejects it
- When admin 1 clicks Approve and then Confirm
- Then the page shows "Document not found." and the list reloads without "Doc 3"

### QA-040 Reject of missing row
- Covers: Failure Modes (missing row)
- Type: failure
- Given the detail of "Doc 4" is open and the row is already deleted
- When the admin clicks Reject and then Confirm
- Then the page shows "Document not found."

### QA-041 Detail of deleted row
- Covers: Edge Cases (detail after reject)
- Type: failure
- Given a detail open for a row that was rejected
- When the page reruns
- Then the detail shows "Document not found."

### QA-042 Other error on action
- Covers: Failure Modes (other error)
- Type: failure
- Given the database fails during approve of "Doc 5"
- When the admin clicks Approve and then Confirm
- Then the page shows "The review action failed. Try again later." and the status stays "needs_review"

### QA-043 Concurrent approve and reject
- Covers: Failure Modes (concurrent approve and reject)
- Type: edge
- Given two admins act on "Doc 6" at the same time, one Approve and one Reject
- When both commit
- Then the row is gone, and a failed approve shows "Document not found." with no raw exception

### QA-044 Database down
- Covers: Failure Modes (database down)
- Type: failure
- Given the database is stopped
- When the user opens the Documents page
- Then the page shows "Documents cannot be read now." and no SQL or stack trace

### QA-045 Schema not at head
- Covers: Failure Modes (schema not at head)
- Type: failure
- Given the database lacks the current migration
- When the user opens the page
- Then the page shows "Documents cannot be read now."

### QA-046 No raw error text
- Covers: Failure Modes (decided: fixed texts)
- Type: security
- Given a database error whose message holds the path "/srv/app/db.py" and the password "pw123"
- When the page shows the failure
- Then the screen holds neither the path nor the password

### QA-047 No tenant in session
- Covers: Edge Cases (no tenant)
- Type: failure
- Given a signed-in user with no tenant
- When the user opens the Documents page
- Then the shared no-access view shows, the same as on the Ask page

### QA-048 Signed-out visitor
- Covers: Business Goals (signed-in only)
- Type: security
- Given a visitor with no session
- When the visitor opens the Documents page
- Then the login form shows and no document shows

### QA-049 Repeated approve
- Covers: Edge Cases (idempotent)
- Type: edge
- Given an admin approves "Doc 7" and then clicks Approve and Confirm a second time
- When the second request finishes
- Then the status is "approved" and no error shows

### QA-050 Navigation entry
- Covers: Technical Constraints (one navigation entry)
- Type: functional
- Given a signed-in `user`
- When the user views the navigation
- Then one "Documents" entry shows and it opens the page

### QA-051 No migration
- Covers: Success Metrics (no migration)
- Type: functional
- Given the change branch compared with main
- When the migration folder is compared
- Then 0 new files exist

### QA-052 List speed
- Covers: Success Metrics (performance)
- Type: performance
- Given 2000 documents on the Docker test stack
- When the unfiltered list and a search "ustawa" each run
- Then each returns in under 300 ms
- OPEN: no automated benchmark exists, so the time is measured by hand

### QA-053 Browser smoke
- Covers: Success Metrics (browser)
- Type: functional
- Given one `user`, one admin and 2 "needs_review" documents
- When the user views the list, then the admin approves one and rejects one
- Then the user sees the list and no buttons, and the admin sees 1 approved row and 1 row removed

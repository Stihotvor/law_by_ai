# QA cases: Polish full-text search

Unless a case says otherwise: a real PostgreSQL database at the newest schema, tenants A and B, caller is tenant A, result limit 10.

### QA-001 Inflected form matches base form
- Covers: Success Metric 1, Business Goal 1, T3
- Type: functional
- Given 1 shared document with content "Każde dziecko ma prawo do opieki"
- When the caller searches the store for "dzieci"
- Then exactly 1 result is returned, that document

### QA-002 Base form matches inflected form
- Covers: Business Goal 1, T3
- Type: functional
- Given 1 shared document with content "Zasiłek na dzieci"
- When the caller searches for "dziecko"
- Then exactly 1 result is returned

### QA-003 Ambiguous word "lata" matches each base form
- Covers: Edge Case "two base forms", T1
- Type: edge
- Given 3 documents with contents "Minął rok", "Gorące lato" and "Ptaki zaczynają latać"
- When the caller searches for "lata"
- Then exactly these 3 documents are returned

### QA-004 Unknown word and number match themselves
- Covers: Edge Case "unknown word or number"
- Type: edge
- Given document D1 "Numer PESEL wydany w 2024" and document D2 "Numer NIP wydany w 2023"
- When the caller searches for "pesel 2024"
- Then only D1 is returned

### QA-005 Empty query
- Covers: Edge Case "empty query"
- Type: edge
- Given 3 shared documents
- When the caller searches for ""
- Then 0 results are returned, with no error and no database query

### QA-006 Query with no letters or digits
- Covers: Edge Case "no letters or digits"
- Type: failure
- Given 3 shared documents, one with content "§§ -- !!!"
- When the caller searches for "  §§ -- ?! _ "
- Then 0 results are returned, with no error

### QA-007 Query with search operator characters
- Covers: Edge Case "no letters or digits", negative input
- Type: security
- Given 1 document with content "dziecko" owned by tenant B
- When the caller searches for "dziecko' | !x & (y):* ; DROP TABLE legal_document; --"
- Then 0 results are returned with no error, and the table still holds the document

### QA-008 All query words must match
- Covers: decision "Search"
- Type: functional
- Given D1 "dziecko i podatek" and D2 "dziecko i szkoła"
- When the caller searches for "dzieci podatki"
- Then only D1 is returned

### QA-009 Repeated query word
- Covers: decision "Search", negative repeated input
- Type: edge
- Given 1 document with content "dziecko"
- When the caller searches for "dzieci dzieci dzieci"
- Then exactly 1 result is returned

### QA-010 Query with more than 32 distinct words
- Covers: decision "query groups"
- Type: edge
- Given 1 document that holds the numbers "1" to "32" and not "33"
- When the caller searches for the numbers "1" to "33" in one query
- Then the document is returned, because only the first 32 words count

### QA-011 Word longer than 64 characters
- Covers: decision "Text module"
- Type: edge
- Given 1 document with content of the letter "a" repeated 65 times
- When the caller searches for the same 65 characters
- Then exactly 1 result is returned

### QA-012 Soft hyphen and decomposed characters
- Covers: decision "Text module", PDF and DOCX input
- Type: edge
- Given 1 document with the content "dzie(U+00AD)cko śpi", where U+00AD is a soft hyphen and "śpi" is stored in NFD form
- When the caller searches for "dzieci śpi" in NFC form
- Then exactly 1 result is returned

### QA-013 Agglutinated verb parts are dropped
- Covers: decision "Text module"
- Type: edge
- Given D1 "Byłbym w domu" and D2 "Może by poszedł"
- When the caller searches for "byłbym"
- Then only D1 is returned, so the part "by" adds no match to D2

### QA-014 Title match ranks above content match
- Covers: decision "Search" order, T3
- Type: functional
- Given D1 with title "Dziecko" and D2 with content "dziecko", each with 10 other identical words
- When the caller searches for "dzieci"
- Then D1 is first and D2 is second

### QA-015 Result limit
- Covers: decision "Search" signature
- Type: functional
- Given 15 documents with content "dziecko"
- When the caller searches for "dzieci" with limit 10
- Then exactly 10 results are returned

### QA-016 Tenant reads own and shared rows only
- Covers: tenant read rules
- Type: security
- Given documents with content "dziecko": A1 (tenant A), B1 (tenant B), S1 (shared)
- When tenant A searches for "dzieci"
- Then the results are exactly A1 and S1

### QA-017 Caller with no tenant reads shared rows only
- Covers: tenant read rules
- Type: security
- Given documents with content "dziecko": A1 (tenant A), B1 (tenant B), S1 (shared)
- When a caller with no tenant searches for "dzieci"
- Then the only result is S1

### QA-018 New content is searchable after update
- Covers: decision "Writes", T2
- Type: functional
- Given document A1 with title "Ulga" and content "pies"
- When the caller updates the content to "dziecko" and then searches for "dzieci"
- Then A1 is returned

### QA-019 Old content is not searchable after update
- Covers: decision "Writes"
- Type: functional
- Given A1 whose content was changed from "pies" to "dziecko"
- When the caller searches for "psy"
- Then 0 results are returned

### QA-020 Title-only update keeps content terms
- Covers: decision "Writes"
- Type: edge
- Given A1 with title "Ulga" and content "dziecko"
- When the caller updates only the title to "Podatek" and searches for "podatki dzieci"
- Then A1 is returned

### QA-021 Foreign tenant cannot change the search terms
- Covers: tenant read rules, negative write
- Type: security
- Given B1 owned by tenant B with content "dziecko"
- When tenant A tries to update the content of B1 to "kot"
- Then a search by tenant B for "dzieci" still returns B1

### QA-022 Document of the maximum size
- Covers: Edge Case "5,000,000 characters", T2
- Type: performance
- Given content of exactly 5,000,000 characters of repeated "dziecko "
- When the caller saves the document
- Then the save succeeds and a search for "dzieci" returns it

### QA-023 Very many distinct words
- Covers: Failure Mode "very many distinct words", Edge Case tsvector under 1 MB
- Type: failure
- Given 5,000,000 characters of distinct tokens "w000001", "w000002" and so on, title "Rejestr"
- When the caller saves the document
- Then the save succeeds, a warning about dropped words is logged, and a search for "w000001" returns the document

### QA-024 Documents from before the migration
- Covers: Edge Case "existing documents", T2
- Type: functional
- Given a database one revision before the change with 3 documents of content "dziecko", one with 5,000,000 characters
- When the operator upgrades to head as lawbyai_owner
- Then a search for "dzieci" returns all 3 documents

### QA-025 Migration up, down, up
- Covers: Success Metric 3, migration constraint
- Type: functional
- Given a database with 2 documents, user lawbyai_owner
- When the operator runs upgrade head, downgrade -1 and upgrade head in one script
- Then all 3 commands exit with code 0, and the 2 documents remain with unchanged title and content

### QA-026 Migration cannot get the table lock
- Covers: decision "Migration" lock_timeout
- Type: failure
- Given another session holds an exclusive lock on the document table for 30 s
- When the operator runs upgrade head
- Then it fails after about 5 s with a lock timeout and the schema revision does not change

### QA-027 Offline migration output
- Covers: decision "Migration" offline mode
- Type: edge
- Given the revision before the change
- When the operator renders the upgrade with --sql
- Then the output holds 1 new column, 1 new index and a comment that existing rows are not filled

### QA-028 Search uses the GIN index
- Covers: Success Metric 2, T3
- Type: performance
- Given a table with 20 documents and enable_seqscan=off
- When the tester runs EXPLAIN on the search for "dzieci"
- Then the plan names the index ix_legal_document_search_vector at least 1 time

### QA-029 Search exceeds the statement timeout
- Covers: decision "Search" timeout
- Type: failure
- Given the statement timeout is forced to 1 ms and 1,000 matching documents exist
- When the caller searches for "dzieci"
- Then the caller gets the store's query-timeout error, not an empty list

### QA-030 Analyser cannot load on save
- Covers: Failure Mode "analyser cannot load"
- Type: failure
- Given the analyser package fails to load
- When the caller saves a document with content "dzieci"
- Then the save raises an error and 0 new rows exist
- OPEN: the error type and message that the caller sees are not specified.

### QA-031 Analyser cannot load on search
- Covers: Failure Mode "analyser cannot load"
- Type: failure
- Given 1 document with content "dzieci" and an analyser that fails to load
- When the caller searches for "dzieci"
- Then the search raises an error and returns no list
- OPEN: the error type and message that the caller sees are not specified.

### QA-032 Analyser cannot load during migration
- Covers: Failure Mode "analyser cannot load", decision "Migration"
- Type: failure
- Given 2 existing documents and an analyser that fails to load
- When the operator runs upgrade head
- Then the command fails and the schema stays at the old revision

### QA-033 Install on arm64 Linux
- Covers: Failure Mode "no arm64 build"
- Type: failure
- Given an arm64 Linux host with Python 3.13 and the locked dependencies
- When the operator installs the project
- Then the install fails and names the package morfeusz2 1.99.16

### QA-034 Concurrent saves and searches
- Covers: decision "Text module" lock, Business Goal 2
- Type: performance
- Given 1 process with 8 threads and an analyser not yet loaded
- When each thread saves 10 documents with "dziecko" and searches for "dzieci" at the same time
- Then 80 documents are saved with 0 errors

### QA-035 Memory peak of each service
- Covers: Success Metric 4, Business Goal 2, memory constraint, T3
- Type: performance
- Given the Compose stack with postgres, init, seed-demo, app and celery-worker (2 children)
- When each service handles a document of 5,000,000 characters
- Then each peak is at most 90 percent of its memory limit and 0 containers are killed for memory

### QA-036 Database image and limit unchanged
- Covers: constraint "image and memory limit do not change"
- Type: functional
- Given the Compose file of origin/main
- When the tester compares it with the Compose file of the change
- Then the postgres image and its memory limit differ in 0 lines

### QA-037 Quality gate
- Covers: Success Metric 4
- Type: functional
- Given the finished change on a clean checkout
- When the tester runs ruff check, ruff format --check, pyright and the full Docker test suite
- Then all 4 commands exit with code 0

### QA-038 Documents page filter unchanged
- Covers: non-goal "Documents page filter"
- Type: functional
- Given 1 document with title "Prawa dziecko"
- When the user types "dzieci" in the Documents page filter
- Then 0 documents are listed

### QA-039 BSD notice in the runtime image
- Covers: constraint "BSD 2-clause", T1
- Type: functional
- Given the built runtime image
- When the tester lists the third-party notices file in the image
- Then the file exists and contains the Morfeusz 2 BSD 2-clause notice

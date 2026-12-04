# QA cases: normalize source URLs for the rejection check

### QA-001 Trailing slash on path
- Covers: Edge case 1
- Type: edge
- Given the URLs https://x/a and https://x/a/
- When normalize runs on both
- Then both give https://x/a

### QA-002 Host and scheme case
- Covers: Edge case 2
- Type: edge
- Given the URL HTTPS://X.Example/a
- When normalize runs
- Then the result is https://x.example/a

### QA-003 Fragment dropped
- Covers: Edge case 3
- Type: edge
- Given the URL https://x/a#s1
- When normalize runs
- Then the result is https://x/a

### QA-004 Tracking parameter dropped
- Covers: Edge case 4
- Type: edge
- Given the URL https://x/a?utm_source=m&id=3
- When normalize runs
- Then the result is https://x/a?id=3

### QA-005 Different id stays distinct
- Covers: Edge case 4, Failure mode 4
- Type: edge
- Given the URLs https://x/a?id=3 and https://x/a?id=4
- When normalize runs on both
- Then the two results differ

### QA-006 Query order sorted
- Covers: Edge case 5
- Type: edge
- Given the URLs https://x/a?b=1&a=2 and https://x/a?a=2&b=1
- When normalize runs on both
- Then both give https://x/a?a=2&b=1

### QA-007 Root path
- Covers: Edge case 6
- Type: edge
- Given the URLs https://x and https://x/
- When normalize runs on both
- Then both give https://x

### QA-008 Percent-encoding case
- Covers: Edge case 7
- Type: edge
- Given the URLs https://x/a%2fb and https://x/a%2Fb
- When normalize runs on both
- Then both give https://x/a%2Fb

### QA-009 Percent-encoding not applied to host
- Covers: Function rule on percent triplets
- Type: edge
- Given the URL https://x.example/a%2f?q=%3a
- When normalize runs
- Then the result is https://x.example/a%2F?q=%3A and the host is unchanged

### QA-010 Invalid input trimmed
- Covers: Edge case 8
- Type: edge
- Given the input "  not a url  " (no scheme, no host)
- When normalize runs
- Then the result is "not a url" and no error is raised

### QA-011 Empty and blank input
- Covers: Edge case 8
- Type: edge
- Given the inputs "" and "   "
- When normalize runs on both
- Then both give "" and no error is raised

### QA-012 Scheme without host
- Covers: Edge case 8
- Type: edge
- Given the input "https://"
- When normalize runs
- Then the result is "https://" and no error is raised

### QA-013 Unclosed bracket host
- Covers: ValueError inputs
- Type: failure
- Given the input "http://[::1"
- When normalize runs
- Then the result is "http://[::1" and no error is raised

### QA-014 Port out of range
- Covers: ValueError inputs
- Type: failure
- Given the input "http://x:99999/a"
- When normalize runs
- Then the result is "http://x:99999/a" and no error is raised

### QA-015 Default port dropped
- Covers: Function rule on default port
- Type: functional
- Given the URLs http://x:80/a and https://x:443/a
- When normalize runs on both
- Then the results are http://x/a and https://x/a

### QA-016 Non-default port kept
- Covers: Function rule on default port
- Type: edge
- Given the URLs https://x:80/a and http://x:8080/a
- When normalize runs on both
- Then the port stays in both results

### QA-017 ref parameter kept
- Covers: Constraint that ref is not stripped
- Type: edge
- Given the URL https://x/a?ref=77&fbclid=Z
- When normalize runs
- Then the result is https://x/a?ref=77

### QA-018 All tracking names stripped
- Covers: Function rule on tracking list
- Type: functional
- Given the URL https://x/a?utm_medium=e&gclid=1&fbclid=2&mc_cid=3&mc_eid=4&id=9
- When normalize runs
- Then the result is https://x/a?id=9

### QA-019 Blank value kept
- Covers: Function rule on blank values
- Type: edge
- Given the URL https://x/a?a=&b=1
- When normalize runs
- Then the result is https://x/a?a=&b=1

### QA-020 Empty query dropped
- Covers: Function rule on empty query
- Type: edge
- Given the URL https://x/a?
- When normalize runs
- Then the result is https://x/a

### QA-021 Path case kept
- Covers: Constraint that path case is kept
- Type: edge
- Given the URLs https://x/Act and https://x/act
- When normalize runs on both
- Then the two results differ

### QA-022 All trailing slashes dropped (corrected after G1: one pass must be idempotent)
- Covers: Function rule on trailing slash
- Type: edge
- Given the URL https://x/a//
- When normalize runs
- Then the result is https://x/a

### QA-023 Idempotent on corpus
- Covers: Invariant idempotence
- Type: functional
- Given the shared corpus with every URL above and the invalid inputs
- When normalize runs twice on each entry
- Then f(f(x)) equals f(x) for every entry

### QA-024 Length never grows
- Covers: Invariant length
- Type: functional
- Given a URL of exactly 1024 characters with a fragment and a utm_source parameter, and the same URL with 5 spaces on each side
- When normalize runs on both
- Then each result is 1024 characters or fewer and never longer than the trimmed input

### QA-025 Long URL not truncated
- Covers: Edge case 9
- Type: edge
- Given a URL of 1100 characters with nothing to remove
- When normalize runs
- Then the result has 1100 characters and the 1024 column limit rejects it as before

### QA-026 Reject then 4 variants match
- Covers: Success metric 2
- Type: functional
- Given an admin rejects a stored document with URL https://x.example/a
- When is_rejected runs for https://x.example/a/, HTTPS://X.EXAMPLE/a, https://x.example/a#s1 and https://x.example/a?utm_source=m
- Then all 4 calls return true

### QA-027 Reject keeps raw URL
- Covers: Decision on schema and flow
- Type: functional
- Given an admin rejects a document with URL HTTPS://X.Example/a/#s1
- When the audit row is read
- Then the raw source_url is HTTPS://X.Example/a/#s1 and source_url_norm is https://x.example/a

### QA-028 Different document not rejected
- Covers: Failure mode 4
- Type: failure
- Given https://x.example/a?id=3 is rejected
- When is_rejected runs for https://x.example/a?id=4
- Then the call returns false

### QA-029 Unknown URL not rejected
- Covers: Success metric 2
- Type: failure
- Given no rejection exists for https://y.example/b
- When is_rejected runs for https://y.example/b
- Then the call returns false

### QA-030 Repeated reject of same document
- Covers: Failure mode 5
- Type: failure
- Given a document with URL https://x.example/a is already rejected
- When an admin rejects it a second time
- Then the outcome matches today's behavior and no new error type appears

### QA-031 Malformed URL in is_rejected
- Covers: Failure mode 1
- Type: failure
- Given the input "http://[::1" and no audit row for it
- When is_rejected runs
- Then the call returns false and raises no error

### QA-032 Whitespace input in is_rejected
- Covers: Edge case 8
- Type: edge
- Given an audit row exists for "not a url" and the input is "  not a url  "
- When is_rejected runs
- Then the call returns true

### QA-033 Legacy raw row matches
- Covers: Success metric 3
- Type: functional
- Given a legacy audit row with raw URL https://x.example/old/ made before the migration, and the migration has run
- When is_rejected runs for https://x.example/old
- Then the call returns true

### QA-034 Audit insert failure rolls back
- Covers: Failure mode 2
- Type: failure
- Given the audit insert fails for the document https://x.example/a
- When an admin rejects the document
- Then the transaction rolls back and the document row stays

### QA-035 Fetch of rejected URL
- Covers: Failure mode 5, fetch rejection
- Type: failure
- Given https://x.example/a is rejected and the fetch agent gets https://x.example/a/#s1
- When the fetch runs
- Then the caller sees DocumentRejectedError, the same error as today

### QA-036 Fetch of malformed URL
- Covers: Failure mode 1
- Type: failure
- Given the fetch agent gets the URL "http://x:99999/a"
- When the fetch runs
- Then the rejection check ends with no unhandled error

### QA-037 Migration upgrade backfills
- Covers: Decision on migration
- Type: functional
- Given a table with 3 legacy rows: https://x/a/, HTTPS://X/b#f, https://x/c?utm_source=m
- When the migration upgrades as the owner role
- Then the rows hold https://x/a, https://x/b, https://x/c, the column is NOT NULL and ix_rejected_document_source_url_norm exists

### QA-038 Migration downgrade keeps raw
- Covers: Failure mode 3
- Type: failure
- Given the table after upgrade with the 3 rows https://x/a/, HTTPS://X/b#f, https://x/c?utm_source=m
- When the migration downgrades
- Then the column and the index are gone and every raw source_url is byte equal to before

### QA-039 Upgrade, downgrade, upgrade
- Covers: Decision on tests
- Type: functional
- Given a table with 3 rows
- When the migration runs upgrade, downgrade, upgrade
- Then the end state equals the first upgrade and all 3 norm values are correct

### QA-040 Migration on empty table
- Covers: Decision on migration
- Type: edge
- Given an empty rejected_document table
- When the migration upgrades
- Then it succeeds and the column is NOT NULL

### QA-041 Non-owner fails early
- Covers: Decision on migration step 1, owner check
- Type: security
- Given the migration runs as role lawbyai_app
- When upgrade starts
- Then it fails at once with a clear owner error and the table has no new column

### QA-042 Row left NULL fails
- Covers: Decision on migration step 5
- Type: failure
- Given a row stays NULL after the backfill
- When upgrade reaches the NOT NULL step
- Then the migration fails with a clear message and the whole transaction rolls back

### QA-043 Lock timeout
- Covers: Decision on migration step 2
- Type: failure
- Given another session holds a lock on rejected_document for 30 seconds
- When upgrade starts
- Then it fails after about 5 seconds and does not wait

### QA-044 App role privileges
- Covers: Constraint that the audit table is append-only, privileges
- Type: security
- Given the database after upgrade
- When lawbyai_app tries UPDATE, DELETE and TRUNCATE on rejected_document
- Then each attempt is denied and INSERT of a row with source_url_norm works

### QA-045 Drift test
- Covers: Decision on drift test
- Type: functional
- Given the frozen copy in the migration and the live function
- When both run on every entry of the shared corpus
- Then the outputs are equal for all entries

### QA-046 Index used by lookup
- Covers: Success metric 5, EXPLAIN
- Type: performance
- Given a rejected_document table with 10000 rows and enable_seqscan set to off
- When EXPLAIN runs on the is_rejected query
- Then the plan uses ix_rejected_document_source_url_norm and holds no Seq Scan

### QA-047 Lookup is one query
- Covers: Success metric 5
- Type: performance
- Given a table with 10000 rows
- When is_rejected runs once
- Then exactly 1 SQL query runs

### QA-048 Old app after migration
- Covers: Deploy order
- Type: failure
- Given the migration is applied and old app code inserts a reject
- When the insert runs
- Then it fails and the reject rolls back with no partial row

### QA-049 Quality gate
- Covers: Success metric 4
- Type: functional
- Given the finished change
- When ruff check, ruff format --check, pyright and pytest run
- Then all four pass with 0 new findings and the coverage and mutation gates stay green

### QA-050 Unit edge case coverage
- Covers: Success metric 1
- Type: functional
- Given the unit test file for the function
- When pytest runs it
- Then at least 9 edge case variants pass

### QA-051 Large table migration
- Covers: Decision open item on row count
- Type: performance
- Given OPEN: the row count of rejected_document is unknown and the plain index build is accepted only under 100000 rows
- When the migration runs on 150000 rows
- Then OPEN: the design gives no expected result beyond a switch to batched revisions

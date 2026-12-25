# QA cases: app-level health check

### QA-001 All services up
- Covers: T1, Success Metrics (4 scenarios)
- Type: functional
- Given PostgreSQL and Redis both answer within 100 ms
- When the caller runs the health check
- Then the result is postgres "up", redis "up", status "ok"

### QA-002 Redis down
- Covers: Edge Case Redis down, T1
- Type: edge
- Given PostgreSQL answers and Redis refuses connections on port 6379
- When the caller runs the health check
- Then the result is postgres "up", redis "down", status "degraded" in under 3 s

### QA-003 PostgreSQL down
- Covers: Failure Modes (any probe error maps to down)
- Type: failure
- Given Redis answers and PostgreSQL refuses connections on port 5432
- When the caller runs the health check
- Then the result is postgres "down", redis "up", status "degraded"

### QA-004 Both down in parallel
- Covers: Edge Case Both down, Success Metric (under 3 s, not 4 s)
- Type: performance
- Given both services accept connections but never reply
- When the caller runs the health check
- Then both are "down", status is "degraded" and total time is under 3 s

### QA-005 Hanging probe ends at 2 s
- Covers: Edge Case Probe hangs, Success Metric (under 3 s)
- Type: performance
- Given Redis accepts a connection and sends no reply, PostgreSQL answers
- When the caller runs the health check
- Then redis is "down" after about 2 s and the call returns in under 3 s

### QA-006 Unexpected exception type
- Covers: Edge Case unexpected exception, Failure Mode never raises
- Type: failure
- Given the Redis client raises a ValueError with text "boom"
- When the caller runs the health check
- Then redis is "down" and the caller gets a result, not an exception

### QA-007 No secrets in the return value
- Covers: Failure Mode no secrets, T1
- Type: security
- Given the settings hold the URL postgresql://admin:S3cr3tPw@db.internal:5432/law and Redis is unreachable
- When the caller runs the health check
- Then the result holds no "S3cr3tPw", "admin" or "db.internal"

### QA-008 No secrets in logs or exception text
- Covers: Failure Mode no secrets in logs, failed probe logs name and class only
- Type: security
- Given the URL from QA-007 and a probe that fails with a message containing "S3cr3tPw"
- When the caller runs the health check
- Then every log line holds only the service name and the exception class, and none holds "S3cr3tPw"

### QA-009 Health check never raises
- Covers: Failure Mode never raises
- Type: failure
- Given the settings hold an empty Redis URL "" and a malformed PostgreSQL URL "not-a-url"
- When the caller runs the health check
- Then it returns both "down" and status "degraded" with no exception

### QA-010 Repeated calls stay stable
- Covers: Failure Mode pool not exhausted
- Type: edge
- Given PostgreSQL allows 5 connections in total and the app holds 4
- When the caller runs the health check 50 times in a row
- Then every result is postgres "up" and the app still gets its connections

### QA-011 Admin sees status
- Covers: T2, Business Goals admin-only sidebar
- Type: functional
- Given user "admin1" with role admin is logged in and Redis is down
- When the sidebar renders
- Then the admin sees a status line "degraded" that names "redis"

### QA-012 Non-admin sees nothing
- Covers: Edge Case non-admin
- Type: security
- Given user "reader1" with role user is logged in
- When the sidebar renders
- Then no health line shows and the health check runs 0 times

### QA-013 Anonymous sees nothing
- Covers: Edge Case anonymous
- Type: security
- Given no user is logged in
- When the page renders
- Then no health line shows and the health check runs 0 times

### QA-014 Cache of 10 s
- Covers: Edge Case reruns, Success Metric (1 pair per 10 s)
- Type: performance
- Given admin "admin1" is logged in
- When the page reruns 5 times within 10 s
- Then the health check runs once

### QA-015 Cache expires
- Covers: Success Metric 10 s cache
- Type: edge
- Given the admin loaded the page and 11 s pass
- When the page reruns
- Then the health check runs a second time

### QA-016 Down service keeps the app working
- Covers: Failure Mode rest of app keeps working
- Type: failure
- Given PostgreSQL and Redis are down and the admin is logged in
- When the admin opens the sidebar
- Then the status shows "degraded" and the rest of the page renders

### QA-017 ADR link
- Covers: T3, ADR-0010 link
- Type: functional
- Given the ADR-0010 document
- When a reader opens it
- Then it contains the path src/core/health.py, the file exists, the status is still "proposed" and no other line changed

### QA-018 Redis retry off
- Covers: Decision fix 1
- Type: edge
- Given Redis refuses connections
- When the caller runs the health check
- Then Redis sees exactly 1 connection attempt (no retry) and the call ends in under 3 s

### QA-019 Engine disposed and no pool
- Covers: Decision fix 2, Failure Mode pool
- Type: edge
- Given PostgreSQL answers, then a second run where it fails with an error
- When the caller runs the health check in each case
- Then after each run 0 connections stay open and the engine is released, also on failure

### QA-020 Executor does not wait for a hung thread
- Covers: Decision (shutdown wait=False)
- Type: performance
- Given a probe thread that sleeps 30 s
- When the caller runs the health check
- Then it returns in under 3 s and does not wait for the thread

### QA-021 Dedicated clients
- Covers: Technical Constraints (no reuse of shared pool)
- Type: edge
- Given the shared app pool is full with 10 busy connections
- When the caller runs the health check
- Then postgres is "up" because the check uses its own connection

### QA-022 Coverage gate
- Covers: Success Metric 100% line coverage
- Type: functional
- Given the health unit tests
- When the tests run with a coverage report
- Then line coverage of the health module is 100%

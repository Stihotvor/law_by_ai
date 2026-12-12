# QA cases: fetch page status

### QA-001 Failure reason for DocumentNotFoundError
- Covers: Rule 1
- Type: functional
- Given an admin queued a fetch for source sejm, id DU/2020/1, and the task ended in FAILURE with error class DocumentNotFoundError
- When the page shows the task status
- Then the page shows only "The source has no such document."

### QA-002 Failure reason for FetchTransportError
- Covers: Rule 1
- Type: functional
- Given a task for source sejm, id DU/2020/1 ended in FAILURE with error class FetchTransportError
- When the page shows the task status
- Then the page shows only "The source is not reachable."

### QA-003 Failure reason for RedirectNotAllowedError
- Covers: Rule 1
- Type: functional
- Given a task for source sejm, id DU/2020/1 ended in FAILURE with error class RedirectNotAllowedError
- When the page shows the task status
- Then the page shows only "The source is not reachable."

### QA-004 Failure reason for ResponseTooLargeError
- Covers: Rule 1
- Type: functional
- Given a task for source sejm, id DU/2020/1 ended in FAILURE with error class ResponseTooLargeError
- When the page shows the task status
- Then the page shows only "The document is too large."

### QA-005 Failure reason for PayloadError
- Covers: Rule 1
- Type: functional
- Given a task for source sejm, id DU/2020/1 ended in FAILURE with error class PayloadError
- When the page shows the task status
- Then the page shows only "The source sent data we cannot read."

### QA-006 Failure reason for SourceConfigError
- Covers: Rule 1
- Type: functional
- Given a task for source sejm, id DU/2020/1 ended in FAILURE with error class SourceConfigError
- When the page shows the task status
- Then the page shows only "The source is not configured."

### QA-007 Unknown error class
- Covers: Rule 1, Edge Cases, Failure Modes
- Type: edge
- Given a task for id DU/2020/1 ended in FAILURE with error class KeyError
- When the page shows the task status
- Then the page shows only "Fetch failed."

### QA-008 Failure with no error object
- Covers: Edge Cases
- Type: edge
- Given a task ended in FAILURE and its stored result is empty
- When the page shows the task status
- Then the page shows only "Fetch failed."

### QA-009 Subclass of a mapped class
- Covers: Edge Cases
- Type: edge
- Given a task ended in FAILURE with an error class named FetchTransportErrorV2 that extends FetchTransportError
- When the page shows the task status
- Then the page shows only "Fetch failed."

### QA-010 No raw error text
- Covers: Rule 2, Failure Modes
- Type: security
- Given a task ended in FAILURE with a transport error whose message is http://internal-host.local:8080/x
- When the page shows the task status
- Then the page shows no part of "internal-host.local", no traceback and no error arguments

### QA-011 Skipped document text
- Covers: Rule 3
- Type: functional
- Given a task for id DU/2020/1 returned status skipped
- When the page shows the task status
- Then the page shows "An admin rejected this document before. It was not fetched again."

### QA-012 Saved document text
- Covers: Rule 4
- Type: functional
- Given a task returned status saved, document id 42 and source URL https://example.org/doc/DU/2020/1
- When the page shows the task status
- Then the page shows "Saved. Document id: 42. Source: https://example.org/doc/DU/2020/1." with no title

### QA-013 Invalid text stays
- Covers: Rule 4
- Type: functional
- Given a task for id BAD returned status invalid
- When the page shows the task status
- Then the page shows "Invalid document id for this source."

### QA-014 Unsupported text stays
- Covers: Rule 4
- Type: functional
- Given a task returned status unsupported
- When the page shows the task status
- Then the page shows "This source does not support fetch by id."

### QA-015 Saved payload with missing fields
- Covers: Rule 4
- Type: edge
- Given a task returned status saved with no document id and no source URL
- When the page shows the task status
- Then the page shows "Saved. Document id: (not given). Source: (not given)."

### QA-016 Unknown result status
- Covers: Rule 4
- Type: edge
- Given a task returned status archived
- When the page shows the task status
- Then the page shows "Fetch finished." and not the status string

### QA-017 Source URL shown as plain text
- Covers: Rule 4, Security
- Type: security
- Given a task returned status saved with source URL https://example.org/a_b_c_*x*
- When the page shows the result
- Then the URL appears unchanged, with no bold or italic formatting

### QA-018 Wait text at 0 s
- Covers: Rule 5
- Type: functional
- Given a task is PENDING and 0 s passed since the admin queued it
- When the page shows the status
- Then the page shows "Queued."

### QA-019 Wait text at 29.9 s
- Covers: Rule 5, Success Metrics
- Type: edge
- Given a task is PENDING and 29.9 s passed since queue
- When the page shows the status
- Then the page shows "Queued."

### QA-020 Wait text at 30 s
- Covers: Rule 5, Success Metrics
- Type: edge
- Given a task is PENDING and 30 s passed since queue
- When the page shows the status
- Then the page shows "Waiting for a worker. If this lasts, the task may have expired."

### QA-021 Wait text at 119.9 s
- Covers: Rule 5, Success Metrics
- Type: edge
- Given a task is PENDING and 119.9 s passed since queue
- When the page shows the status
- Then the page shows "Waiting for a worker. If this lasts, the task may have expired."

### QA-022 Wait text at 120 s
- Covers: Rule 5, Success Metrics
- Type: edge
- Given a task is PENDING and 120 s passed since queue
- When the page shows the status
- Then the page shows "No result yet. The task may have expired. Press Refresh status or fetch again."

### QA-023 Wait text at 500 s
- Covers: Rule 5
- Type: edge
- Given a task is PENDING and 500 s passed since queue
- When the admin presses Refresh status
- Then the page shows "No result yet. The task may have expired. Press Refresh status or fetch again."

### QA-024 Polling interval is 2 s (manual)
- Covers: Rule 6, Success Metrics
- Type: performance
- Given a real worker runs and a fetch of id DU/2020/1 is queued
- When the admin watches the page for 10 s
- Then the status refreshes about every 2 s with no click (5 refreshes, plus or minus 1)

### QA-025 Polling stops at SUCCESS (manual)
- Covers: Rule 6, Success Metrics
- Type: performance
- Given a real worker finishes a fetch with SUCCESS
- When the admin watches the page for 10 s after SUCCESS shows
- Then no further refresh happens (0 refreshes)

### QA-026 Polling stops at FAILURE (manual)
- Covers: Rule 6, Decision open risk
- Type: performance
- Given a real worker ends a fetch with FAILURE
- When the admin watches the page for 10 s after the reason shows
- Then no further refresh happens (0 refreshes), and if the timer keeps running the team reports it before merge

### QA-027 Polling stops at 120 s (manual)
- Covers: Rule 6, Success Metrics
- Type: performance
- Given no worker runs and a fetch is queued
- When the admin watches the page for 130 s
- Then the expired text shows at 120 s and 0 refreshes happen after 120 s

### QA-028 Refresh status after a stop
- Covers: Rule 7
- Type: functional
- Given polling stopped at 120 s and a worker then finished the task with SUCCESS
- When the admin clicks Refresh status
- Then the page shows the saved text once

### QA-029 Refresh status stays visible
- Covers: Rule 7
- Type: functional
- Given a task id is stored
- When the admin opens the Fetch page
- Then the Refresh status button shows

### QA-030 New submit replaces session data
- Covers: Rule 8
- Type: functional
- Given the page holds a task for source sejm, id DU/2020/1 that ended in FAILURE
- When the admin submits source sejm, id DU/2021/5 and the new task fails
- Then the page tracks only the new task, and Retry queues source sejm with id DU/2021/5

### QA-031 Retry queues the same arguments
- Covers: Rule 9
- Type: functional
- Given a task for source sejm, id DU/2020/1 ended in FAILURE
- When the admin clicks Retry
- Then exactly one new task is queued for source sejm and id DU/2020/1 with no tenant, and the page shows "Queued."

### QA-032 No Retry on PENDING
- Covers: Rule 9
- Type: functional
- Given a task is PENDING
- When the page shows the status
- Then no Retry button shows

### QA-033 No Retry on SUCCESS
- Covers: Rule 9
- Type: functional
- Given a task ended in SUCCESS
- When the page shows the status
- Then no Retry button shows

### QA-034 No Retry without source or id
- Covers: Rule 9, Edge Cases
- Type: edge
- Given a FAILURE task id is stored with no source and no id (from before a deploy)
- When the page shows the status
- Then the page shows the failure reason and no Retry button

### QA-035 User role cannot retry
- Covers: Rule 10
- Type: security
- Given a user with role user holds a retry flag preset in the session and a stored FAILURE task
- When the user opens the Fetch page
- Then no task is queued

### QA-036 Anonymous visit
- Covers: Rule 10
- Type: security
- Given no user is signed in
- When a visitor opens the Fetch page
- Then the page shows no fetch form and no status, and queues nothing

### QA-037 Two fast Retry clicks
- Covers: Edge Cases
- Type: edge
- Given a task ended in FAILURE
- When the admin clicks Retry twice in under 1 s
- Then only one new task is queued, and no Retry button shows while it is PENDING

### QA-038 Queue down on Retry
- Covers: Failure Modes
- Type: failure
- Given the queue is down and a task ended in FAILURE
- When the admin clicks Retry
- Then the page shows only the queue outage error, not the failure reason, and the old task id stays

### QA-039 Queue down on form submit
- Covers: Failure Modes
- Type: failure
- Given the queue is down and an old task is stored
- When the admin submits source sejm, id DU/2022/9
- Then the page shows only the queue outage error, and Refresh status still shows the old task

### QA-040 Empty id on submit
- Covers: Rule 8
- Type: failure
- Given the form is open
- When the admin submits an empty id
- Then no task is queued

### QA-041 Backend down during polling
- Covers: Edge Cases
- Type: failure
- Given the result backend is unreachable and 10 s passed since queue
- When the page shows the status
- Then the page shows "Task status is not available. Try again later." and no other error

### QA-042 Backend down until 120 s
- Covers: Edge Cases, Rule 6
- Type: failure
- Given the result backend is unreachable and 120 s passed since queue
- When the page shows the status
- Then polling stops

### QA-043 Missing start time
- Covers: Edge Cases
- Type: edge
- Given a PENDING task id is stored with no start time
- When the page shows the status
- Then the page shows "Queued." and treats the elapsed time as 0 s

### QA-044 Expired result
- Covers: Edge Cases
- Type: edge
- Given a task finished 2 days ago and its result expired, and 130 s passed since queue
- When the admin clicks Refresh status
- Then the page shows "No result yet. The task may have expired. Press Refresh status or fetch again."

### QA-045 Revoked task
- Covers: Edge Cases
- Type: edge
- Given a task is in state REVOKED
- When the page shows the status
- Then the page shows only "Fetch failed." and no Retry button

### QA-046 Other non-final state
- Covers: Rule 6
- Type: edge
- Given a task is in state STARTED and 60 s passed since queue
- When the page shows the status
- Then the page shows the state line only and polling goes on

### QA-047 Quality gates and e2e
- Covers: Rule 12
- Type: functional
- Given the change is complete
- When the gates run
- Then ruff check, ruff format --check, pyright, pytest and scripts/e2e.sh pass with no relaxed threshold

# QA Cases: maintenance-batch

### QA-001 Single search within throttle limit succeeds
- Covers: T1 / Edge Case #333 (retyping a search must still work)
- Type: functional
- Given a signed-in user with 0 prior search hits in the current 10-second window
- When the user submits one Documents search query
- Then the search runs and returns results with no throttle rejection message.

### QA-002 Rapid repeated requests past the limit are rejected
- Covers: T1 / Success Metric #333 (throttled user rejected)
- Type: functional
- Given a signed-in user who has already triggered 30 Documents-page store calls (search, paging, approve/reject, confirm/cancel, in any mix) within the last 10 seconds
- When the same user triggers a 31st store call before the 10-second window resets
- Then the page shows "Too many searches in a short time. Try again later." and no query is issued to the database.

### QA-003 Throttle gates the page-entry point, not only the search form
- Covers: T1 / Edge Case #333 (paging, approve/reject, confirm/cancel all re-run the query)
- Type: functional
- Given a user at the 30-hit limit within the 10-second window
- When the user clicks Previous, Next, Approve, Reject, Confirm or Cancel on the Documents page (not the search Apply button)
- Then each of these actions is also rejected with the same throttle message, proving the gate covers every rerun path, not only a fresh search submit.

### QA-004 Throttle check covers the sources call, not just the rows call
- Covers: T1 / Edge Case #333 (`_load_sources` call site)
- Type: functional
- Given a user at the 30-hit limit within the 10-second window, on a page state where `_page()` would call `_load_sources` before `_fetch`
- When the user triggers a rerun
- Then the request is rejected before `_load_sources` runs, so no document-sources query is issued either.

### QA-005 Throttle is keyed per user, not per browser tab
- Covers: T1 / Edge Case #333 (two-tabs bypass closed)
- Type: edge
- Given the same signed-in user ("alice") has used 25 of her 30 allowed hits in tab A within the current window
- When alice opens a second browser tab (tab B) as the same account and issues 6 more Documents searches
- Then the 6th request across both tabs combined (31st total for alice) is rejected, proving the limit is shared across tabs for one actor.

### QA-006 Throttle does not cross tenants or other users
- Covers: T1 / Edge Case #333 (not global)
- Type: functional
- Given user "alice" has exhausted her 30-hit limit in the current window
- When a different signed-in user "bob" issues a Documents search at the same moment
- Then bob's search succeeds normally and is not affected by alice's throttle state.

### QA-007 Redis outage during throttle check fails closed
- Covers: T1 / Edge Case + Failure Mode #333 (RedisError fail-closed)
- Type: failure
- Given Redis is unreachable and `ActorThrottle.hit()` raises a RedisError
- When a signed-in user, who has made no prior requests this window, submits a Documents search
- Then the request is rejected with the fixed message "Search unavailable. Try again later." and no document-list query runs, even though the user is well under the normal 30-hit limit.

### QA-008 Merged query returns correct rows and total for a valid offset
- Covers: T1 / Success Metric #333 (one scan instead of two)
- Type: functional
- Given a Documents list with 50 matching rows for a search term and a page size of 10, requesting page 2 (offset 10)
- When the list query runs
- Then it returns rows 11 through 20 and reports a total of 50, matching what the former two-query (rows + count) implementation would have returned, using one query execution instead of two.

### QA-009 Offset-past-end falls back to a count-only query for correct total
- Covers: T1 / Edge Case #333 (reject shrinks result set past current offset)
- Type: edge
- Given a search previously returned 25 matching rows and the user is viewing page 3 (offset 20, page size 10), then another user rejects enough documents that only 5 matching rows remain
- When the current user's page reruns the same query at offset 20
- Then the merged query returns zero rows with no usable window total, the fallback count-only query reports a total of 5, and `_clamp_page` re-clamps the page to show the last valid page instead of an empty page with a wrong total.

### QA-010 Statement timeout fires on a slow Documents list query
- Covers: T2 / Success Metric #333 (concrete statement_timeout justified against pool size)
- Type: performance
- Given `SET LOCAL statement_timeout = '300ms'` is applied to the Documents list transaction and a query is deliberately forced to run longer than 300ms (via a real PostgreSQL integration test)
- When the query runs past the 300ms mark
- Then PostgreSQL cancels it (SQLSTATE 57014) and the store raises `StoreQueryTimedOutError` instead of returning results or hanging.

### QA-011 Statement timeout does not leak to a later query on the same pooled connection
- Covers: T2 / Technical Constraint #333 (SET LOCAL must not leak)
- Type: failure
- Given a connection pool of size 1 so a single connection is reused, and the first Documents list query on that connection was canceled by the 300ms statement timeout
- When a second, unrelated query that normally takes 500ms runs next on the same reused connection with no timeout set for it
- Then the second query completes normally and is not canceled, proving `SET LOCAL` scope ended with the first transaction.

### QA-012 A legitimate search at current corpus size completes within the timeout
- Covers: T1 / Edge Case #333 (timeout must not abort a legitimate search)
- Type: performance
- Given a Documents table at the current production-like row count with a normal search term
- When a user submits that search
- Then the query completes in under 300ms and returns results without triggering `StoreQueryTimedOutError`.

### QA-013 Each connection's query-time budget stays a small, fixed number of timeout cycles under worst-case contention
- Covers: T1 Technical Plan #333 (5 connections, up to two 300ms query-time cycles each, not 900ms+ serialization)
- Type: performance
- Note: `statement_timeout` bounds each statement's query time, not the whole checkout and not any queueing behind other requests. The common case (a valid offset) runs one statement per checkout (≤300ms of query time); the offset-past-the-result-set corner case runs the merged query then the count-only fallback as two sequential statements on the same checkout (≤600ms of query time). This is a budget on runaway query time per connection, not a measured or provable ceiling on end-to-end wait (checkout/driver overhead and multiple queued requests are not covered by this setting) — this case checks the query-time bound only, not total wait time.
- Given all 5 pooled connections (3 pool + 2 overflow) are simultaneously occupied by Documents list queries, each checkout running up to its worst case (two 300ms-capped statements in the offset-past-end case)
- When a new, 6th request arrives
- Then whichever connection frees first does so within ~600ms of query time (via cancellation or completion), not 900ms+ of query time, before the freed connection becomes available — not a claim about how long the 6th request's own wait ends up being end to end.

### QA-014 Three outcomes are distinguishable in logs: timeout
- Covers: T1 / Success Metric #333 (distinguishable outcomes)
- Type: failure
- Given a Documents list query that is canceled by the statement timeout
- When the failure is logged
- Then the log line reads "documents list timed out: StoreQueryTimedOutError" (or equivalent timeout-specific text), distinct from the throttle message and from the generic failure message.

### QA-015 Three outcomes are distinguishable in logs: throttled
- Covers: T1 / Success Metric #333 (distinguishable outcomes)
- Type: failure
- Given a user exceeds the 30-hit/10-second limit
- When the rejection is logged
- Then the log line reads "documents list throttled" (fixed, greppable text), distinct from the timeout log line and from the generic failure log line.

### QA-016 Three outcomes are distinguishable in logs: other failure
- Covers: T1 / Success Metric #333 (distinguishable outcomes)
- Type: failure
- Given the Documents list query fails for a reason other than the statement timeout or the throttle (for example, a dropped database connection)
- When the failure is logged
- Then the log line reads "documents list failed: <ExceptionTypeName>" (the existing `_read_failed` path), distinct from both the timeout line and the throttled line, so on-call can tell the three apart without reproducing the issue.

### QA-017 Home page loads with zero unallowlisted console 404s for the admin user
- Covers: T6/T7 / Success Metric #358
- Type: functional
- Note: the original success metric was "zero console 404s." T5's live capture found Streamlit's own internal routing probe (`_stcore/health`, `_stcore/host-config`) 404s on direct-URL loads of sub-pages — upstream Streamlit behavior, not a reference this codebase controls (`decision.md`'s Technical Plan for #358, approved by the owner at G1: close as working-as-intended, allowlist exactly these two URLs). This case is scoped to that approved exception.
- Given the demo Docker stack is running and the admin user is signed in
- When the admin opens the Home page
- Then the browser console/network log shows zero 404 responses other than the two allowlisted `_stcore` probe URLs.

### QA-018 Every app page loads with zero unallowlisted console 404s for both roles
- Covers: T6/T7 / Success Metric #358 (all 7 pages, both roles)
- Type: functional
- Note: see QA-017's note — scoped to the same owner-approved allowlist exception for the two known Streamlit-internal probe URLs.
- Given the demo Docker stack is running
- When the admin user and, separately, the demo `user` role each open Home, `/procedures`, `/ask`, `/documents`, `/fetch`, `/failed-tasks` and `/users`
- Then no page produces a 404 response other than the two allowlisted `_stcore` probe URLs, in the browser network log, for either role, on any of the seven pages.

### QA-019 E2E fixture fails a test that still produces a 404
- Covers: T7 / Failure Mode #358 (durable regression check, no silent filtering)
- Type: failure
- Given the autouse e2e fixture is active and a future change reintroduces a request that returns 404 on any page visited by an existing e2e test
- When that e2e test runs
- Then the test fails because of the autouse fixture's response-status check, not because of an assertion inside the test itself.

### QA-020 Suppressing the console error instead of fixing the reference is rejected
- Covers: T6 / Failure Mode #358 (filtering is an explicit non-fix)
- Type: failure
- Given a candidate fix only disables console-error logging or catches the 404 client-side without removing the bad reference
- When this candidate fix is reviewed against the issue's acceptance criteria
- Then it is rejected: the underlying request must stop returning 404, not merely stop being reported.

### QA-021 vector_db references are fully removed from code and living docs
- Covers: T8 / Success Metric #298
- Type: functional
- Given the repository before T8 contains `vector_db`/`VectorDBPlugin`/`vectordb` references in `src/`, `tests/`, `docs/architecture.md`, `src/core/plugins/README.md`, `src/plugins/README.md` and `src/config/plugins.yaml` (including the commented-out example)
- When a case-insensitive search for `vector_db` or `vectordb` is run over those paths after T8, excluding `docs/design/qdrant-store/` and `docs/adr/`
- Then it returns 0 matches.

### QA-022 docs/architecture.md plugin-type count reads "five"
- Covers: T8 / Technical Constraint #298 (five vs six distinction)
- Type: functional
- Given `docs/architecture.md` line 76 previously enumerated "the remaining six plugin types" excluding `relational_db`
- When `vector_db` is removed from that enumerated list
- Then the surrounding text reads "five" plugin types, matching the five protocols that remain in that list (embedding, graph_db, knowledge_source, llm, reranking).

### QA-023 manager.py TYPE_TO_PROTOCOL registers exactly 6 entries
- Covers: T8 / Success Metric #298 (6 vs 5 distinction)
- Type: functional
- Given `manager.py`'s `TYPE_TO_PROTOCOL` previously had 7 entries including `relational_db` and `vector_db`
- When `vector_db`'s entry is removed
- Then `TYPE_TO_PROTOCOL` has exactly 6 entries (the six remaining protocols including `relational_db`), not 5.

### QA-024 FakeVectorDB is removed with no stray import anywhere
- Covers: T8 / Edge Case #298 (any test importing VectorDBPlugin directly)
- Type: edge
- Given `tests/factories/plugins.py` previously defined `FakeVectorDB`, `make_fake_vector_db`, a `FAKE_PLUGINS["vector_db"]` entry and matching `__all__` entries, and other test files imported `VectorDBPlugin` or `FakeVectorDB` directly rather than through `core.plugins.protocols`
- When a full-repo case-insensitive search for `FakeVectorDB` and `VectorDBPlugin` is run after T8
- Then it returns 0 matches in `src/` and `tests/`, and pytest/pyright collection raises no `ImportError`.

### QA-025 test_manager.py multi-type routing test substitutes FakeGraphDB
- Covers: T8 / Technical Plan #298 (substitute FakeGraphDB for FakeVectorDB)
- Type: functional
- Given `test_manager.py`'s `test_load_registers_and_routes` previously used `vector_db`/`FakeVectorDB` as its second type to prove multi-type routing
- When the test is updated to use `FakeGraphDB` as the second type instead
- Then the test still passes and still proves that the plugin manager registers and routes two distinct plugin types correctly.

### QA-026 Commented-out plugins.yaml example is removed even though it never ran
- Covers: T8 / Failure Mode #298 (comment missed by the quality gate)
- Type: edge
- Given `src/config/plugins.yaml` has a commented-out `vector_db`/`QdrantPlugin` example that no test or gate exercises
- When the repo-wide search-and-delete for T8 runs
- Then the commented-out example is removed from `plugins.yaml`, confirmed by the same case-insensitive grep in QA-021 rather than by any pytest/pyright run.

### QA-027 No live config requests vector_db by string key
- Covers: T8 / Failure Mode #298 (dynamic plugin loading risk check)
- Type: edge
- Given the removal of `TYPE_TO_PROTOCOL["vector_db"]` from `manager.py`
- When the application's plugin loader is exercised against the live (uncommented) `plugins.yaml` configuration
- Then no plugin load is attempted for the key `"vector_db"`, since no live, uncommented config entry requests it.

### QA-028 Historical design records and ADRs mentioning VectorDB stay untouched
- Covers: T8 / Technical Constraint #298 (ADR and historical-record exemption)
- Type: functional
- Given `docs/design/qdrant-store/{requirements,decision}.md`, `docs/adr/0001-plugin-architecture.md` and `docs/adr/0014-hardcoded-postgresql.md` mention `VectorDB` as a point-in-time description
- When T8's repo-wide removal runs
- Then these four files are not modified and still contain their original `VectorDB` mentions.

### QA-029 Full quality gate passes with zero errors before PR
- Covers: T9 / Success Metric batch-wide
- Type: functional
- Given T1, T2, T6, T7 and T8 are complete on the branch
- When ruff check, ruff format --check, pyright, `.venv/bin/pytest -m "not integration"`, the Docker integration test profile and `scripts/e2e.sh` are all run on HEAD
- Then every one of them passes with 0 errors.

### QA-030 Missing input: blank search query does not bypass the throttle or crash the page
- Covers: T1 / negative case (bad/missing input)
- Type: edge
- Given a signed-in user at the Documents page
- When the user submits an empty search query
- Then the page either shows all documents (empty query treated as no filter) or a validation message, in either case without crashing, and the request is still subject to the same throttle check as any other request.

### QA-031 Repeated identical Approve action on an already-reviewed document
- Covers: T1 / negative case (repeated action)
- Type: edge
- Given a document has already been approved by the current user
- When the user clicks Approve again on the same document within the throttle window
- Then the action is counted against the throttle like any other store call, and the store either no-ops safely or returns the existing `StoreDocumentRejectedError`/equivalent typed error, not a generic unhandled exception.

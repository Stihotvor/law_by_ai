# Goldfish Review Report

**Target:** `docs/design/maintenance-batch/decision.md` + `docs/design/maintenance-batch/tasks.json` (full files, audited as one unit)

**Standard applied:** `feature-spec-standard.md`

**Review question:** Does the Detailed Implementation table in decision.md, and the task breakdown in tasks.json, actually deliver what requirements.md and brief.md committed to — with no gaps, no internal contradictions, and nothing vague enough for a coder to implement wrong? (Second pass, REVIEW mode, after one prior brainstorm-mode pass.)

## Reviewer Status

| Reviewer | Status |
| --- | --- |
| `egm-design` | completed |
| `egm-implementation-readiness` | completed |

## Severity Breakdown

| Severity | Count |
| --- | --- |
| 🔴 Blocker | 1 |
| 🟡 Major | 8 |
| 🟢 Nit | 3 |

## Prioritized Findings (Blockers -> Major -> Nits)

### No concrete throttle/timeout values or the mandated cost calculation - Severity: Blocker
* **Reviewer Lens:** `egm-design`, `egm-implementation-readiness` (both, independently)
* **Affected Scope:** `decision.md` Technical Plan (#333) and Detailed Implementation table, `src/config/settings.py` row; `tasks.json` T1
* **Discrepancy Description**: requirements.md's Technical Constraints mandates "a concrete timeout value (low hundreds of ms) justified against `POSTGRES_POOL_SIZE` (3) and a worst-case-concurrency calculation, not an arbitrary round number," and its Failure Modes section requires "the concrete `max_hits`/`window_s` default and how to tune it" to be stated. Neither decision.md nor tasks.json gives any number for `statement_timeout`, `max_hits`, or `window_s`. decision.md's settings.py row asserts the timeout is "justified against the existing 3-connection pool" as if the justification already exists, but no math or value appears anywhere. None of requirements.md's own edge cases (timeout too low aborting a legitimate search at current corpus size; a retyped query inside the throttle window still succeeding) can be verified without a concrete number.
* **Rationale & Recommendation**: Pick and state the actual numbers (timeout, `max_hits`, `window_s`) in decision.md's Technical Plan, with the worst-case-concurrency arithmetic shown inline, before this is implementation-ready. This is the single highest-risk gap: every other finding about the throttle assumes a value that doesn't exist yet.

### Merged `count(*) OVER()` query can break `_clamp_page` when the offset lands past the end of the result set - Severity: Major
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** `decision.md` Technical Plan / Detailed Implementation table, `postgres.py` row; `tasks.json` T1 `done_when`
* **Discrepancy Description**: `documents.py`'s `_clamp_page(result.total)` depends on `DocumentPage.total` being correct even when the current page's `rows` is empty (e.g., a reject removes the last row on a page, or a filter shrinks the result set below the current offset — a reachable state per `core/documents.py`'s `MAX_OFFSET`/`check_list_args`). Merging the two queries into one `count(*) OVER()` statement means a query whose `OFFSET` removes every row returns zero rows, and the window-computed total has no row to ride on. Neither the Detailed Implementation table's reasoning column nor tasks.json's T1 `done_when` ("merged query returns the same rows/count as the two-query version did") exercises or acknowledges this case.
* **Rationale & Recommendation**: This is a functional regression risk, not just a performance detail. Either add an explicit fallback path (separate `COUNT(*)` call when the merged query returns zero rows) and name it in the table, or add a `done_when` case that proves clamping still works at an empty-page offset.

### `list_document_sources()` is not actually gated by the throttle, contradicting decision.md's own claim - Severity: Major
* **Reviewer Lens:** `egm-design`, `egm-implementation-readiness` (both, independently, same root cause)
* **Affected Scope:** `decision.md` Overview/Technical Plan ("called immediately before every call to `list_documents`/`list_document_sources`... because all of them reach `_fetch`") and Detailed Implementation table, `documents.py` row ("check inside `_fetch`, before the store call"); `tasks.json` T1
* **Discrepancy Description**: In the real code, `_page()` calls `_load_sources(store)` (which calls `store.list_document_sources()`) as a separate step *before* `_fetch` runs, on every single rerun (paging, approve/reject/confirm/cancel all re-execute `_page()` top to bottom). `list_document_sources` is never invoked from inside `_fetch`. Placing the `ActorThrottle.hit()` check "inside `_fetch`" therefore cannot gate `_load_sources`'s query at all — contradicting both decision.md's own factual claim that both calls reach `_fetch`, and requirements.md's explicit instruction to gate "the query-execution point itself... around the `list_documents`/`list_document_sources` call." tasks.json's T1 `done_when` doesn't test or mention `list_document_sources`, so this gap passes the task's own acceptance check undetected.
* **Rationale & Recommendation**: Name an explicit second call site in the Detailed Implementation table (or a shared helper both `_load_sources` and `_fetch` route through), and extend T1's `done_when` to cover it.

### Throttle-rejection log-line placement is self-contradictory - Severity: Major
* **Reviewer Lens:** `egm-design`, `egm-implementation-readiness` (both, independently, same root cause)
* **Affected Scope:** `decision.md` Overview ("A rejection... does not call the store") vs. Detailed Implementation table, `documents.py` row ("add a structured log line distinguishing throttle-rejected vs. timed-out vs. other failure in the existing `_read_failed` path")
* **Discrepancy Description**: `_read_failed` only runs inside an `except` block after a store call has raised. By the plan's own design, a throttle rejection happens before any store call and never raises into that path, so it cannot flow through `_read_failed`. The instruction to log the throttle-rejected outcome "in the existing `_read_failed` path" is impossible as written.
* **Rationale & Recommendation**: Specify a separate log statement at the `hit()` check site for the throttle-rejected case, distinct from the timed-out/other-failure branching inside `_read_failed`. Don't leave this contradiction for the coder to silently resolve.

### `RedisError` from `ActorThrottle.hit()` has no handling instruction, despite brief.md committing to one - Severity: Major
* **Reviewer Lens:** `egm-implementation-readiness`
* **Affected Scope:** `brief.md` Alternatives Weighed #1 ("`hit()` raises `RedisError`, which the caller must handle by failing safe... rather than failing open"); `decision.md` Detailed Implementation table, `documents.py` row; `tasks.json` T1 `done_when`
* **Discrepancy Description**: The existing precedent in `src/ui/views/users.py` explicitly catches `RedisError` around `ActorThrottle` use and maps it to its own user-facing message. decision.md's instructions for the Documents throttle say nothing about catching `RedisError` specifically, nor whether it should fail safe via the generic `except Exception` path or get its own branch/message like `users.py`. tasks.json's T1 `done_when` never exercises a Redis-unavailable scenario.
* **Rationale & Recommendation**: State explicitly in the Detailed Implementation table how `RedisError` from `.hit()` is caught and what it maps to (reuse the `users.py` pattern or name a deliberate divergence), and add a `done_when` case for it.

### T6's file list prejudges the investigation it depends on, naming files requirements.md already ruled out - Severity: Major
* **Reviewer Lens:** `egm-design`, `egm-implementation-readiness` (both, independently)
* **Affected Scope:** `tasks.json` T6 (`"files": ["src/ui/app.py", ".streamlit/config.toml"]`, `depends_on: ["T5"]`); `decision.md` "What This Gives Up" / Detailed Implementation table ("exact file TBD by the Network-tab capture"); `requirements.md`'s confirmed code search (no `page_icon`, no asset reference in either file)
* **Discrepancy Description**: decision.md is explicit and consistent that the #358 fix location is unknown until T5's live Network-tab capture happens, and requirements.md already ruled out `app.py`'s `set_page_config` call and `.streamlit/config.toml` as the cause. T6 nonetheless hard-codes exactly those two already-ruled-out files. Either the file list is simply wrong, or the "investigation" step is pointless because the answer is predetermined — both read as a spec defect.
* **Rationale & Recommendation**: Set T6's `files` to empty/TBD like T5's, and have T6's description state the list is filled in after T5 completes, matching decision.md's own stated position.

### T7 (404 regression fixture) does not depend on T6 (the fix), so its own `done_when` can be unsatisfiable under the DAG as written - Severity: Major
* **Reviewer Lens:** `egm-implementation-readiness`
* **Affected Scope:** `tasks.json` T6 (`depends_on: ["T5"]`) and T7 (`depends_on: ["T5"]`); T7 `done_when` ("pytest tests/e2e... passes with the new autouse fixture active, and the fixture fails any test whose... status is 404")
* **Discrepancy Description**: T6 and T7 both depend only on T5, not on each other, so the DAG as written permits T7 to run before or in parallel with T6. Per requirements.md, the two 404s fire on every page today; until T6's fix lands, T7's autouse fixture will make the entire existing e2e suite fail. T7's own `done_when` can't pass unless T6 is already done, but nothing enforces that order.
* **Rationale & Recommendation**: Add `T6` to T7's `depends_on` (i.e., `["T5", "T6"]`), or otherwise state the required sequencing explicitly.

### Test file paths in tasks.json don't exist and don't match the repo's established convention - Severity: Major
* **Reviewer Lens:** `egm-design`, `egm-implementation-readiness` (both, independently, consistent findings)
* **Affected Scope:** `tasks.json` T1 `files` (`tests/unit/ui/views/test_documents.py`, `tests/unit/plugins/relational_db/test_postgres.py`), T2 `files` (`tests/integration/relational_db/test_postgres_integration.py`); `decision.md` Detailed Implementation table's own `tests/unit/...` row
* **Discrepancy Description**: Verified against the repo: there is no `tests/unit/ui/views/` subdirectory — the real file is `tests/unit/ui/test_documents_page.py` (flat, different stem). There is no `tests/unit/plugins/relational_db/` directory — Postgres-store unit tests are split flat across files like `tests/unit/plugins/test_postgres_document_review.py` (and others), none named `test_postgres.py`. There is no `tests/integration/relational_db/` directory — the real Documents-list integration coverage is `tests/integration/test_documents_list.py`, and a separate `tests/integration/plugins/test_postgres.py` also exists. decision.md's own table correctly hedges with "wherever... already unit-tested," but tasks.json commits to concrete, wrong paths — worse than the acknowledged vagueness, since a coder following tasks.json literally would create new, wrongly-located test files instead of extending the real ones.
* **Rationale & Recommendation**: Correct tasks.json's `files` entries to the real paths (`tests/unit/ui/test_documents_page.py`, the relevant `tests/unit/plugins/test_postgres_*.py` file(s), `tests/integration/test_documents_list.py`), and tighten decision.md's own placeholder row to match (see related Nit below).

### Per-tenant counter mandated by requirements.md is dropped by decision.md without reconciling requirements.md - Severity: Major
* **Reviewer Lens:** `egm-design`, `egm-implementation-readiness` (both, independently)
* **Affected Scope:** `requirements.md` Technical Constraints ("Add a structured log field or a distinct exception subtype... plus a per-tenant counter for each"); `decision.md` "What This Gives Up" ("No per-tenant metric for timeout/throttle events... out of proportion..."); `decision.md` "Reconciliation with the Brief"
* **Discrepancy Description**: requirements.md's Technical Constraints explicitly commits to a per-tenant counter per outcome (timeout/throttle/other-failure); decision.md cuts this (reasonably, given `observability/` is empty and OTel lands with a later issue) but frames it only under "what this gives up," never as a flagged deviation from a requirements.md commitment needing explicit owner sign-off at the design gate. decision.md's "Reconciliation" section checks agreement against brief.md only — requirements.md itself is never reconciled, and requirements.md's own Success Metrics bullet for #333 only asks for distinguishable logging (no counter), so there is an unresolved internal tension inside requirements.md itself that decision.md silently resolves in the lenient direction instead of surfacing it.
* **Rationale & Recommendation**: Either update requirements.md in place (the same way the #298 reference-count and ActorThrottle corrections were folded back from the first brainstorm pass), or explicitly flag this cut as a G1-level question for the owner rather than only noting it under "gives up."

### Nit: T5 is the only task missing the `"agent"` field - Severity: Nit
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** `tasks.json` T5
* **Discrepancy Description**: Every other task (T1-T4, T6-T9) has an `"agent"` key (`python-lead` or `git-agent`); T5 — the live browser Network-tab capture — has none. Plausibly intentional since it's a manual/human step, but the schema doesn't say so.
* **Rationale & Recommendation**: Add a one-line clarification (e.g., `"agent": "human"` or a comment) rather than leaving the omission silent.

### Nit: New `StoreQueryTimedOutError` isn't mentioned for `postgres.py`'s `__all__` - Severity: Nit
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** `decision.md` Detailed Implementation table, `postgres.py` row
* **Discrepancy Description**: decision.md says the new exception should be named like `StoreDocumentNotFoundError`/`StoreDocumentRejectedError`, both of which are re-exported in `postgres.py`'s `__all__`. The table doesn't say to add the new exception there too.
* **Rationale & Recommendation**: Add "export it in `__all__`" to the table row to keep it consistent with its siblings.

### Nit: Detailed Implementation table's test-path placeholder is the only vague row, and is itself wrong once resolved - Severity: Nit
* **Reviewer Lens:** `egm-implementation-readiness`
* **Affected Scope:** `decision.md` Detailed Implementation table, `tests/unit/...` row
* **Discrepancy Description**: Every other row in the table names an exact file; this one says "wherever... already unit-tested," the only vague entry in an otherwise concrete table — and, per the Major finding above on tasks.json's test paths, the concrete paths that do exist in tasks.json are themselves wrong. Minor on its own, but compounds that finding.
* **Rationale & Recommendation**: Resolve together with the test-file-paths Major finding above — name the real files directly in the table instead of a placeholder.

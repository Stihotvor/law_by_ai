# Goldfish Review Report — ROUND 2

**Target:** `docs/design/maintenance-batch/decision.md` + `docs/design/maintenance-batch/tasks.json` (full files, audited as one unit)

**Standard applied:** `feature-spec-standard.md`

**Review question:** Did round 2's edits actually fix round 1's 1 Blocker / 8 Major / 3 Nit findings (verified against the real code and repo, not just nearby prose changes), and did those fixes introduce any new gap?

## Reviewer Status

| Reviewer | Status |
| --- | --- |
| `egm-design` | completed |
| `egm-implementation-readiness` | completed |

## Round 1 Findings — Disposition (both reviewers independently verified against real code/repo)

| # | Round 1 Finding | Severity (R1) | Status (R2) | Evidence |
| --- | --- | --- | --- | --- |
| 1 | No concrete throttle/timeout values or worst-case-concurrency calculation | Blocker | **Fixed** (new concern on the math itself — see Major N1 below) | decision.md states `max_hits=10`/`window_s=10`, `statement_timeout='300ms'`, and an explicit "three concurrent worst-case 300ms queries can serialize for up to 900ms" calculation. Numbers now exist and are repeated consistently in tasks.json/settings.py row. |
| 2 | Merged `count(*) OVER()` query breaks `_clamp_page` when offset lands past the result set | Major | **Fixed** | decision.md states an explicit fallback: "falls back to a second, `count(*)`-only query solely to recover the total for clamping" for that one corner case; reflected in the Detailed Implementation table and T1's `done_when`. |
| 3 | `list_document_sources()` not actually gated by the throttle (placed "inside `_fetch`") | Major | **Fixed, verified against real code** | Both reviewers independently read `documents.py`'s real `_page()`: order is `store = _store_or_stop()` → `_load_sources(store)` → `_filter_form` → `_fetch(store, sources)`. decision.md now places the check "once, right after `store = _store_or_stop()` and before either call," which does precede both store calls as the real code is written. |
| 4 | Throttle-rejection log line claimed to reuse `_read_failed` (impossible, since rejection never raises) | Major | **Fixed** | decision.md: a miss "logs via a new `_throttled()` helper (parallel to, but distinct from, `_read_failed`...)". No remaining claim of reuse. |
| 5 | `RedisError` from `ActorThrottle.hit()` has no handling instruction | Major | **Fixed** | decision.md specifies: caught explicitly, mapped to a fixed "Search unavailable. Try again later." message, mirroring `users.py`'s real `RedisError` → `_LIMIT_DOWN` pattern (fail closed). Also in T1's `done_when`. |
| 6 | T6's file list hard-codes `app.py`/`.streamlit/config.toml`, already ruled out by requirements.md | Major | **Fixed** | tasks.json T6: `"files": []`, matching T5's TBD pattern and decision.md's own "TBD by T5" row. |
| 7 | T7 (404 regression fixture) doesn't depend on T6 (the fix) | Major | **Fixed** | tasks.json T7: `"depends_on": ["T5", "T6"]`. |
| 8 | Test file paths in tasks.json don't exist / don't match repo convention | Major | **Fixed, verified by Glob (not guessed)** | `tests/unit/ui/test_documents_page.py`, `tests/unit/plugins/test_postgres_document_review.py`, `tests/integration/test_documents_list.py` (T1/T2) and `tests/e2e/conftest.py` plus all five e2e test files (T7) all confirmed to exist. |
| 9 | Per-tenant counter mandated by requirements.md silently dropped | Major | **Fixed** | decision.md's "What This Gives Up" now carries an explicit "G1 question for the owner" naming the cut and inviting owner override, rather than only appearing under "gives up." (Reconciliation section title still names only brief.md, not requirements.md, but the substantive G1 flag is present — both reviewers judged this satisfies the recommended remedy.) |
| Nit A | T5 missing `"agent"` field | Nit | **Fixed** | tasks.json T5 now has `"agent": "elephant (direct browser capture, not delegated)"`. |
| Nit B | `StoreQueryTimedOutError` not mentioned for `__all__` | Nit | **Fixed** | Table row: "added to `postgres.py`'s `__all__` alongside the store's existing `StoreDocumentNotFoundError`/`StoreDocumentRejectedError`." |
| Nit C | Test-path placeholder row vague, and the resolved paths were wrong anyway | Nit | **Fixed** | Table now names the real, Glob-verified files directly; no placeholder remains. |

**All 9 round-1 findings (1 Blocker + 8 Major) and all 3 Nits are genuinely fixed with verifiable text and/or against the real codebase — not superficial rewording near the flagged spot.** None is reintroduced.

## Severity Breakdown — NEW Findings (fresh full read, round 2)

| Severity | Count |
| --- | --- |
| 🔴 Blocker | 0 |
| 🟡 Major | 5 |
| 🟢 Nit | 4 |

## Prioritized Findings (new issues surfaced by round 2's own fixes)

### Worst-case-concurrency arithmetic is unsound as stated, and ignores `POSTGRES_MAX_OVERFLOW` - Severity: Major
* **Reviewer Lens:** `egm-design`, `egm-implementation-readiness` (both, independently, same root cause)
* **Affected Scope:** `decision.md` Technical Plan, the `SET LOCAL statement_timeout` sentence ("with `POSTGRES_POOL_SIZE=3`, three concurrent worst-case 300ms queries can serialize for up to 900ms before the pool frees a connection for another request")
* **Discrepancy Description**: The math doesn't follow from its own premise. If three queries are genuinely concurrent (one per pool connection), all three finish around the same ~300ms mark in the worst case, so a fourth waiting request should wait up to ~300ms for a connection to free — not 900ms. 900ms (3×300ms) would only bound a *sequential* queue of waiters behind one connection, a different, unstated scenario that contradicts the sentence's own word "concurrent." Separately, the calculation only considers `POSTGRES_POOL_SIZE` (3) and ignores `POSTGRES_MAX_OVERFLOW` (confirmed in `src/config/settings.py`, default 2), which brings real burst capacity to 5 connections, understating available concurrency. `PostgreSQLStore.initialize` also already sets `pool_timeout=30s` (confirmed), a stronger, uncited, independent bound on how long a caller waits — undermined rather than supported by the shaky 900ms figure. Round 1's Blocker demanded a timeout "justified against `POSTGRES_POOL_SIZE` (3) and a worst-case-concurrency calculation" — a number now exists, but the calculation backing it doesn't hold up on inspection, risking the same Blocker resurfacing.
* **Rationale & Recommendation**: Rework the arithmetic — state the actual queueing model (pool_size, max_overflow, arrival pattern, whether overflow connections count), and either derive a number that follows from it, or drop the 900ms claim and cite the existing `pool_timeout=30s` as the real, already-enforced bound.

### Correctly-placed throttle now plausibly rejects routine single-admin document review, not just search abuse - Severity: Major
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** `decision.md` Technical Plan (#333) and Detailed Implementation table, `documents.py` row; `tasks.json` T1
* **Discrepancy Description**: Because the throttle check now correctly gates every full rerun of `_page()` (round-1 fix #3 above, verified against real code), it also fires on every Approve/Reject click (`_start` → `st.rerun()`), every Confirm/Cancel click, every Previous/Next click, and every clamp-triggered rerun — not only fresh searches. Approving or rejecting one document costs two reruns (start + confirm), each consuming one of the 10-hits-per-10-seconds budget. An admin triaging even a handful of documents in quick succession — a legitimate workflow, not the search-repetition abuse #333 targets — can plausibly exhaust `max_hits=10` and be hard-rejected with "fail closed." decision.md never distinguishes "repeated search" from "ordinary multi-click review workflow" when sizing `max_hits`/`window_s`, even though the fix now makes this consequence real (the round-1 draft's misplaced check never actually gated this path, so the consequence was latent until now).
* **Rationale & Recommendation**: Either size `max_hits`/`window_s` with the review-workflow step count in mind and show that math too, or scope the throttle increment to reruns that actually re-issue a search (changed query/offset/filter), not every page-entry rerun regardless of cause.

### Overview's "each is its own task and its own commit" is contradicted by tasks.json's own structure, with no commit-boundary instruction anywhere - Severity: Major
* **Reviewer Lens:** `egm-implementation-readiness`
* **Affected Scope:** `decision.md` Overview ("Each is its own task and its own commit"); `requirements.md` Technical Constraints ("One commit per issue in the final PR... so an incident bisect or revert touches only the one change responsible"); `tasks.json` T1/T2 (#333 split across two tasks), T5/T6/T7 (#358 split across three tasks)
* **Discrepancy Description**: decision.md's own Overview sentence asserts one task = one commit per issue, but tasks.json splits #333 into T1 (code) and T2 (Docker integration test) and splits #358 into T5 (manual capture, no files), T6 (the fix) and T7 (the e2e fixture). Nothing in tasks.json's schema (no `commit` field, no squash instruction) tells whoever executes these tasks whether they must land as one commit per issue or may land as separate ones. Executed literally task-by-task, this produces more than one commit per issue, directly violating requirements.md's explicit "one commit per issue" constraint and its bisect/revert rationale.
* **Rationale & Recommendation**: Either add an explicit "squash before PR" instruction per issue, or restate in decision.md that multiple tasks for one issue land in one commit, and name the task where that squash happens (e.g., inside T9).

### T9's batch-wide quality gate never checks the one-commit-per-issue / PR-body Success Metric it is named for - Severity: Major
* **Reviewer Lens:** `egm-implementation-readiness`
* **Affected Scope:** `tasks.json` T9 `done_when`; `requirements.md` Success Metrics ("one PR with `Closes #333`, `Closes #358`, `Closes #298`, one commit per issue")
* **Discrepancy Description**: T9's `done_when` only asserts `ruff check`, `ruff format --check`, `pyright`, and the full pytest suite pass. It never checks "one commit per issue" or "PR body closes all three issues" — part of the very Success Metrics bullet T9 is titled after ("Batch-wide quality gate before PR"). Since T9 is the last gate before the PR opens and nothing else in the DAG checks commit structure, this property goes entirely unverified.
* **Rationale & Recommendation**: Add an explicit check to T9's `done_when` (e.g., `git log --oneline main..HEAD` shows exactly 3 commits, one per issue, and the PR body contains all three `Closes` lines).

### The "structured log field" distinguishing timeout/throttled/other-failure is committed to but never named - Severity: Major
* **Reviewer Lens:** `egm-implementation-readiness`
* **Affected Scope:** `decision.md` Technical Plan ("Both the throttle rejection and the timeout get their own structured log line (a label field, no new metrics system...)"); `requirements.md` Failure Modes ("without a distinct log field or exception subtype per outcome, on-call can't tell... apart without reproducing it"); `tasks.json` T1 `done_when` ("the three outcomes... log or raise distinguishably")
* **Discrepancy Description**: The whole point of this requirement is that on-call can query logs by outcome without reproducing the bug. decision.md commits to "a label field" existing but never names the field (e.g. `outcome=`) or its three values (e.g. `throttled`/`timed_out`/`other_failure`). Left this vague, a coder implementing the throttle-rejection log line, the `StoreQueryTimedOutError` catch, and the generic `except Exception` branch in `_read_failed` could each invent a different field name or value — defeating the on-call goal just as surely as having no field at all. T1's `done_when` ("log or raise distinguishably") is correspondingly unverifiable as a precise assertion without a named schema.
* **Rationale & Recommendation**: Name the exact field and its three values in the Detailed Implementation table.

### Nit: Over-limit (non-`RedisError`) rejection message text is never specified - Severity: Nit
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** `decision.md` Technical Plan / Detailed Implementation table, `documents.py` row
* **Discrepancy Description**: decision.md gives the exact literal text for the `RedisError` fail-closed case ("Search unavailable. Try again later.") but never states the literal copy `_throttled()` shows for the ordinary over-limit case (`hit()` returning `False`) — unlike the file's own convention of named literal constants (`_UNREADABLE`, `_BAD_QUERY`, `_NO_ROWS`) and unlike `users.py`'s `UserCreateThrottledError` precedent.
* **Rationale & Recommendation**: Name the exact fixed string for the over-limit case alongside the `RedisError` one.

### Nit: Settings-pattern citation points to a less-analogous precedent - Severity: Nit
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** `decision.md` Detailed Implementation table, `src/config/settings.py` row ("following the existing `_int_at_least`/env-var pattern used by `POSTGRES_POOL_SIZE` etc.")
* **Discrepancy Description**: The more directly analogous existing settings — the sibling `ActorThrottle` settings `USER_CREATE_MAX`/`USER_CREATE_WINDOW_SECONDS` — actually use the `_positive` helper, not `_int_at_least` (confirmed in `settings.py`). Citing `POSTGRES_POOL_SIZE` (an unrelated pool-sizing setting) when a closer rate-limit sibling exists and uses a different helper leaves ambiguous which helper the new throttle settings should use.
* **Rationale & Recommendation**: Cite `USER_CREATE_MAX`/`USER_CREATE_WINDOW_SECONDS` instead, or state explicitly why `_int_at_least` is preferred despite the sibling using `_positive`.

### Nit: `SET LOCAL`'s scope across the merged query and its fallback query is implicit, not stated - Severity: Nit
* **Reviewer Lens:** `egm-implementation-readiness`
* **Affected Scope:** `decision.md` `postgres.py` row ("wrap the query in `SET LOCAL statement_timeout = '300ms'`")
* **Discrepancy Description**: It's a reasonable inference that one `SET LOCAL` (transaction-scoped) at the top of `list_documents`'s transaction also covers the fallback `count(*)`-only query, since both execute in the same transaction. But the table's singular "wrap the query" doesn't say this explicitly, leaving a coder to either duplicate the call (harmless) or assume coverage without verifying it (correct, but unstated).
* **Rationale & Recommendation**: Add one sentence confirming both statements share the one `SET LOCAL`-scoped transaction.

### Nit: Inconsistent precision of the Docker test-suite command between T2 and T9 - Severity: Nit
* **Reviewer Lens:** `egm-implementation-readiness`
* **Affected Scope:** `tasks.json` T2 `done_when` ("`docker compose --profile test -f docker/docker-compose.yml run --rm test`") vs. T9 `done_when` ("`docker compose --profile test run`")
* **Discrepancy Description**: T9's parenthetical drops the `-f docker/docker-compose.yml` flag and the `--rm test` service name that T2 states precisely (both confirmed against the real `docker/docker-compose.yml`). Harmless if the reader infers the same command, but it's the only command in the file stated two different ways.
* **Rationale & Recommendation**: Make T9's command text match T2's exactly.

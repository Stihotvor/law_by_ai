# Goldfish Review Report — specs/ ROUND 1 (cap 2)

**Target:** `docs/design/maintenance-batch/specs/T1.md` through `T9.md` (full files)

**Standard applied:** `implementation-readiness-standard.md`

**Review question:** Does each spec carry forward the now-final `decision.md`/`tasks.json` faithfully and completely, with zero design decisions left to the implementer, and do its claims about the real codebase hold up against the actual source and test files?

## Reviewer Status

| Reviewer | Status |
| --- | --- |
| `egm-implementation-readiness` | completed |
| `egm-codebase-details` | completed |

Both reviewers read all 9 specs in full, `requirements.md`/`brief.md`/`decision.md`/`tasks.json` as settled background (per instruction, neither re-raised findings already resolved in `review-decision{,-r2,-r3}.md`), and the real source/test files listed in the task brief. Both explicitly confirmed T3, T4, T5, T6 have zero findings — these tasks are non-code (GitHub issues, manual browser capture) or appropriately scoped and faithfully carry forward the decision.

## Severity Breakdown

| Spec | Blocker | Major | Nit |
| --- | --- | --- | --- |
| T1 | 1 (shared with T2) | 5 | 2 |
| T2 | 1 (shared with T1) | 2 | 0 |
| T3 | 0 | 0 | 0 |
| T4 | 0 | 0 | 0 |
| T5 | 0 | 0 | 0 |
| T6 | 0 | 0 | 0 |
| T7 | 0 | 1 | 0 |
| T8 | 0 | 4 | 1 |
| T9 | 1 | 0 | 0 |
| **Total (deduplicated)** | **2** | **12** | **3** |

## Prioritized Findings (Blockers → Major → Nits)

### T1/T2 shared: the `postgres.py` query merge breaks two pre-existing, currently-passing tests that neither spec mentions fixing - Severity: Blocker
* **Reviewer Lens:** `egm-implementation-readiness` + `egm-codebase-details` (independently, same root cause)
* **Affected Scope:** `specs/T1.md` Technical Approach (merge bullets); `specs/T2.md` Technical Approach; real files `tests/integration/test_documents_list.py:244-259` (`test_row_statement_selects_no_content`), `tests/unit/plugins/test_postgres_document_review.py:85-106` (`_FakeSession.execute`, `test_list_rows_stmt_selects_summary_columns_without_content`, `test_list_documents_sets_shared_and_hides_tenant`).
* **Discrepancy Description**: Once `_list_rows_stmt`/`_list_count_stmt` merge into one statement with a `count(*) OVER()` window column, the merged statement for a valid offset contains both `legal_document` and the substring `count(`.
  - `test_row_statement_selects_no_content` isolates the "rows" statement with `"legal_document" in s and "count(" not in s.lower()` — after the merge this filter matches nothing, so `assert row_stmts` / `assert plain_rows` fail.
  - `_FakeSession.execute()` in the unit test file dispatches on `"count(" in sql` to pick between a `.scalar_one()`-only return and an `.all()`-only return — a two-statement assumption the merge removes for the common path, causing an `AttributeError`.
  Neither T1 (which owns `test_postgres_document_review.py`) nor T2 (which owns `test_documents_list.py`) states that these specific pre-existing tests must be reworked, nor which task owns the rework. This is also tangled with a real open design choice neither spec resolves: is `_list_rows_stmt` modified in place (breaking its own three direct unit tests' column-list assertions), or does a new function carry the merged shape while `_list_rows_stmt`/`_list_count_stmt` are kept only for the fallback path?
* **Rationale & Recommendation**: Add an explicit bullet to T1 (or T2, whichever owns the final state of each file) naming these two tests by name and stating how each must change, and pin down whether `_list_rows_stmt` is modified in place or superseded by a new function. Without this, a coder following either spec literally ships a change that fails tests the spec never told them existed.

### T9: the batch-wide gate command never actually runs T7's e2e fixture, so the "durable signal" this batch exists to add is unverified at the final gate - Severity: Blocker
* **Reviewer Lens:** `egm-implementation-readiness`
* **Affected Scope:** `specs/T9.md` Technical Approach (claims `docker compose --profile test -f docker/docker-compose.yml run --rm test` "covers ... T2's new case and T7's new fixture"); real files `docker/docker-compose.yml` (`test` service/profile), `docker/docker-compose.e2e.yml`, `scripts/e2e.sh`.
* **Discrepancy Description**: The `test` service (profile `test`) runs plain `pytest -q -p no:cacheprovider` with no `E2E_BASE_URL`, no dependency on `app`, and no Playwright — it is not the e2e harness. The real e2e harness is the separate `docker-compose.e2e.yml` service, normally launched via `scripts/e2e.sh`, which T9 never mentions. As written, T9's gate silently never re-verifies T7's new autouse 404 fixture before the PR opens — exactly the check `requirements.md` calls out by name as needing to be "a durable, re-checkable signal," not a one-time manual fix.
* **Rationale & Recommendation**: Add an explicit T9 step that runs `scripts/e2e.sh` (or the `docker-compose.e2e.yml` `e2e` service directly) alongside the `--profile test` run, and update the `done_when`/acceptance text to name both commands.

### T1: SQLSTATE 57014 detection mechanism is unspecified, ignoring an existing in-repo precedent - Severity: Major
* **Reviewer Lens:** `egm-implementation-readiness` + `egm-codebase-details` (merged)
* **Affected Scope:** `specs/T1.md` Technical Approach, `StoreQueryTimedOutError` bullet.
* **Discrepancy Description**: The app uses `postgresql+psycopg://` (psycopg3). T1 says only "catch the DB's cancellation (SQLSTATE 57014) and re-raise it," naming neither the wrapping SQLAlchemy exception class (`OperationalError`) nor the psycopg3 attribute (`sqlstate`, not psycopg2's `pgcode`). The repo already has a twice-used precedent for exactly this: `_sqlstate()` in `src/plugins/relational_db/answers.py:57-59` and `src/plugins/relational_db/failed_tasks.py:50-52` (`getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)`), which T1 never cites.
* **Rationale & Recommendation**: Name the exact exception class and attribute to check, or instruct reuse of the existing `_sqlstate()`-style helper pattern from `answers.py`/`failed_tasks.py`.

### T1: `StoreQueryTimedOutError`'s base class is unspecified, risking silent misrouting into the wrong UI error branch - Severity: Major
* **Reviewer Lens:** `egm-implementation-readiness`
* **Affected Scope:** `specs/T1.md` Technical Approach, `StoreQueryTimedOutError` definition; real file `src/ui/views/documents.py` (`_fetch`'s `except ValueError` clause, preceding the generic `except Exception: _read_failed(exc)`).
* **Discrepancy Description**: `_fetch` already has a typed `except ValueError` branch before its catch-all. If `StoreQueryTimedOutError` ends up a `ValueError` subclass (plausible, since this same function already raises plain `ValueError` for bad arguments), a timeout would be silently routed into the "Search text is not valid" branch instead of the timeout branch — defeating the task's own stated goal of distinguishing the three outcomes. The two existing precedents in the file (`StoreDocumentNotFoundError(KeyError)`, `StoreDocumentRejectedError(Exception)`) don't agree on one base class to copy.
* **Rationale & Recommendation**: State the exact base class for `StoreQueryTimedOutError` (e.g., plain `Exception`, explicitly not `ValueError`) and state exactly where it is caught: a new `except StoreQueryTimedOutError` clause in `_fetch()` before the catch-all, or an `isinstance` branch inside the shared `_read_failed()` helper (used by 3 other call sites that can never raise it). Also note `documents.py`'s existing import line needs `StoreQueryTimedOutError` added alongside `StoreDocumentNotFoundError`.

### T1: `SET LOCAL statement_timeout` mechanics across the merged query and its fallback are underspecified - Severity: Major
* **Reviewer Lens:** `egm-implementation-readiness`
* **Affected Scope:** `specs/T1.md` Technical Approach, `SET LOCAL` bullet; real file `src/plugins/relational_db/postgres.py` (`list_documents` currently opens `with Session(self._engine) as session:` with no explicit `.begin()`, unlike `approve`/`reject` which use `session.begin()`).
* **Discrepancy Description**: `decision.md` states both the merged query and the fallback count run "inside the same session/transaction" so one `SET LOCAL` bounds both. T1 presents "merge the scans," "handle the offset-past-end fallback," and "wrap in `SET LOCAL`" as three independent bullets without restating that the fallback must reuse the same session (not a fresh `Session(self._engine)`), and without stating `SET LOCAL` must execute first, inside an explicit transaction. Separately, Postgres `SET`/`SET LOCAL` don't support bind-parameter substitution the way `SELECT` does — the configured timeout value must be string-interpolated into the SQL text at runtime, which T1 never states (it writes the literal `'300ms'` as if it were static).
* **Rationale & Recommendation**: Spell out the exact session/transaction structure (one `session.begin()`, `SET LOCAL` executed first, both the merged query and fallback query run inside it) and name the safe mechanism for getting the configured timeout value into the `SET LOCAL` string (e.g., a validated int formatted into the SQL text, never raw user input).

### T1: no test-doubling strategy specified for the new Redis/`ActorThrottle` test cases - Severity: Major
* **Reviewer Lens:** `egm-implementation-readiness`
* **Affected Scope:** `specs/T1.md` Definition of Done; real file `tests/unit/ui/test_documents_page.py`.
* **Discrepancy Description**: This `AppTest`-based suite's only existing fake pattern is patching `ui.components.auth._store`. There is no precedent in this file for faking Redis or `ActorThrottle`. T1 asks for a throttle-rejection case and a `RedisError` fail-closed case but never states whether to patch `ui.components.auth.get_redis`, patch `ActorThrottle.hit` directly, or introduce a fake Redis client class.
* **Rationale & Recommendation**: Name the exact patch target and pattern to use for both new test cases.

### T2: test mechanism for forcing the timeout to fire leaves two alternatives instead of picking one - Severity: Major
* **Reviewer Lens:** `egm-implementation-readiness`
* **Affected Scope:** `specs/T2.md` Technical Approach ("... for example with `pg_sleep` injected into the query path, or a test fixture that lowers the timeout setting").
* **Discrepancy Description**: Per the zero-decision rule, presenting two alternative mechanisms with "for example... or..." leaves a real implementation choice open.
* **Rationale & Recommendation**: Pick one concrete approach and state it precisely (e.g., monkeypatch the timeout setting down to 1ms and inject a `pg_sleep(0.05)` into the predicate via a named test-only hook).

### T2: the "timeout does not leak to later queries on the same connection" assertion has no stated mechanism to guarantee connection reuse - Severity: Major
* **Reviewer Lens:** `egm-implementation-readiness`
* **Affected Scope:** `specs/T2.md` Acceptance Criteria.
* **Discrepancy Description**: `list_documents()` opens its own `Session(self._engine)` per call; SQLAlchemy's `QueuePool` doesn't guarantee the same physical connection is handed to a second, independent call. The spec states the assertion but not how to force the precondition it depends on.
* **Rationale & Recommendation**: State the concrete mechanism (e.g., configure the test engine/pool with `pool_size=1` so only one connection exists, or explicitly reuse one `Connection` across both statements).

### T7: the literal acceptance command does not match how the e2e suite actually runs - Severity: Major
* **Reviewer Lens:** `egm-implementation-readiness`
* **Affected Scope:** `specs/T7.md` Definition of Done / Acceptance Criteria ("`pytest tests/e2e` ... passes," carried verbatim from `tasks.json`'s T7 `done_when`).
* **Discrepancy Description**: The e2e suite requires the dedicated `docker-compose.e2e.yml` `e2e` service with `E2E_BASE_URL` and other env vars set (normally via `scripts/e2e.sh`). A bare `pytest tests/e2e` run outside that harness fails immediately at the session-scoped autouse `stack_url` fixture (`pytest.fail("stack not ready: E2E_BASE_URL is not set")`).
* **Rationale & Recommendation**: Name `scripts/e2e.sh` (or the `docker-compose.e2e.yml` `e2e` service) explicitly as the command to run, not the bare `pytest tests/e2e` invocation.

### T8: `tests/factories/plugins.py`'s `FAKE_PLUGINS` dict entry is missing from the removal checklist, breaking module import - Severity: Major
* **Reviewer Lens:** `egm-codebase-details` (also independently noted as a Nit by `egm-implementation-readiness`)
* **Affected Scope:** `specs/T8.md` Technical Approach, `tests/factories/plugins.py` bullet; real file `tests/factories/plugins.py:119-127` (`FAKE_PLUGINS: dict[str, type] = {..., "vector_db": FakeVectorDB, ...}`), consumed by `tests/fixtures/plugins.py:26`.
* **Discrepancy Description**: T8 names only `FakeVectorDB`, `make_fake_vector_db`, and their `__all__` entries for removal, omitting the `FAKE_PLUGINS["vector_db"]` dict entry. Deleting the class while leaving this entry raises a `NameError` at module load, breaking collection of the whole file (and anything that imports it, e.g. `test_manager.py`/`test_plugins.py` via the `fake_plugins_module` fixture).
* **Rationale & Recommendation**: Add the `FAKE_PLUGINS` dict entry to T8's explicit removal list. (Note: the literal string `vector_db` in this dict would still be caught by T8's own grep-based Definition of Done, so this is recoverable at the gate — but naming it explicitly avoids a wasted collection-failure cycle.)

### T8: `test_manager.py`'s multi-type coverage assertion is lost when `vector_db` is removed, with no substitute named - Severity: Major
* **Reviewer Lens:** `egm-codebase-details`
* **Affected Scope:** `specs/T8.md` Technical Approach; real file `tests/unit/plugins/test_manager.py:41-61` (`test_load_registers_and_routes`).
* **Discrepancy Description**: This file exercises only two plugin types anywhere: `relational_db` (throughout) and `vector_db` (only in `test_load_registers_and_routes`, specifically to prove the manager routes more than one type from a single registry in one test). `decision.md`/T8's claim "parametrized tests exercise all seven protocols today; six remain after this" holds for `test_protocols.py` and `test_plugins.py` but not for this file. Simply deleting the `vector_db` entries leaves this test exercising only `relational_db`, silently dropping its "handles multiple types" assertion.
* **Rationale & Recommendation**: T8 must name a substitute second type (e.g. `graph_db`) for `test_load_registers_and_routes` to keep its multi-type assertion meaningful, not just delete the `vector_db` lines.

### T8: `docs/architecture.md:76`'s corrected count is wrong — the task text says "six," the real fix needs "five" - Severity: Major
* **Reviewer Lens:** `egm-codebase-details`
* **Affected Scope:** `specs/T8.md` Technical Approach (docs/architecture.md bullet); real file `docs/architecture.md:76` ("The remaining **six** plugin types (`VectorDB`, `GraphDB`, `KnowledgeSource`, `Embedding`, `LLM`, `Reranking`) are **deprecated** per ADR-0014").
* **Discrepancy Description**: Line 76 today already says "six" (counting `VectorDB` as one of them). After removing `VectorDB` from the list, the correct remaining count at this specific line is **five**, not six. T8's own text ("six protocols remain documented, not seven") conflates this with a different count from a different file — `manager.py`'s `TYPE_TO_PROTOCOL` dict genuinely has 7 keys today including `relational_db`, which is a distinct number from this line's "six plugin types" (which already excludes `relational_db`, since it isn't deprecated). Followed literally, an implementer could leave the line reading "six plugin types" with only five names listed — a self-contradiction in the exact document this task exists to make accurate.
* **Rationale & Recommendation**: Correct T8's instruction for this specific line to change "six" → "five," distinct from the "seven→six" framing that correctly applies only to `manager.py`'s `TYPE_TO_PROTOCOL`.

### T8: `docs/adr/0001-plugin-architecture.md` and `docs/adr/0014-hardcoded-postgresql.md` contain live `VectorDB` mentions outside T8's reference list, and the grep-based Definition of Done doesn't search `docs/adr/` either - Severity: Major
* **Reviewer Lens:** `egm-codebase-details`
* **Affected Scope:** `specs/T8.md` reference list / Definition of Done; real files `docs/adr/0001-plugin-architecture.md:9-11,24-26`, `docs/adr/0014-hardcoded-postgresql.md:9-12`.
* **Discrepancy Description**: Both ADRs mention "seven protocol-based plugin types (`RelationalDB`, `VectorDB`, `GraphDB`...)." Only `docs/design/qdrant-store/{requirements,decision}.md` is named exempt; these two ADRs are neither in T8's reference list nor in the exemption. `requirements.md`'s own success metric says 0 references should remain "in any other living doc" beyond the one named exemption — but T8's grep command (`grep -rn 'vector_db\|VectorDBPlugin' src tests docs/architecture.md src/core/plugins/README.md src/plugins/README.md src/config/plugins.yaml`) never searches `docs/adr/`, so this gap wouldn't even be caught by the stated Definition of Done.
* **Rationale & Recommendation**: Either add these two ADRs to T8's reference list (with the specific lines to edit) or explicitly extend the "historical record, exempt" reasoning already applied to `qdrant-store` to cover them — and state that decision, don't leave it an unstated assumption. If exempt, the grep command's scope is fine as-is; if not exempt, the grep command needs `docs/adr/` added.

### T1: `actor_id` argument to `.hit()` is never explicitly bound - Severity: Nit
* **Reviewer Lens:** `egm-implementation-readiness`
* **Affected Scope:** `specs/T1.md` Technical Approach, "call `.hit(actor_id)` once."
* **Discrepancy Description**: Inferable from context (every call site in this file and in `users.py` uses the user dict's id field this way) but not stated explicitly.
* **Rationale & Recommendation**: State `.hit(user["id"])` explicitly for a fully zero-decision spec. Low severity.

### T1: new settings names deviate from the established env-var suffix convention - Severity: Nit
* **Reviewer Lens:** `egm-implementation-readiness`
* **Affected Scope:** `specs/T1.md` Technical Approach, settings names.
* **Discrepancy Description**: `DOCUMENTS_SEARCH_THROTTLE_MAX_HITS`/`DOCUMENTS_SEARCH_THROTTLE_WINDOW_S` deviate from `USER_CREATE_MAX`/`USER_CREATE_WINDOW_SECONDS` (no `_HITS` suffix, `_WINDOW_SECONDS` not `_WINDOW_S`). Internally consistent, harmless.
* **Rationale & Recommendation**: Normalize to the existing suffix convention for consistency. Optional.

### T8: `src/config/plugins.yaml` has two more stale protocol-count comments outside T8's named scope - Severity: Nit
* **Reviewer Lens:** `egm-codebase-details`
* **Affected Scope:** `specs/T8.md` Technical Approach; real file `src/config/plugins.yaml` lines 12-13 ("seven today; `relational_db` is barred...") and line 28 ("Example registrations for five of the six usable plugin types").
* **Discrepancy Description**: Both comments go stale after removal (become "six"/"five"/"four" respectively) but aren't in T8's scope and wouldn't be caught by the grep check since neither contains the literal string `vector_db`/`VectorDBPlugin`.
* **Rationale & Recommendation**: Add both lines to T8's edit list for completeness. Low severity — doesn't block the gate, just leaves two stale comments.

## Clean Specs

T3, T4, T5, T6, T9 (T9 has one Blocker above; otherwise clean) had no further findings from either reviewer — both independently confirmed these faithfully carry forward `decision.md`/`tasks.json` and make no inaccurate codebase claims.

# Goldfish Review Report — specs/ ROUND 2 (hard cap — no round 3)

**Target:** `docs/design/maintenance-batch/specs/T1.md`, `T2.md`, `T7.md`, `T8.md`, `T9.md` (full files)

**Standard applied:** `implementation-readiness-standard.md`

**Review question:** Did round 1's 2 Blockers / 12 Majors / 3 Nits (recorded in `review-specs-r1.md`) actually get fixed in these 5 specs, verified against the real code and test files — and did this round's fixes introduce anything new?

## Reviewer Status

| Reviewer | Status |
| --- | --- |
| `egm-implementation-readiness` | completed |
| `egm-codebase-details` | completed |

Both reviewers read all 5 specs in full and verified every round-1 finding against the real files: `tests/unit/plugins/test_postgres_document_review.py`, `tests/integration/test_documents_list.py`, `src/plugins/relational_db/postgres.py`/`answers.py`/`failed_tasks.py`, `src/ui/views/documents.py`/`users.py`, `tests/unit/ui/test_documents_page.py`/`test_users_page.py`, `tests/factories/plugins.py`, `tests/unit/plugins/test_manager.py`, `tests/unit/config/test_plugins.py`, `docs/architecture.md`, `src/core/plugins/manager.py`, `src/config/plugins.yaml`, `docs/adr/0001-plugin-architecture.md`, `docs/adr/0014-hardcoded-postgresql.md`, `scripts/e2e.sh`, `docker/docker-compose.yml`.

## Round-1 Finding Disposition

| # | Round-1 finding | Severity | Verdict |
| --- | --- | --- | --- |
| 1 | T1/T2 shared: postgres.py query merge breaks two pre-existing tests | Blocker | **FIXED** |
| 2 | T9: batch gate never runs T7's e2e fixture | Blocker | **FIXED** |
| 3 | T1: SQLSTATE detection mechanism unspecified | Major | **FIXED** |
| 4 | T1: `StoreQueryTimedOutError` base class unspecified | Major | **PARTIALLY FIXED** — residual, see below |
| 5 | T1: `SET LOCAL` session/transaction mechanics underspecified | Major | **STILL OPEN** |
| 6 | T1: no test-doubling strategy for Redis/`ActorThrottle` tests | Major | **STILL OPEN** |
| 7 | T2: two alternative mechanisms for forcing the timeout | Major | **FIXED** |
| 8 | T2: connection-reuse guarantee unstated | Major | **FIXED** |
| 9 | T7: literal acceptance command doesn't match real e2e run | Major | **FIXED** |
| 10 | T8: `FAKE_PLUGINS` dict entry missing from removal checklist | Major | **FIXED** (but see new finding A) |
| 11 | T8: `test_manager.py` multi-type coverage lost, no substitute named | Major | **FIXED** (but see new finding A) |
| 12 | T8: `docs/architecture.md:76` count wrong (six vs five) | Major | **FIXED** |
| 13 | T8: ADRs with live `VectorDB` mentions not in exemption list | Major | **FIXED** |
| 14 | T1: `actor_id` argument to `.hit()` not explicitly bound | Nit | **STILL OPEN** — low severity, proceed |
| 15 | T1: settings names deviate from suffix convention | Nit | **STILL OPEN** — low severity, proceed |
| 16 | T8: two stale `plugins.yaml` protocol-count comments out of scope | Nit | **FIXED** |

### Evidence for each verdict

**#1 FIXED.** `tests/unit/plugins/test_postgres_document_review.py:85-88` really is `_FakeSession.execute` dispatching on `"count(" in _sql(stmt)`, exactly as T1 (line ~24) now names "around line 86." `test_list_documents_sets_shared_and_hides_tenant` is real at line 91. `tests/integration/test_documents_list.py`'s `test_row_statement_selects_no_content` and its two `"count(" not in s.lower()` assertions are confirmed real at exactly lines 252 and 257, as T2 now cites. T1 also explicitly states `_list_rows_stmt` is "modified in place... not a new function superseding the old one," closing that half of the ambiguity. One reviewer additionally verified that `_list_rows_stmt`'s three other direct unit tests do *not* actually break from the added column (they only check substring presence/absence, not exhaustiveness) — so T1 correctly leaves them untouched.

**#2 FIXED.** T9 now lists `scripts/e2e.sh` as its own explicit, separate bullet, with Context explaining why the Docker `test`-profile run alone wouldn't exercise it. `scripts/e2e.sh` is confirmed real and matches T9's description (builds `e2e`/`app`/`init`, runs `docker compose -p law-by-ai-e2e -f docker/docker-compose.yml -f docker/docker-compose.e2e.yml run --rm e2e`). `docker/docker-compose.yml`'s `test`-profile service is confirmed to run bare `pytest -q -p no:cacheprovider` with no Playwright/e2e involvement, confirming the gap T9 is closing was real.

**#3 FIXED.** `src/plugins/relational_db/answers.py:57-60` and `src/plugins/relational_db/failed_tasks.py:50-53` both contain the real `_sqlstate()` helper (`getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)`). T1's description matches exactly, not an invented pattern.

**#4 PARTIALLY FIXED.** T1 now states *where* the error is caught (an isinstance branch inside `_read_failed`), which is reachable only from `_fetch`'s catch-all `except Exception`, never from the earlier `except ValueError` branch (confirmed `documents.py:153-159`). That placement implicitly requires the new error not be a `ValueError` subclass for the spec to behave as intended — but T1 still never states the literal base class, only "named and raised like" two precedents that themselves disagree on base class (`StoreDocumentNotFoundError(KeyError)` vs. `StoreDocumentRejectedError(Exception)`, confirmed `postgres.py:96,106`). If an implementer picks `ValueError` anyway, nothing in T1 forbids it, and the exact silent-misrouting bug round 1 flagged reappears. This is a one-line fix ("subclass of `Exception`, not `ValueError`") but is still, strictly, an unstated decision.

**#5 STILL OPEN.** T1's only statement remains "wrap the query execution in `SET LOCAL statement_timeout = '300ms'` inside the same transaction." Confirmed real `list_documents` today opens `with Session(self._engine) as session:` with no explicit `.begin()` (`postgres.py:504`), unlike `approve`/`reject` which do use `session.begin()`. T1 still doesn't state: an explicit `session.begin()` is required; `SET LOCAL` must execute first; the corner-case fallback count query must reuse the same session/transaction, not a fresh one; and that the configured `DOCUMENTS_SEARCH_STATEMENT_TIMEOUT_MS` value (which exists elsewhere in the very same spec) must be validated and string-formatted into the `SET LOCAL` text, since Postgres doesn't accept bind parameters there — T1 still writes the literal `'300ms'` as if static.

**#6 STILL OPEN.** Confirmed `tests/unit/ui/test_documents_page.py` has no existing Redis/`ActorThrottle` fake — its only fake pattern is `patch("ui.components.auth._store", ...)`. T1's Definition of Done still only names the scenarios to cover (throttle rejection, `RedisError` fail-closed, normal pass-through), never a patch target. A directly reusable, real precedent exists that T1 doesn't cite: `tests/unit/ui/test_users_page.py:494,514` already fakes exactly this primitive via `patch("core.security.actor_throttle.ActorThrottle", lambda *a, **k: limiter)`.

**#7 & #8 FIXED.** T2 now states `pool_size=1` is "the one mechanism this task uses, not an alternative among several," combined with a lowered timeout setting and `pg_sleep` injection. Confirmed `PostgreSQLStore.__init__` accepts a `pool: PoolConfig | None` (`postgres.py:324-328,352`) built once and held for the store's lifetime, so `pool_size=1` on the shared engine is a real, workable way to force two separate `list_documents()` calls onto the same connection — resolving both the mechanism-choice and the connection-reuse findings together.

**#9 FIXED.** T7's Definition of Done now names `scripts/e2e.sh` as the real command, matching the verified real script (secret generation, `docker compose -p law-by-ai-e2e -f docker/docker-compose.yml -f docker/docker-compose.e2e.yml run --rm e2e`). No bare `pytest tests/e2e` remains.

**#10, #11 FIXED, with a new gap (see finding A below).** `tests/factories/plugins.py` confirmed to really contain all five items T8 now lists for removal: `FAKE_PLUGINS["vector_db"]` (line 121), `make_fake_vector_db()` (line 134), its `__all__` entry (line 173), `FakeVectorDB` class (line 34), and its own `__all__` entry (line 166). `FakeGraphDB`/`"graph_db"` are confirmed already real in the same file (lines 51, 122). `test_manager.py`'s real `test_load_registers_and_routes` (lines 41-61) is accurately described, and T8's graph_db/FakeGraphDB substitution is accurate and preserves the multi-type-routing assertion.

**#12 FIXED.** `docs/architecture.md:76` confirmed to read "the remaining **six** plugin types (`VectorDB`, `GraphDB`, `KnowledgeSource`, `Embedding`, `LLM`, `Reranking`)" today; removing `VectorDB` correctly leaves five. `manager.py`'s `TYPE_TO_PROTOCOL` confirmed to have 7 entries today (including `relational_db`), going to 6. T8 correctly keeps these two counts distinct and both numbers were independently verified accurate. All five cited line numbers (76, 84, 318, 475, 661) confirmed present.

**#13 FIXED.** `docs/adr/0001-plugin-architecture.md:25` and `docs/adr/0014-hardcoded-postgresql.md:10` confirmed to still mention `VectorDB`. T8 now explicitly adds both to its exemption list with a stated reason ("an ADR is a point-in-time record... never edited retroactively") and in its Acceptance Criteria.

**#14, #15 STILL OPEN, Nit.** Neither was addressed in this round. Both remain low severity (inferable from context / internally consistent but non-standard naming). No escalation needed — note and proceed.

**#16 FIXED.** `src/config/plugins.yaml` lines 12 and 28 confirmed to match T8's citation verbatim, and T8 now assigns both an edit instruction.

## New Findings This Round

### T8: bare `FakeVectorDB` imports survive the grep-based Definition of Done — Severity: Major
* **Reviewer Lens:** `egm-codebase-details`
* **Affected Scope:** `specs/T8.md` removal list / Definition of Done; real files `tests/unit/plugins/test_manager.py:6` (`from factories.plugins import FakeRelationalDB, FakeVectorDB`), `tests/unit/config/test_plugins.py:11` (`FakeVectorDB,` inside a multi-line import).
* **Discrepancy Description**: T8's stated verification command is `grep -rn 'vector_db\|VectorDBPlugin' ...`. The bare identifier `FakeVectorDB` matches neither term (no underscore, not the literal `VectorDBPlugin`), so these two import lines are invisible to T8's own gate. T8 does tell the implementer to edit the grep-catchable lines in both files (the YAML registry entries and `ALL_TYPES_REGISTRY` block), but never calls out these two plain import lines by file:line. Once `tests/factories/plugins.py` stops exporting `FakeVectorDB` (per T8's own earlier instruction), both files fail collection with `ImportError` — directly contradicting T8's own acceptance criterion ("pytest and pyright run... collection succeeds with no ImportError").
* **Rationale & Recommendation**: Add `tests/unit/plugins/test_manager.py:6` and `tests/unit/config/test_plugins.py:11` explicitly to T8's removal list, or add the bare string `FakeVectorDB` as a third grep term in the Definition of Done. Recommend G1 owner note alongside merge — cheap, concrete fix, but real as stated.

### T1: dispatch fix for `_FakeSession.execute` still offers two alternatives — Severity: Nit
* **Reviewer Lens:** both reviewers independently
* **Affected Scope:** `specs/T1.md`, paragraph after the `postgres.py` bullets ("for example, by matching a more specific marker unique to the fallback query, or by inspecting which statement object is passed rather than only its SQL text").
* **Discrepancy Description**: Same "for example X, or Y" pattern flagged as Major for T2 in round 1, but here it is a private test-helper implementation detail — both alternatives converge on the same observable test behavior, so there is no risk of an incorrect implementation.
* **Rationale & Recommendation**: Low severity. Pick one in a future pass if desired; does not block.

### T2: `pg_sleep` injection still hedges with "(or an equivalent deliberately slow statement)" — Severity: Nit
* **Reviewer Lens:** both reviewers independently
* **Affected Scope:** `specs/T2.md` Technical Approach.
* **Discrepancy Description**: Minor residual of the same hedging pattern; the determinative mechanism (`pool_size=1`, explicitly "not an alternative among several") is pinned down, so this doesn't leave a real behavioral choice open.
* **Rationale & Recommendation**: Low severity, does not block.

### T2: replacement assertion for `test_row_statement_selects_no_content` phrased as "for example" rather than literal code — Severity: Nit
* **Reviewer Lens:** `egm-codebase-details`
* **Affected Scope:** `specs/T2.md` Technical Approach / Acceptance Criteria.
* **Discrepancy Description**: T2 says to assert "the known content column name, such as `content`, is absent" rather than giving the literal replacement assertion. The real test already has a working "content not in select_list" style check nearby (lines 254-256/259) the fix can lean on once the `"count(" not in s.lower()` clause is dropped, so the direction is unambiguous even though the wording is soft.
* **Rationale & Recommendation**: Low severity, does not block.

## Severity Breakdown (this round, open items only)

| Spec | Blocker (open) | Major (open) | Nit (open) |
| --- | --- | --- | --- |
| T1 | 0 | 2 (SET LOCAL mechanics; Redis/ActorThrottle test-doubling) + 1 partial (base class) | 3 (actor_id binding; settings naming; dispatch alternatives) |
| T2 | 0 | 0 | 2 (pg_sleep hedge; assertion phrasing) |
| T7 | 0 | 0 | 0 |
| T8 | 0 | 1 (bare FakeVectorDB imports) | 0 |
| T9 | 0 | 0 | 0 |
| **Total** | **0** | **3 full + 1 partial** | **5** |

Both round-1 Blockers are fully fixed. 9 of 12 round-1 Majors are fully fixed; 1 is partially fixed (residual, cheap one-liner); 2 remain genuinely open (T1 `SET LOCAL` mechanics, T1 Redis/ActorThrottle test-doubling) — both unchanged in substance since round 1. One new Major surfaced in T8 (bare `FakeVectorDB` imports escaping the grep gate). All three round-1 Nits plus the three new Nits are low severity.

## Escalation Recommendation (final round — no round 3 exists)

This is the hard cap, so the remaining gaps should go to the owner as a **G1 decision/note**, not another spec-review loop:

1. **T1 — `SET LOCAL statement_timeout` mechanics** (Major, unresolved both rounds): owner must pin the session/transaction structure (explicit `session.begin()`, execution order, fallback-query session reuse) and the safe mechanism for interpolating the settings value into the SQL text.
2. **T1 — Redis/`ActorThrottle` test-doubling strategy** (Major, unresolved both rounds): owner should point T1 at the real, already-working precedent in `tests/unit/ui/test_users_page.py:494,514` (`patch("core.security.actor_throttle.ActorThrottle", ...)`), or otherwise name the exact patch target.
3. **T1 — `StoreQueryTimedOutError` base class** (Major → cheap residual): owner adds one line stating the base class explicitly (e.g. plain `Exception`, not `ValueError`).
4. **T8 — bare `FakeVectorDB` imports** (new Major): owner adds `test_manager.py:6` and `test_plugins.py:11` to the removal list, or extends the grep term, before the branch is picked up for implementation.

Items 1, 2 and 4 are concrete, bounded fixes (not open design debates) and are cheap to close with a short addendum to T1/T8 — they do not require re-running the full review loop. The six Nits (3 carried, 3 new) are low severity and can be left as-is without further action.

## Clean Specs

T7, T9 — no open findings this round.

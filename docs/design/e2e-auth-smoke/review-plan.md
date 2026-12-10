# Goldfish Review Report

**Targets:** (a) `decision.md`, `tasks.json` (feature-spec-standard). (b) `specs/T1.md`, `specs/T2.md`, `specs/T3.md` (implementation-readiness-standard).

## Reviewer Status

| Reviewer | Target | Status |
| --- | --- | --- |
| `egm-design` | a | completed |
| `egm-implementation-readiness` | a | completed |
| `egm-implementation-readiness` | b | completed |
| `egm-codebase-details` | b | completed |

Counts after deduplication: 5 Blocker, 25 Major, 17 Nit.

Triage note: the readiness reviewer rated two OPEN items as Blockers (T1.md:34 `up --wait` and the T2.md:34 UPDATE grant). The codebase reviewer found that the repo already answers both, so this report lists them as Major.

## Blockers

### B1 Seven secrets not named in the decision - decision.md:21
* Lens: implementation-readiness, design
* The plan says "the seven refused secrets" but does not name them. Compose has more than seven `:?` variables.
* PROPOSE FIX: List the seven variable names and the generator for each (for example `openssl rand -hex 32`). State which values still come from `docker/.env`.

### B2 Six flows have no steps or assertions - decision.md:8, :23; tasks.json:3
* Lens: implementation-readiness
* No deep-link URL, no login-success signal, no RBAC negative check, and no observable result after revocation.
* PROPOSE FIX: Add a table for each flow: precondition, actions, expected URL or selector, and failure signal. Or link each flow to its section in specs/T2.md.

### B3 Playwright pins left to the implementer - T1.md:35 (also decision.md:18)
* Lens: implementation-readiness, codebase-details
* PROPOSE FIX: Name exact `playwright` and `pytest-playwright` versions. Confirm that they have Python 3.13 wheels and pass pip-audit.

### B4 Host port collision with the dev stack - T1.md:9, :14
* Lens: codebase-details
* `docker/docker-compose.yml:238-239` publishes `127.0.0.1:${APP_PORT:-8501}`. The `-p law-by-ai-e2e` project binds the same port, so `up --wait app` fails when the dev stack runs. T1.md:54 allows the dev stack to run.
* PROPOSE FIX: In `docker-compose.e2e.yml`, set `app: ports: !reset []`. Follow the `!override` precedent in `docker/docker-compose.smoke.yml:11`.

### B5 Unresolved OPEN items in T2 - T2.md:35-36
* Lens: implementation-readiness
* The status-widget locator and the content that `/users` shows for the `user` role are open. The DoD forbids open items.
* PROPOSE FIX: Read `src/ui/pages/users.py` and `src/ui/app.py`, or run the app once. Record the exact locator and the role-`user` behaviour.

## Major

### M1 No Risks and Mitigations section - decision.md (whole)
* Lens: design, implementation-readiness
* PROPOSE FIX: Add the section. Cover flakiness and timeouts, admin password in env, cookies in `test-results/` traces, Chromium sandbox as non-root, project-name collisions, and the 1536m / 1 CPU limits.

### M2 No problem statement - decision.md:3-4
* Lens: design
* PROPOSE FIX: Name the cookie-loss-on-reload regression (commit e7d7f30). Explain why unit tests did not catch it.

### M3 Regression detection never enforced - decision.md:9; tasks.json:3
* Lens: design, implementation-readiness
* PROPOSE FIX: State the accepted risk. Say how someone notices a skipped suite (PR checklist item for `src/ui/` or `src/core/security/` changes). Record the planted-regression result in the PR body.

### M4 Flow 5 depends on test order - decision.md:23-24; T2.md:28
* Lens: design, implementation-readiness
* PROPOSE FIX: Give flow 5 its own unique user so that order does not matter. Otherwise, add `-p no:randomly` and document the order dependency.

### M5 Chromium layer cost has no numbers - decision.md:29, :33
* Lens: design
* PROPOSE FIX: Install Chromium before the extras sync in the Dockerfile, or state the rebuild time and frequency.

### M6 UserStore fixtures underspecified - decision.md:23
* Lens: implementation-readiness
* PROPOSE FIX: Name the module and methods, the DB URL env var, the tenant source and the cleanup policy. Or link the T2 spec.

### M7 Streamlit wait helper undefined - decision.md:23
* Lens: implementation-readiness
* PROPOSE FIX: Give the condition (selector), the timeout and the signature.

### M8 e2e service shown as prose only - decision.md:20; T1.md:9-13
* Lens: implementation-readiness
* `POSTGRES_USER`, `REDIS_*` and `AUTH_COOKIE_NAME` needs are unclear. The `:?` messages are not written.
* PROPOSE FIX: Add a YAML sketch. List every variable that settings needs at import, with the exact `:?` messages.

### M9 Script exit-code handling not concrete - decision.md:21; T1.md:14
* Lens: implementation-readiness
* `set -e` aborts before the script captures the exit code. The missing-`docker/.env` message is not written.
* PROPOSE FIX: Write the literal script body: `set +e` around `run`, `rc=$?`, trap `down -v; exit $rc`. Add the exact error text for exit code 2.

### M10 Seven names absent from T1 step 4 - T1.md:14
* Lens: implementation-readiness
* PROPOSE FIX: Name the seven variables in the step, not only in the table at lines 21-29.

### M11 collect_ignore definition vague - T1.md:15; decision.md:22
* Lens: implementation-readiness
* PROPOSE FIX: State the exact line `collect_ignore = ["e2e"] if not os.environ.get("E2E_BASE_URL") else []` at module top of `tests/conftest.py`. Say that no `collect_ignore` exists today.

### M12 Manual scenarios counted as tests - T1.md:38-75; T2.md:72-89
* Lens: implementation-readiness
* PROPOSE FIX: Mark each scenario as automated (name the file) or manual (give the exact steps).

### M13 OPEN `up --wait` item already answered - T1.md:34
* Lens: codebase-details (readiness rated Blocker)
* PROPOSE FIX: Replace it with "verified: same pattern as CONTRIBUTING.md:112 (celery-worker after one-shot init)". Drop the polling fallback.

### M14 OPEN UPDATE-grant item already answered - T2.md:34
* Lens: codebase-details (readiness rated Blocker)
* PROPOSE FIX: Mark it resolved. Cite migration `b7e2d41c9a30` line 285 (UPDATE granted to `lawbyai_app`) and the logout path at `src/ui/components/auth.py:294-302`. Remove the owner-URL fallback.

### M15 Fixture names clash with pytest-playwright - T2.md:10, :17
* Lens: codebase-details, implementation-readiness
* pytest-playwright and pytest-base-url already provide `base_url`, `page`, `context`, `browser_context_args` and `--base-url`.
* PROPOSE FIX: Rename the fixtures to `stack_url` and `e2e_page`, and pass the URL through `browser_context_args`. Or state the deliberate session-scope override.

### M16 Hand-built artefacts duplicate the plugin - T2.md:17
* Lens: codebase-details
* PROPOSE FIX: Use `--tracing retain-on-failure --screenshot only-on-failure --output test-results` in the T1 compose command. Otherwise, state why the spec rejects these flags.

### M17 Artefact path uses raw nodeid - T2.md:17
* Lens: codebase-details, implementation-readiness
* PROPOSE FIX: Sanitise the nodeid with `re.sub(r"[^A-Za-z0-9_.-]", "_", item.nodeid)`, or drop the code (see M16).

### M18 Store teardown left as a check - T2.md:12
* Lens: codebase-details, implementation-readiness
* PROPOSE FIX: Write "call `store.close()` at teardown" (`src/plugins/relational_db/postgres.py:239`).

### M19 No shared login helper - T2.md:24-28
* Lens: implementation-readiness
* PROPOSE FIX: Define `login(page, email, password)` and state that each test logs in fresh.

### M20 RBAC assertion has no locator - T2.md:29, :70
* Lens: implementation-readiness
* PROPOSE FIX: Give the exact Users page heading text and the create-form locator from the page source.

### M21 T3 conditional edit of Current state - T3.md:8
* Lens: implementation-readiness, codebase-details
* CLAUDE.md line 35 does not list tests.
* PROPOSE FIX: Write "do not edit Current state", or give the exact clause to add.

### M22 T3 depends on nothing but documents T1 - tasks.json:4
* Lens: design
* PROPOSE FIX: Set `depends_on: ["T1"]`.

### M23 Docker test service exclusion not checked - decision.md:11; tasks.json:2
* Lens: design
* PROPOSE FIX: Add "the compose `test` service collects no e2e test" to T1 done_when.

### M24 Placeholder test fate unclear - tasks.json:2-3
* Lens: design, implementation-readiness
* PROPOSE FIX: Add `tests/e2e/test_placeholder.py` to T1 files and have T2 delete it. Add `tests/e2e/__init__.py` to the decision plan.

### M25 done_when not restated in specs - T1.md:73-74; T2; T3.md:32-36
* Lens: implementation-readiness
* PROPOSE FIX: Copy each task's done_when command into its spec, and name the grep commands that verify T3.

## Nits

- N1 tasks.json:4: T3 has no `agent` field. PROPOSE FIX: Add an agent.
- N2 decision.md:46: the reconcile note cites M1-M12 and B1 with no source. PROPOSE FIX: Link the review file or remove the note.
- N3 T1.md:8: the permission step has no command. PROPOSE FIX: Write `chmod -R a+rX /ms-playwright`.
- N4 T1.md:31: the overlay interpolates more variables than the spec says. PROPOSE FIX: List `LAWBYAI_APP_PASSWORD`, `POSTGRES_DB`, `INIT_ADMIN_EMAIL` and `INIT_ADMIN_PASSWORD`.
- N5 T2.md:21: the cookie name source is unclear. PROPOSE FIX: Write `os.environ.get("AUTH_COOKIE_NAME", "law_by_ai_auth")`.
- N6 T2.md:15: the password generator is not named. PROPOSE FIX: Use `secrets.token_urlsafe(16)`.
- N7 T2.md:37: the spec names only one `users` trigger. PROPOSE FIX: Also name the trigger in migration `c4a91e7f2b58` line 82. Neither trigger fires on `session_version`.
- N8 T2.md:29, :70: flow 6 does not check the Procedures link. PROPOSE FIX: Assert that there is no Procedures link (`src/ui/app.py:28`).
- N9 T3.md:7: the insertion point is vague. PROPOSE FIX: Add a `###` subsection under `## Testing`, after the fetch smoke bullet (CONTRIBUTING.md:99-114).
- N10 T3.md:7: the "about 400 MB" figure is not verified. PROPOSE FIX: Measure it after T1, or drop the number.
- N11 decision.md:18: the marker description text is not given. PROPOSE FIX: State the exact marker string.
- N12 tasks.json:3 vs decision.md:23-24: `tests/e2e/__init__.py` appears only in tasks.json. PROPOSE FIX: Add it to the decision plan.
- N13 decision.md:22: the `collect_ignore` line is not written out. PROPOSE FIX: See M11.
- N14 T2 manual planted regression leaves no record. PROPOSE FIX: Note the result in the PR body.
- N15 T1 scenario at T1.md:38-41 imports Playwright in the dev venv. PROPOSE FIX: State that the ignore must hold during collection.
- N16 T2 `item.rep_call` hook body not given. PROPOSE FIX: Give the hook body, or drop it per M16.
- N17 T3.md:32-36: "tests exist for every scenario" is unclear for doc checks. PROPOSE FIX: State that grep commands verify them.

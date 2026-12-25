# QA cases: remove the plugin system and other dead code

### QA-001 No reference to the plugin system remains
- Covers: A1, R1
- Type: functional
- Given a clean checkout of the finished branch
- When `git grep -nE "core[./]plugins|config[./]plugins|PluginManager|fake_plugins" -- . ":!docs/adr" ":!docs/design"` runs
- Then it prints 0 matches

### QA-002 Dead helpers and settings names are gone
- Covers: A2, R2
- Type: functional
- Given a clean checkout of the finished branch
- When `git grep -nwE "without_tenant|export_current_tenant|APP_NAME|app_name|app_port" -- . ":!docs/adr" ":!docs/design"` runs
- Then it prints 0 matches

### QA-003 OpenCode config is removed and a local copy stays ignored
- Covers: A3, R4
- Type: edge
- Given the finished branch and a new local file `.opencode/agent.md` containing `local`
- When `git status --porcelain --untracked-files=all` and `git ls-files .opencode opencode.jsonc` run
- Then neither prints any line for `.opencode` or `opencode.jsonc` (0 files), and `.dockerignore` still has 1 line `.opencode`

### QA-004 Local env example gives working local settings
- Covers: A4, R5
- Type: functional
- Given an environment holding only the values of `src/config/.env.example`, with no other `.env` file read
- When the database URL, cache URL and Celery broker URL are read
- Then the database URL has user `lawbyai_app` on `localhost` port 5432, and the cache URL and broker URL are identical and on `localhost`

### QA-005 Placeholder cookie key is refused only for its prefix
- Covers: A4, R5
- Type: failure
- Given only the example values, where the cookie key starts with `change-me` and has at least 32 characters
- When the cookie key is read
- Then it is refused with a value error; the same key with the leading `change-me` removed and padded with `k` to 32 characters is accepted

### QA-006 Empty Celery URL is not a fallback
- Covers: R5, env example edge
- Type: edge
- Given the example values plus `CELERY_BROKER_URL=` set to an empty string
- When the Celery broker URL is read
- Then it is the empty string, and the comment in the example warns against setting it empty (with the line left commented out, as in QA-004, it equals the cache URL)

### QA-007 Store tests are kept and pass
- Covers: Constraint "PostgreSQL store and its tests stay", A5
- Type: functional
- Given the finished branch compared with main
- When the diff of the PostgreSQL store folder, the `tests/unit/plugins/test_postgres_*.py` files and `pyproject.toml` is listed, and those tests run
- Then the diff has 0 changed files and the tests have 0 failures

### QA-008 APP_PORT still changes the published port
- Covers: R2, kept item APP_PORT
- Type: functional
- Given `docker/.env` with `APP_PORT=8600`
- When the Compose stack is started
- Then the app answers HTTP 200 on `http://localhost:8600`

### QA-009 Old docker/.env with APP_NAME keeps working
- Covers: Constraint "old docker/.env keeps working"
- Type: edge
- Given `docker/.env` copied from the previous example, still containing `APP_NAME=law-by-ai` and `APP_PORT=8501`
- When the Compose stack is started
- Then all services start with no configuration error and the app answers HTTP 200 on port 8501

### QA-010 Login and pages behave as before
- Covers: Goal (no behaviour change), A5
- Type: functional
- Given the finished branch and a valid `docker/.env`
- When `scripts/e2e.sh` runs
- Then it exits 0 with 0 failed tests

### QA-011 No schema, task name or stored data change
- Covers: Constraint "no migration"
- Type: functional
- Given the finished branch compared with main
- When the diff of `migrations/` is listed
- Then it shows 0 changed files

### QA-012 Quality gates and suites pass
- Covers: A5
- Type: functional
- Given a freshly built test image of the finished branch
- When ruff check, ruff format --check, pyright, the unit tests, the Docker suite and `mkdocs build --strict` each run
- Then all 6 exit 0

### QA-013 Docs describe only what exists
- Covers: R3
- Type: functional
- Given `README.md`, `CONTRIBUTING.md`, `docs/architecture.md`, `docs/intention.md`, `CLAUDE.md` and the folder READMEs
- When each mention of a plugin system, `DatabasePlugin`, Memgraph, Cohere, `docker-compose.dev.yml` and the three `*_evals.py` files is searched
- Then 0 mentions present any of them as current or existing (a statement that the plugin system is removed is allowed)

### QA-014 ADR-0014 amendment allows one-step removal, history is untouched
- Covers: R3, Constraint "history stays"
- Type: functional
- Given the finished branch compared with main
- When the diff of `docs/adr/` is read
- Then only ADR-0014 changes, by adding an amendment that says the plugin scaffolding is removed in one step (ADR-0001 and ADR-0004 have 0 changed lines)

# Requirements: remove the plugin system and other dead code

## Goal
Remove code, config, tests and doc text that accepted ADRs made obsolete, and the dead helpers next to it. Runtime behaviour does not change.

## Functional requirements
- R1: The plugin system is gone: `src/core/plugins/`, `src/config/plugins.py`, `src/config/plugins.yaml`, their tests, the fake plugin factory and its fixture.
- R2: `without_tenant`, `export_current_tenant`, `Settings.app_name`, `APP_NAME` and `Settings.app_port` are gone. The `APP_PORT` variable stays, because Compose reads it.
- R3: The docs describe direct integrations only. ADR-0014 gets an amendment that allows the removal in one step.
- R4: The OpenCode config is gone. `.gitignore` and `.dockerignore` still ignore a local `.opencode/`.
- R5: `src/config/.env.example` works for a run outside Docker: the app role on `localhost`, one Redis URL for cache and Celery, and a cookie key placeholder that fails only because it starts with `change-me`.

## Constraints
- `src/plugins/relational_db/` and every `tests/unit/plugins/test_postgres_*.py` file stay.
- No change of a schema, task name, URL or stored data. No migration.
- An old `docker/.env` that still sets `APP_NAME` keeps working.
- `docs/adr/0001-*`, `docs/adr/0004-*` and older design records are history and stay.
- The package list in `pyproject.toml` keeps `plugins*`.

## Acceptance
- A1: `git grep -nE "core[./]plugins|config[./]plugins|PluginManager|fake_plugins" -- . ":!docs/adr" ":!docs/design"` gives 0 matches.
- A2: `git grep -nwE "without_tenant|export_current_tenant|APP_NAME|app_name" -- . ":!docs/adr" ":!docs/design"` gives 0 matches.
- A3: `git ls-files .opencode opencode.jsonc` gives 0 files.
- A4: With only the values of `src/config/.env.example` set, `postgres_url` uses `lawbyai_app` and `localhost`, `redis_url` equals `celery_broker_url` on `localhost`, and `auth_cookie_key` fails only on the `change-me` prefix.
- A5: Lint, format, types, unit tests, the Docker suite, `scripts/e2e.sh` and `mkdocs build --strict` pass.

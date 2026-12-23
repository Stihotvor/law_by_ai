# Decision: remove the plugin system in one step

## Overview
Delete the unused plugin system, the dead helpers and the OpenCode config. Correct the docs and the local env example. Runtime behaviour does not change.

## Goals and Non-Goals
See `requirements.md`. Not in scope: a rename of `src/plugins/`, planned settings (`EMBEDDING_*`, `RERANK_MODEL_*`, `OTEL_*`, `LLM_*`), and store methods without a caller.

## Technical Plan
- Order: the maintenance PR that already removes the vector protocol merges first. This work starts from `main` after that merge.
- Each commit builds and passes alone: plugin system, then dead helpers and settings, then env example and OpenCode, then docs.
- The code and its tests go in the same commit. `tests/conftest.py` loses its `pytest_plugins` line in the same commit as the fixture file.
- No test names the removed symbols, because A2 also searches `tests/`.
- The env example gets one new unit test that reads the file, sets only its values, and checks A4. The placeholder has at least 32 characters, so the length check cannot be the cause of the failure.

## Alternatives Considered
1. One step (chosen). It gives up the protocols as a sketch for later work; git history keeps them.
2. One protocol at a time, as ADR-0014 says today. Rejected: dead code and wrong docs stay until the last integration lands.

## Detailed Implementation
| File | Change |
|---|---|
| `src/core/plugins/`, `src/config/plugins.py`, `src/config/plugins.yaml` | Delete |
| `tests/unit/plugins/test_exceptions.py`, `test_manager.py`, `test_protocols.py`, `tests/unit/config/test_plugins.py`, `tests/factories/plugins.py`, `tests/fixtures/plugins.py` | Delete |
| `tests/conftest.py` | Remove the `pytest_plugins` line |
| `tests/unit/test_skeleton.py` | Remove `core/plugins` from `PACKAGES` |
| Three layering tests under `tests/unit/agents/fetch/` | Drop `core.plugins`, keep the `plugins` ban |
| `src/core/security/tenant.py`, `src/core/security/__init__.py` | Remove the two helpers, their exports, docstring lines and comment blocks, and the unused `typing` import |
| `src/config/settings.py`, `tests/unit/config/test_settings.py` | Remove `app_name`, `app_port` and the `APP_NAME` row. Keep the `APP_PORT` row |
| `docker/docker-compose.yml`, `docker/.env.example` | Remove `APP_NAME` |
| `src/config/.env.example` | Remove `POSTGRES_URL`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `REDIS_URL` and `APP_NAME`. Add the two role passwords and `AUTH_COOKIE_KEY`. Comment out the two Celery URLs. Say that `REDIS_PASSWORD` must match the Redis server |
| `tests/unit/config/test_local_env_example.py` | New test for A4 |
| `.opencode/`, `opencode.jsonc`, `.dockerignore` | Delete the config and its ignore line |
| `docs/adr/0014-hardcoded-postgresql.md` | Amendment: the scaffolding goes in one step |
| `docs/architecture.md` | Remove the scaffolding and `PluginManager` sections and every plugin mention that the issue lists. Keep "Future direction" under a new heading. Remove the three eval files that do not exist from the tree |
| `docs/intention.md`, `README.md`, `CONTRIBUTING.md`, `CLAUDE.md` | Correct the stale text that the issue lists |
| READMEs in `src/core/`, `src/config/`, `src/plugins/`, `src/storage/`, `src/evals/`, `tests/` | Same |

## Risks
- A hidden dynamic import: covered by the search, pyright and the full suites.
- `src/core/security/` changes, so the browser smoke tests run before the merge.

## Review record
The architect review of the plan passed with no blocking finding. Accepted: true status per integration in the architecture page, the real import rule of `core/`, task order T1 before T2, the wider ADR amendment, the localhost comment in the env example, and two small text fixes.
Not applied:
- Keep `.opencode` in `.dockerignore`: the owner decided to remove the line. Side effect: a local `.opencode/` folder can enter the image build context.
- Qdrant text in `CLAUDE.md`: another open change covers it.
- Wording of the observability README: outside the scope.

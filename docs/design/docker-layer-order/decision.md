# Decision: Docker layer order

## Problem
- `builder` copied the whole context, so a change in `tests/` or `docs/` rebuilt the stage that `runtime` copies from.
- `test` copied `/app` from `builder` and then installed the dev dependencies, so each source change installed them again.

## Decision
- `builder` holds only `pyproject.toml`, `uv.lock` and the virtualenv of the locked runtime dependencies.
- `runtime` copies that virtualenv, then each file it needs by name from the build context, with `src/` last. The project itself is no longer installed there. `PYTHONPATH=/app/src` replaces the editable install, which only pointed to the same folder. No code reads the package metadata.
- `test` installs the runtime and dev dependencies first, then copies the source, then installs the project. `e2e` already did this and does not change.
- `.dockerignore` now matches Python caches and `*.egg-info` at any depth. Before, `src/**/__pycache__` reached the context and changed the source layers.

## Contract (checked against the code)

| Reader | Needs | Still true |
|---|---|---|
| `init`, `app`, `celery-worker`, `seed-demo` | `/app/src`, `/app/migrations`, `/app/alembic.ini`, `/app/data/procedures`, `/app/.streamlit`, `python`, `alembic`, `celery`, `streamlit` on `PATH` | yes |
| `docker-compose.smoke.yml` | `python /smoke/worker_bootstrap.py` can import `tasks` | yes, by `PYTHONPATH` |
| `docker-compose.fast.yml` | `/app/src` and `/app/tests` can be mounted | yes |
| CI | targets `runtime` and `test`, `mode=max` layer cache | yes |

## Measurements (local builds, BuildKit)

| Change | Target | Result |
|---|---|---|
| One line in `src/core/notices.py` | `test` | dependency layers CACHED; 3.9 s instead of 41 s for a cold build with a warm uv cache |
| One line in `src/core/notices.py`, second build, before and after this change | `runtime` | 29.4 s before, 1.2 s after |
| The same | `test` | 34.5 s before, 3.1 s after |
| One line in `docs/index.md` and in `tests/conftest.py` | `runtime` | every layer CACHED, 0.4 s |

## Alternatives
- Keep the editable install and copy only its files into `runtime`: the file names belong to setuptools and can change.
- One shared dependency stage for `test` and `e2e`: saves disk, but `e2e` is out of scope and other work changes that stage now.

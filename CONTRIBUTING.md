# Contributing to Law by AI

Thanks for your interest in contributing! This project is currently
**invite-only** and in early implementation. Before contributing, read the
[Intention doc](docs/intention.md) and the [Architecture doc](docs/architecture.md)
to understand the scope and design constraints.

## Code of conduct

Be respectful and constructive. This is a community tool meant to protect
citizens' rights — keep the focus on the mission. All participants must follow
the [Code of Conduct](CODE_OF_CONDUCT.md).

## Getting started

### Prerequisites

- Python 3.13+
- [uv](https://docs.astral.sh/uv/) installed **globally** (standalone), e.g.:
  ```bash
  curl -LsSf https://astral.sh/uv/install.sh | sh
  ```
  uv is **not a project dependency** — never `pip install uv` into the project
  venv. It manages `.venv` for you.

### Setup

```bash
uv sync --extra dev --extra docs
```

### Running checks

All checks must pass before opening a PR:

```bash
uv run ruff check .                 # lint
uv run ruff format --check .        # format
uv run pytest                       # tests
uv run mkdocs build --strict -f docs/mkdocs.yml  # docs build
```

Run `uv run ruff format .` and `uv run ruff check . --fix` to auto-fix
formatting and lint issues.

### Code style

Ruff has no rule for these two points, so this text is the enforcement.

- **Module logger.** Define it directly after the import block, before
  `__all__` and any constant. Always name it `_log`:
  `_log = logging.getLogger(__name__)`.
- **Limit constants.** Give each limit constant a one-line comment. The comment
  says what the constant limits and why. If a database `CHECK` or column
  must match the value, the comment names that `CHECK` or column.

## Testing

- The suite is organised by scope: `tests/unit/` (no external services),
  `tests/integration/` (live PostgreSQL/Redis), `tests/e2e/` (whole stack).
- Shared fixtures live in `conftest.py` files and shared test data in
  `tests/fixtures/`; fake classes and `make_*` builders live in `tests/factories/`.
- Security tests (auth, RBAC, multi-tenant leak tests) are marked `security`.
- Tests requiring external services (PostgreSQL, Qdrant, Redis) are
  marked `integration` and are excluded from default runs.

### Fast gate and fast loop

- `scripts/gate.sh` runs lint, types, security, the unit tests (with `pytest-xdist`, `-n auto`) and the Docker suite as parallel jobs. Each job has a time limit and its own log. It prints one PASS or FAIL line per job and exits 1 when any job fails. Use `--no-docker` to skip the Docker job. Run it once on the final code, before the push.
- Every test has a 3-minute limit (`timeout` in `pyproject.toml`, from `pytest-timeout`). A hung test fails instead of blocking the run.
- The Docker suite in `scripts/gate.sh` runs in parallel (`docker/docker-compose.parallel.yml`): one `pytest-xdist` worker per CPU, a PostgreSQL database per worker (a copy of the migrated main database, made by the session fixture in `tests/integration/conftest.py`), and a Redis database number per worker. Set `TEST_WORKERS` and `TEST_CPUS` for your machine (default 6). CI runs the unit tests (`-n auto`) and the Docker suite (4 workers) in parallel. The fetch smoke test runs in its own CI job, next to the suite.
- Fast loop: the container mounts only `src/` and `tests/`, so an edit there needs no image rebuild. Rebuild the image after a change to anything else the tests read (`pyproject.toml`, `uv.lock`, migrations, `data/`, `scripts/`, docs).

  ```bash
  docker compose -p lawtest --profile test -f docker/docker-compose.yml -f docker/docker-compose.fast.yml run --rm test
  docker compose -p lawtest --profile test -f docker/docker-compose.yml down -v --remove-orphans
  ```

### Coverage and mutation gates

The gate agent reads its checks from `.claude/quality-gates.json` (lint, format, types, security, tests, lock, audit); run the gate with `--with-network`, because a skipped audit check counts as not run.

```bash
PYTHONPATH=src uv run pytest -m "not integration" --cov --cov-branch --cov-report=xml --cov-report=term-missing
uv run diff-cover coverage.xml --compare-branch=origin/main --fail-under=90
uv run coverage report --include='src/agents/*' --fail-under=100
uv run mutmut run && uv run mutmut results
uv run python scripts/mutation_score.py
```

- Repo-wide branch coverage must stay at or above `fail_under` in `pyproject.toml`
  (88%; raise it as coverage grows, never lower it).
- `src/agents` has its own floor of 100% (CI runs `coverage report --include='src/agents/*' --fail-under=100`).
- New and changed lines need at least 90% coverage (`diff-cover`, pull requests only).
- Mutation testing (`mutmut`) is scoped by `[tool.mutmut]` in `pyproject.toml`:

  | Source | Tests |
  |---|---|
  | `src/agents/fetch` | `tests/unit/agents/fetch` |
  | `src/agents/bureaucracy_assistant` | `tests/unit/agents/bureaucracy_assistant` |
  | `src/core/documents.py` | `tests/unit/core/test_documents.py` |
  | `src/core/answers.py` | `tests/unit/core/test_answers.py` |

  Core modules join one by one: bring the score of a module to the threshold in the same
  PR that adds it. The CI job is
  blocking: after the run, `scripts/mutation_score.py` fails it when the killed
  percentage of any one source entry is below `MIN_KILLED_PERCENT` (the one place the
  threshold lives, the same for agents and core; raise
  it as the score grows, never lower it). The job runs in CI only and uploads a
  results summary. To change the
  scope, edit `source_paths` and `pytest_add_cli_args_test_selection` in
  `pyproject.toml` (mutmut 3.10.0 reads its scope only from that file). `also_copy`
  there must list `src/` and `data/procedures/`: the tests run in a `mutants/` copy and
  read the seed YAML from the repo root, so without it the baseline stats run fails.
  The CI
  job fails (it does not skip) when a source or test path of the table does not exist.
- Each Celery task has at least one integration test with production
  collaborators. Mock only the network edge.
- Fetch smoke test: the real broker and worker, with the Sejm ELI API served
  from `tests/smoke/fixtures` (`docker/docker-compose.smoke.yml`). On a fresh
  checkout, create `docker/.env` first. `init` refuses the `change-me` secrets,
  so replace them. Run it from the repo root:

  ```bash
  # Only on a fresh checkout: an existing docker/.env keeps its values.
  if [ ! -f docker/.env ]; then
    cp docker/.env.example docker/.env
    chmod 600 docker/.env
    sed -i.bak "s/=change-me.*/=$(openssl rand -hex 16)/" docker/.env
    rm docker/.env.bak
  fi
  docker compose -p law-by-ai-smoke --profile test -f docker/docker-compose.yml -f docker/docker-compose.smoke.yml up -d --build --wait celery-worker
  docker compose -p law-by-ai-smoke --profile test -f docker/docker-compose.yml -f docker/docker-compose.smoke.yml run --rm --build -e SMOKE_WORKER=1 test pytest -q -p no:cacheprovider tests/smoke
  docker compose -p law-by-ai-smoke --profile test -f docker/docker-compose.yml -f docker/docker-compose.smoke.yml down -v
  ```

### Browser smoke tests (e2e)

CI runs the browser smoke suite on each pull request. To run it yourself, from the repo root:

```bash
scripts/e2e.sh
```

- It needs Docker, `flock` (util-linux), `openssl` and `docker/.env` (copy of `docker/.env.example`). The first run needs network to build the image.
- Cost (measured 2026-12-10): the `law-by-ai:e2e` image is about 2.1 GB, 1.25 GB more than `law-by-ai:test`. One run takes about 4-6 minutes with the image build, and the six flows take about 35 s.
- The script uses its own Compose project, `law-by-ai-e2e`. It generates the secrets in the shell and removes the stack with `down -v` on exit. If that cleanup fails, it prints the recovery command and exits 7. The dev stack is not touched.
- The stack has a Celery worker that serves the Sejm ELI API from `tests/smoke/fixtures` and has no outbound network. A test that needs a waiting task uses the `paused_worker` fixture.
- A host lock (`/tmp/law-by-ai-e2e.lock`) allows only one run at a time.
- Results go to `test-results/run/` (gitignored). Each run clears it first. On a test failure it holds a trace zip and a screenshot. A build or startup failure (exit 3 or 4) leaves no browser artefacts.
- Exit codes: 0 pass. 1 to 5 pytest result. 2 `docker/.env` or a required command missing. 3 build failed. 4 stack unhealthy (app logs are printed). 6 another run is active. 7 cleanup failed. 130 interrupted.
- The CI job `browser-test` runs `scripts/e2e.sh`. Its log holds the test output; the traces are not kept.

## Design gate for cross-module issues

An issue crosses a module boundary when its code in one module calls another
module, in the same package or in another package.

1. Write a "Contract" section in the issue. For each call, list the inputs,
   the outputs and the errors. Check each input against the validation of the
   callee.
2. Get a review of the interface from the architect (the `solution-architect`
   agent) before any code.
3. When you pick the issue, the architect reads it again against the current
   code and updates the issue text. Then create the branch.

## Branching & PRs

- Use a `feature/`, `fix/`, or `docs/` branch named after the issue
  (e.g., `docs/revised-architecture-plan`).
- A new ADR goes in its own PR on an `adr/` branch (e.g., `adr/local-reranker`). The PR title starts with `ADR: ` (e.g., `ADR: use a local reranker`).
- Reference the issue in the PR body: `Closes #N` or `Refs #N`.
- CI runs two workflows on every PR: `ci` (lint, typecheck, security, unit +
  integration tests, outside `docs/`) and `docs` (docs build, on `docs/`
  changes). The PR must be green before merging.

## Architecture decisions

Significant decisions are tracked as [ADRs](docs/adr/index.md). If your change
has architectural impact, add or update an ADR.

## Contribution model

The governance model is defined in [ADR-0012](docs/adr/0012-license-contribution-model.md).
In short:

- **License**: the project is released under the [MIT License](LICENSE).
- **Access**: contributions are **invite-only** during the early
  implementation phase. The project will open to public contributions once v1
  is stable, at the maintainer's discretion.
- **DCO**: every commit must include a `Signed-off-by` trailer certifying the
  [Developer Certificate of Origin](DCO). There is no separate CLA:
  ```bash
  git commit -s -m "feat: ..."
  ```
  A commit is compliant when it has a line like
  `Signed-off-by: Your Name <you@example.com>` at the end of the message.
- **License grant**: by contributing you agree that your contributions are
  licensed under the MIT License.
- **Process**: branches named after the issue (`feature/`, `fix/`, `docs/`),
  PRs reference the issue (`Closes #N` / `Refs #N`), and all checks must pass
  (see below).

## License

The project is licensed under the [MIT License](LICENSE). By contributing you
agree that your contributions are licensed under the MIT License and that you
certify the [Developer Certificate of Origin](DCO) via a `Signed-off-by`
trailer on each commit.

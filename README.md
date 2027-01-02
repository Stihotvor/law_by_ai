# Law by AI

![Docs Build](https://github.com/Stihotvor/law_by_ai/actions/workflows/docs.yml/badge.svg)

AI-powered platform for legal document ingestion, processing, retrieval, and analysis.

## Documentation

The full project documentation is published on **GitHub Pages**:

👉 [**stihotvor.github.io/law_by_ai**](https://stihotvor.github.io/law_by_ai/)

| Page | Purpose |
|---|---|
| [**Intention doc**](https://stihotvor.github.io/law_by_ai/intention/) | Project scope, vision, and key decisions |
| [**Architecture**](https://stihotvor.github.io/law_by_ai/architecture/) | System design, direct integrations, data flow |
| [**Operations**](https://stihotvor.github.io/law_by_ai/operations/) | How to run the stack, load laws and back up |
| [**Memory budget**](https://stihotvor.github.io/law_by_ai/budget/) | What was measured, and what was not |
| [**Migrations**](https://stihotvor.github.io/law_by_ai/migrations/) | Alembic schema migration commands |

## What it does

A self-hosted, multi-tenant assistant for legal information (not legal advice)
for EU (Poland) citizens and expats: family, child care, taxes and
anti-xenophobic law.

- **Law on a date:** ask a question, or open an article, and read the text as it
  was on a chosen day. A question can be in Polish, English or Ukrainian.
- **Search:** quotes from approved documents, with source links and confidence
  scores, and filters by area and by the date the text was updated.
- **Ask:** one question box; the answer shows the steps of an approved procedure, the law articles of the date of the case and quotes of approved documents.
- **Documents and Changes:** read documents, find similar ones, and see what
  changed between versions.
- **Admin pages:** fetch or upload a document, review it, review uncertain law
  wordings, re-run failed tasks, and manage users.

Written answers by a language model are off by default and exist only on
Law on a date.

## Architecture Overview

Law by AI uses **direct integrations** with each backend. PostgreSQL is the
source of truth.

| Store / Model | Role |
|---|---|
| **PostgreSQL** | Documents, law versions, users and tenants, Polish full-text search |
| **Qdrant** | Semantic search via embeddings |
| **Memgraph** | Graph of links between laws |
| **Git repository** | Versions of each document |
| **SeaweedFS** | Files (S3 API) |
| **Embedding server** | OpenAI-compatible, EmbeddingGemma 2 by default |
| **LLM** | Optional, OpenAI-compatible endpoint, a model per agent |
| **Reranking** | Local model (planned) |

Celery with Redis runs the background tasks. See the
[ADRs](docs/adr/index.md) for the decisions.

## Status

The MVP is in progress. The small local language model is not measured yet, so
the 6 GB memory budget is not shown to be met. The loaded law versions do not
reach the present day. See [Memory budget](docs/budget.md) and
[Operations](docs/operations.md).

## Run it

You need Docker with Compose.

```bash
cp docker/.env.example docker/.env
chmod 600 docker/.env
# Replace every value that starts with change-me, then:
docker compose -f docker/docker-compose.yml up -d --build
```

Open http://127.0.0.1:8501. Search by meaning needs an embedding server; without
it, questions are matched by words only. Law on a date also needs
`LAW_VERSIONS` set and the laws loaded once. See
[Connect the embedding server](docs/operations.md#connect-the-embedding-server)
and [Article versions](docs/operations.md#article-versions).

Stop it with `docker compose -f docker/docker-compose.yml down`. The data stays
in Docker volumes.

## Development

This project is managed with **[uv](https://docs.astral.sh/uv/)**. Install uv
globally (it is **not** a project dependency and must not be installed into the
project venv):

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

uv creates and manages the project `.venv` for you — no manual
`python -m venv` or `source .venv/bin/activate` needed.

See [CONTRIBUTING.md](CONTRIBUTING.md) for full guidelines.

```bash
uv sync --extra dev --extra docs
```

```bash
uv run ruff check .          # lint
uv run ruff format --check . # format
uv run pytest                # tests
uv run mkdocs build --strict -f docs/mkdocs.yml # docs build
```

`scripts/gate.sh` runs the quality checks and tests as parallel jobs.

Run the test suite against live services (no app or worker):

```bash
docker compose --profile test -f docker/docker-compose.yml run --rm test
```

Two CI workflows run on PRs:
- **`ci`**: lint, typecheck, security scan, unit and mutation tests, Docker
  integration tests, browser tests, a docs build and a smoke test of the stack
  with a memory check. The `ci-ok` check is required to merge.
- **`docs`**: builds the docs, runs on changes under `docs/`, `pyproject.toml`,
  `uv.lock` or its own file.

On `main`, the `docs` workflow also deploys the site to GitHub Pages.

See the [**project board**](https://github.com/Stihotvor/law_by_ai/issues)
for all active issues.

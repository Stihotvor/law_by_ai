# law_by_ai

Python 3.13 AI legal document platform (Streamlit, Celery, SQLAlchemy, PostgreSQL, Redis).
Repo: `Stihotvor/law_by_ai` (public, default branch `main`). GitHub Project 5 "Law by AI" is the board.

## Environment
- Venv: `.venv` (created with uv). Use `.venv/bin/python` and `.venv/bin/pytest`.
- Dependencies come from `pyproject.toml`. Dev tools: `uv pip install --python .venv/bin/python -e ".[dev]"`.
- Fast tests: `.venv/bin/pytest -m "not integration"`.
- Full suite: `docker compose --profile test -f docker/docker-compose.yml run --rm test`. It needs `docker/.env` (copy of `docker/.env.example`, gitignored). Rebuild the image with `build test` after pulling, or the container runs stale code. Use `--no-cache` only to debug a stale layer, because every uncached build adds to the Docker build cache.
- Quality tools in `.venv`: ruff, pyright, bandit, pip-audit, pre-commit. `scripts/gate.sh` runs them with the tests as parallel jobs. CI runs lint, typecheck, security scan, unit tests, mutation tests, Docker integration tests, browser tests and a smoke test of the whole stack that also checks the 6 GB memory budget.
- Services: `docker/docker-compose.yml` (postgres, redis, s3, qdrant, memgraph, init, app, celery-worker, alloy, test). Operation: `docs/operations.md`. Stop with `docker compose -f <abs path>/docker/docker-compose.yml down`.
- Migrations: Alembic (`alembic.ini`, `migrations/`, `docs/migrations.md`).
- Branches: `feature/`, `fix/`, `docs/` named after the issue. A new ADR goes in its own PR on an `adr/` branch, and the PR title starts with `ADR: `. PR body has `Closes #N` or `Refs #N`. See `CONTRIBUTING.md`.

## Layout
`src/` (agents, bootstrap, config, core, data, evals, plugins, storage, tasks, ui), `tests/` (unit, integration, smoke, e2e, contracts), `docs/` (mkdocs, ADRs, design records, evals), `docker/`, `scripts/` (gate, e2e, seeds, evals, memory budget), `data/` (procedures, eval data).

## Product (docs/intention.md is the charter)
Self-hosted, multi-tenant AI legal assistant (information, not advice) for EU (Poland) citizens and expats. Areas: family, child care, taxes, anti-xenophobic law. It must not bypass the law.
- Hard budget: runs fast on 4-6 GB RAM with a small local model.
- MVP must have: citations with confidence scores and source links, faceted filters, document diffs (Git-backed), bureaucracy assistant, observability, health checks, auth + RBAC, tenant leak tests.
- Human-in-the-loop agents, pre-configured pipelines, English docs first, MIT license, invite-only contributions.
- Targets: MVP planning date 2027-02-28 (the date moves before the scope does). The v1 date is set after the MVP.

## Architecture (docs/architecture.md, ADRs in docs/adr/)
- ADR-0014 (accepted): PostgreSQL is a hardcoded integration (`PostgreSQLStore`, `src/plugins/relational_db/postgres.py`). The plugin system (ADR-0001) is removed and each backend is, or will be, a direct integration.
- ADR-0013 (accepted): auth with streamlit-authenticator, bcrypt, signed cookie. RBAC: `admin` manages data, `user` is read-only (`src/core/security/`).
- Stores: PostgreSQL (source of truth), Qdrant (vectors), self-hosted Memgraph Community (graph, ADR-0019), a bare Git repository (document versions, ADR-0007), SeaweedFS (S3 files). Models: OpenAI-compatible LLM per agent and one OpenAI-compatible embedding server. Planned: local rerank model.
- Multi-tenancy: shared documents, per-tenant data isolated by `tenant_id` and PostgreSQL RLS (ADR-0003).
- Celery + Redis, failed tasks persisted in DB, user re-runs from UI (ADR-0006). Observability: structlog + OTel to Grafana Alloy (ADR-0005).
- ADR-0006, ADR-0009, ADR-0010, ADR-0012, ADR-0015, ADR-0016 and ADR-0017 are still `proposed`.
  ADR-0001 is superseded. ADR-0002 is superseded by ADR-0019 (accepted). ADR-0004 is superseded by ADR-0013. ADR-0003, ADR-0005, ADR-0007, ADR-0008, ADR-0011, ADR-0013, ADR-0014, ADR-0018, ADR-0019, ADR-0020 and ADR-0021 are accepted.

## Current state (as of 2027-01-01)
Each part has a design record in `docs/design/`. Read it before you change the part.

Built:
- **UI** (`src/ui/`): Home, Search, Procedures, Ask, Law on a date, Documents, Changes and Account for every signed-in user. To approve, Fetch, Failed tasks and Users for admins only. To approve is the one list of procedure drafts, waiting documents and uncertain law wordings, and the only place to approve; Documents deletes an approved document. Pages are gated in `src/ui/app.py`. The sidebar shows an admin the health of the services and model servers. Another user sees a line only when a model server is down. Home lists the loaded laws. Page rules are in `docs/design/ui-design-book/`: one filled button per screen, short law names (`core/law_names.py`), theme in `.streamlit/config.toml` and `ui/components/style.py`.
- **Auth and users**: login throttle, signed cookie checked against `users.session_version`, roles. Each admin action on the Users page needs the admin's own password (`UserService`, `admin-step-up`). A user can erase their own answers and ticks, and an admin those of a user of the tenant (`user-data-erasure`). A user changes their own password on the Account page (`own-password-change`).
- **Fetch** (`src/agents/fetch/`): Sejm ELI, S3, REST API and Tavily, pdf/docx/text/image formats, local Tesseract OCR (Mistral is an option; `OCR_ENABLED` is off by default). An admin can also upload one PDF, DOCX, text or image file of at most 2 MB (one Redis slot holds the bytes until the worker reads them, `core/upload.py`), or fetch one web page by its address (`source` `web`, `src/agents/fetch/web/`: robots.txt, public `https` addresses only, checked again at connect time). The UI queues a fetch or upload with no tenant, so every UI fetch saves shared rows.
- **Documents**: one row per normalised source URL and tenant (at most 1,024 characters), unchanged text is skipped, a new text from a fetch goes back to `needs_review`, status `needs_review` or `approved`, `area` is set at approval, append-only `document_review_audit`. `approve` needs the hash of the text that the admin read (`expected_hash`). Documents and Changes show a `user` approved documents only (`unapproved-documents`).
- **Versions** (`src/storage/git_versions.py`): each new text of a fetched document is a Git commit with a row in `document_version`. The Changes page shows the diffs. Its second tab lists the articles of a law that read differently on two days, and those where that cannot be told (`core/law_versions/compare.py`). Back up the database and the `document_versions` volume together.
- **Law versions** (`src/core/law_versions/`, `src/agents/law_versions/`, ADR-0020): the article wordings of the laws in `LAW_VERSIONS`, built from the Sejm ELI texts into the shared table `law_version` (no `tenant_id`, no RLS, a changed build is added whole and an unchanged one is skipped, the app role only reads and inserts). Every Sejm file it receives is kept in S3 under `sources/` with a row in `source_file` (`storage/source_archive.py`, design `law-source-archive`); a text is downloaded again only after a new change date. The worker updates them each Sunday; an admin can start a run on Home. A wording is `verified`, `unverified` or `review`, and admins see the last on To approve. The ready line in `docker/.env.example` loads six laws; none of them reaches today (`docs/operations.md`, Article versions).
- **Law on a date** (`src/ui/views/law.py`): one tab answers a question with the articles as they read on a day, the other opens an article from the list of a law (database only). The search joins vectors and Polish words; a small glossary adds Polish words to English and Ukrainian questions, and a question can name an article. Quality: `docs/evals/law-search.md` (`scripts/eval_law_search.py`). `LAW_ANSWERS_WRITTEN` (off by default) lets an LLM write a short cited text above the quotes, and then the question goes to that model server.
- **Search** (`src/core/search/`): Polish full-text search (Morfeusz lemmas in a `tsvector`) and Qdrant vectors, joined by rank. PostgreSQL has the last word on what a reader may see. If the vector part is down, the text search goes on. Search answers are quotes of approved documents; no LLM writes text. An English or Ukrainian question is scored by vector similarity alone (`SEARCH_FOREIGN_MIN_SIMILARITY`, measured for EmbeddingGemma 2, `docs/evals/search.md`). Search and Documents filter by the date the text was updated here (not a date of the law). Documents lists similar documents from the stored vectors.
- **Index**: `index_document` splits a document into `chunk` rows and writes its vectors. The default model is EmbeddingGemma 2 (768 numbers). `QDRANT_COLLECTION` is an alias, and `rebuild_document_vectors` builds the vectors of another model and then moves the alias.
- **Graph** (`src/agents/knowledge_graph/`): rules, not an LLM, extract links between laws into `document_link`. A trigger fills the queue `graph_sync`, and `sync_graph` copies approved laws to Memgraph each minute. No page reads Memgraph yet; Related laws on Documents reads `document_link` in PostgreSQL. A law outside Documents is named from `law_version` or from `act_title`, which `fetch_act_titles` fills from the Sejm for the laws that shared documents cite (`related-laws`).
- **Procedures** (`src/core/procedures/`): YAML upload makes a draft, any admin approves it (also the uploader), and readers see the newest approved revision. Revisions are append-only. The admin rule is guarded in code only. `data/procedures/*.yaml` is seeded on start; `data/procedures/drafts/` (child benefit, birth registration, PIT return) is not, an admin uploads and approves those.
- **Ask** (`src/ui/views/ask.py`, design `question-box`): one question box with a date of the case. The answer is one page: steps, law articles of that date, quotes of approved documents. No model writes text there. The history keeps the checklist, else the quotes, else a refusal, never the articles. The steps come from `src/agents/bureaucracy_assistant/`: a cited checklist from the approved procedures, by lexical match (the seeded procedures have English, Polish and Ukrainian aliases, the drafts have no Ukrainian ones; Ask shows the English steps). The LLM is called at most once, only to break a near tie. Answers and ticks are stored per user and tenant, and a refusal shows no sources. After a refusal the steps part lists the covered procedures and links to Procedures and Law on a date.
- **Worker**: Celery with `--beat` in the one worker process (do not start a second one with `--beat`). It purges answers, ticks and failed tasks after their retention, syncs the graph, indexes pending documents, updates the law versions and packs the version repository. The Failed tasks page re-runs a failed task.
- **Operations**: `init` prepares the schema, bucket, tenant, first admin and procedures on each start. JSON logs without personal data. Traces and health gauges go to the local Alloy only, with an allowlist of attributes. Memory budget: `docs/budget.md`.

Tenant rules (keep them in every change):
- The tenant comes from the argument, else `get_current_tenant()`. Reads return own rows and shared (`NULL` tenant) rows. A caller with no tenant reads only shared rows. Writes match the tenant strictly (`IS NOT DISTINCT FROM`). A foreign row behaves as a missing row.
- Answers, ticks and failed tasks take the tenant from the context only, never from an argument.
- `legal_document`, `chunk`, `document_version` and `document_link` have row level security with the same rules, besides the store filter. RLS is not forced on `legal_document`, because migrations by the owner must reach every row. The procedure tables are shared and have no RLS.
- Review state is global: `approve_document` and `reject_document` are `SECURITY DEFINER` functions of `lawbyai_auth`. Do the same for any other cross-tenant step. Never use an admin flag read from a setting, because any app code path can set a setting.

Open gaps:
- A caller with no tenant can write and delete every shared row. Only RBAC guards it, RLS allows it.
- A removed document leaves its old texts in the Git repository. The rule for erasing them needs the owner. The erasure must also delete them from the pack.
- LLM and embedding clients: the host allowlist (`MODEL_HOST_ALLOWLIST`) is off by default. `trust_env=False` ignores proxy variables and `SSL_CERT_FILE` (a private certificate authority goes in `MODEL_CA_BUNDLE`). `src/core/http_deadline.py` sets the private `httpx.HTTPTransport._pool` (a TLS test guards it; check on each httpx upgrade).

Not built: rerank, LLM-written answers in Search and Ask, annotations, page that reads Memgraph, whole-tenant erasure, export to Grafana Cloud.
Not measured: the small local language model (so the 6 GB budget is not shown to be met), document search latency on a corpus of real size, and the reference CPU (`docs/budget.md`).
Waiting for the owner: the Polish procedure texts (an AI wrote them; see `docs/design/procedure-languages/`), the judgement in `docs/evals/bureaucracy.md`, the sample in `docs/evals/law-links.md`, and the check and approval of the three draft procedures (the `decision.md` of each draft in `docs/design/` lists what to check).

## Work hierarchy
ADR > milestone > issue > branch > PR. An ADR records a decision. A milestone groups the issues that deliver it. An issue is one task. A branch is named after its issue. A PR closes the issue (`Closes #N`). Status, phase, priority and size live on the board (Project 5).
Do not write issue or PR numbers in docs, code comments or this file.
The only planning layer in the repo is the design record of a task, in `docs/design/<slug>/` (requirements, design paths, decision, tasks, specs, QA cases and results). Commit it with the task. The slug names the topic and has no issue number (for example `worker-store-close`). Older slugs keep their names. Do not add other planning layers (plan files, ticket files, custom ids).
The MVP planning date is 2027-02-28. Rerank is local (Cohere dropped), and an eval picks the model.

## Known drift (verify before work)
- Issues from the plugin era (protocols, a graph plugin) describe a design that ADR-0014 and the charter replaced. Check each one with the owner before work.
- Issues use "Todo" only on the board. No issue is marked In Progress.

## Working rules for this repo
- Git remote operations (clone, push, `gh`) go through the `git-agent` subagent. A hook blocks `.env` access and pipes in Bash.
- Design gate for an issue that crosses a module boundary: the issue has a "Contract" section (inputs, outputs and errors of each call, checked against the validation of the callee). The `solution-architect` agent reviews the interface before any code. When the issue is picked, the architect reads it again against the current code and updates the issue text before the branch is created.
- When the owner changes a decision at the design gate, update the issue text in the same step. CodeRabbit checks the PR against the linked issue.
- CodeRabbit does not review this repo automatically. Post `@coderabbitai review` on each new PR.
- Merge only after every check is complete. `main` requires one check, `ci-ok`, which waits for every `ci` job. A new CI job goes into its `needs`.
- Each Celery task has at least one integration test with production collaborators. Mock only the network edge.
- Quality gate before a task is done: ruff check, ruff format --check, pyright, pytest.
- CI runs the browser smoke tests on each PR (job `browser-test`). Run `scripts/e2e.sh` before a task is done when the change touches `src/ui/` or `src/core/security/`, or check that job where Docker is missing. See the "Browser smoke tests (e2e)" section of CONTRIBUTING.md.
- The module logger is `_log = logging.getLogger(__name__)`, directly after the imports. A limit constant has a short comment that says why, and names the DB CHECK or column it must match (see CONTRIBUTING.md).
- Coverage commands and gates: see the "Coverage and mutation gates" section of CONTRIBUTING.md.
- Mutation testing (blocking in CI via scripts/mutation_score.py, runs in CI only, not in pre-commit): see the same CONTRIBUTING.md section.

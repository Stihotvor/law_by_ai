# Docker

Containers and orchestration. The operations page in the docs has the full run guide.

- `Dockerfile`: pinned `python:3.13` slim base, multi-stage uv build (`builder`, `base`,
  `runtime`, `test`), non-root user (UID 10001). Dev extras (pytest, etc.) are
  installed only in the `test` target, never in `runtime`.
  Each target installs the dependencies from `pyproject.toml` and `uv.lock` before it
  copies any source, so a change in `src/` or `tests/` reuses the dependency layers. The
  `runtime` target copies only the files it names: a change in `tests/` or `docs/`
  rebuilds nothing there.
- `docker-compose.yml`: services `postgres`, `redis` (Valkey), `s3` (SeaweedFS), `init`
  (one-shot setup), `app` (Streamlit), `celery-worker`, and `test`.
  - Every long-running service has a healthcheck, memory and CPU limits, a
    read-only root, no Linux capabilities and a non-root user.
  - `backend` is an internal network with no internet. `edge` carries the
    published app port and the worker's outbound calls.
  - Volumes: `pgdata` (Postgres) and `s3data` (S3 files).
  - The `test` service is gated behind `profiles: ["test"]`: a plain
    `docker compose up` never builds or starts it.
- `.env.example`: the template for `docker/.env`. Compose reads it to fill
  `${...}` values. Each service gets only the variables in its `environment:`
  block. Only `test` loads the whole file.
- `.env`: your local, gitignored copy. Run `chmod 600 docker/.env`.

Run the stack:

```bash
cp docker/.env.example docker/.env   # once, then replace every change-me value
chmod 600 docker/.env
docker compose -f docker/docker-compose.yml up -d --build
```

Qdrant requires `QDRANT_API_KEY`. Compose sends it over plain http on the internal
`backend` network, and sets `QDRANT_ALLOW_HTTP_KEY=true` to allow this. An existing
`docker/.env` needs the new key before the next Compose command. Qdrant upgrades one
minor version at a time, so upgrade an older volume through 1.15 first.

Memgraph requires `MEMGRAPH_USER` and `MEMGRAPH_PASSWORD`. An existing `docker/.env`
needs both before the next Compose command. The server makes the user on the first
start of its volume only. A new password in `.env` does not change it. To rotate it,
run this first, then change `.env` and recreate the containers:

```bash
docker compose -f docker/docker-compose.yml exec memgraph mgconsole --username lawbyai --password '<old>'
# at the prompt: SET PASSWORD FOR lawbyai TO '<new>';
```

Memgraph has `mem_limit: 1g` and `--memory-limit=900`. That holds about 60,000 laws
with 10 articles each. A "Memory limit exceeded" error means that the graph is larger:
raise both values and keep the server limit at least 124 MiB below the container limit.
See `docs/design/memgraph-limit/report.md`.

Memgraph may warn that `vm.max_map_count` is too low. It is a host setting:
`sudo sysctl -w vm.max_map_count=524288`.

Run the test suite against live postgres and redis (builds the `test` target,
starts only postgres and redis):

```bash
docker compose --profile test -f docker/docker-compose.yml run --rm test
```

## Demo

The demo stack has the six working pages (login, Fetch, Users, Ask, Documents, Changes) with
sample data. The sample documents are fake and the source name starts with `DEMO DATA`.
Use them for a demo only.

The demo runs in its own Compose project, `law-by-ai-demo`. It has its own database
volume, so it holds no leftovers from the test suite and it never touches your dev data.

1. Set the secrets in `docker/.env`. Replace every `change-me` value. The init service
   stops with exit code 2 when `INIT_ADMIN_PASSWORD`, `MINIO_SECRET_KEY`,
   `REDIS_PASSWORD`, `QDRANT_API_KEY` or `MEMGRAPH_PASSWORD` still starts with `change-me`. Set `INIT_ADMIN_EMAIL` too.
   Add `DEMO_USER_PASSWORD` with a password of at least 12 characters and at most 72
   bytes. The seed gives it to the demo user. The script prints nothing secret. The
   value is a container variable, so `docker inspect` and `docker compose config` show
   it. Use a demo-only password.
2. Start the stack. The worker is needed for the Fetch page.

   ```bash
   docker compose -p law-by-ai-demo -f docker/docker-compose.yml up -d --build --wait app celery-worker
   ```

3. Seed the demo data. This runs `scripts/seed_db.py` (3 procedures) and
   `scripts/seed_demo.py` (the demo user and 8 shared documents: 4 approved, 4 in
   `needs_review`). The source links are examples and open no real page.

   ```bash
   docker compose -p law-by-ai-demo --profile demo -f docker/docker-compose.yml run --rm seed-demo
   ```

   The script stops with a message when `DEMO_USER_PASSWORD` is missing or invalid. It
   prints no password. A second run changes nothing and keeps the first password. To
   change it later, an admin resets it on the Users page.
4. Open <http://127.0.0.1:8501> (or your `APP_PORT`) and sign in:
   - Admin: `INIT_ADMIN_EMAIL` with `INIT_ADMIN_PASSWORD` from `docker/.env`.
   - Demo user (role `user`): `demo.user@example.com` with `DEMO_USER_PASSWORD` from `docker/.env`.
5. Stop the stack. Add `-v` to delete the demo data too. The `-v` flag removes only the
   volumes of the `law-by-ai-demo` project.

   ```bash
   docker compose -p law-by-ai-demo -f docker/docker-compose.yml down
   ```

What each page shows:

| Page | Admin | Demo user |
|---|---|---|
| Login | Signs in and out. Repeated failures are throttled. | Same |
| Documents | Lists the documents, filters by source and status, opens a document, approves or rejects one in `needs_review` | Same list and detail, no approve or reject button |
| Changes | Lists new and updated documents, the versions of one document and the difference between two versions. Empty until a fetch saves a document: the sample documents have no version. | Same |
| Ask | Answers a question with a checklist, a confidence score, source links and a history | Same |
| Fetch | Queues a fetch (source `sejm_eli`, id such as `DU/2024/1`), shows the task status, the failure reason and a Retry button. A fetched document joins the Documents list. | Hidden |
| Users | Lists, creates and deactivates users, changes roles, resets passwords | Hidden |

Limits of the demo:

- The stack has no LLM. Ask answers a question only when one procedure clearly wins.
  Use `How do I get a PESEL as a non-EU citizen?`. A vague question shows
  "The assistant is not available".
- Fetch needs internet access from the worker. A first try can fail with "The source is
  not reachable" when a DNS lookup fails. Press Retry.

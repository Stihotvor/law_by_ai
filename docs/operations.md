# Operations

This page tells you how to run the Docker stack. Run all commands from the repository root.

Set this shortcut first:

```bash
COMPOSE="docker compose -f docker/docker-compose.yml"
```

## What runs

| Service | Purpose |
|---|---|
| `postgres` | Stores tenants, users and documents. |
| `redis` | Holds the Celery task queue. It runs Valkey and keeps no data on disk. A restart discards queued tasks and results. |
| `s3` | Stores document files (S3 API, SeaweedFS). |
| `init` | Runs once on each start. It prepares the schema, the bucket, the tenant, the first admin and the starter procedures. |
| `app` | Serves the Streamlit web UI. |
| `celery-worker` | Runs background tasks, such as document fetch and OCR. |
| `test` | Runs the full test suite. It starts only with `--profile test`. |

## First start

1. Copy the example file and protect it:

    ```bash
    cp docker/.env.example docker/.env
    chmod 600 docker/.env
    ```

2. Replace every value that starts with `change-me`. Init stops with exit code 2 while `INIT_ADMIN_PASSWORD`, `POSTGRES_PASSWORD`, `MINIO_SECRET_KEY`, `REDIS_PASSWORD` or `QDRANT_API_KEY` still starts with `change-me`. Use letters and digits only in `MINIO_ACCESS_KEY` and `MINIO_SECRET_KEY`.
3. Start the stack and check it:

    ```bash
    $COMPOSE up -d --build
    $COMPOSE ps -a
    ```

4. Open the app on `http://127.0.0.1:8501`.

Init creates the schema, the bucket, the tenant, the first admin and the starter procedures (step `procedures`, last). It skips a procedure that an admin uploaded later. It runs again on each `up`. A second run changes nothing.

The S3 service has no published port. Only the services on the backend network can reach it.

## Stop

```bash
$COMPOSE down
```

`down` removes the containers. It keeps the `pgdata`, `s3data` and `document_versions` volumes, but it discards the queued tasks and results in `redis`, which keeps no data on disk.

!!! warning
    `down -v` deletes the `pgdata`, `s3data` and `document_versions` volumes. All database rows, all stored files and all document versions are lost. Make a dump first if you need the data.

```bash
$COMPOSE down -v
```

## Start again

```bash
$COMPOSE up -d
```

## Restart

- Restart all services: `$COMPOSE restart`.
- Restart one service: `$COMPOSE restart app`.

`restart` does not read `docker/.env` again. To apply a change to `docker/.env` or to the compose file, run `$COMPOSE up -d`. If a service does not change, run `$COMPOSE up -d --force-recreate <service>`.

## Rebuild

- Rebuild all images: `$COMPOSE up -d --build`.
- Rebuild the app and the worker only: `$COMPOSE up -d --build --no-deps app celery-worker`.
- Rebuild without the cache: `$COMPOSE build --no-cache`. Use it only to debug a stale layer. Each uncached build adds to the Docker build cache.
- Rebuild the test image: `$COMPOSE --profile test build test`. A stale test image runs old code.
- Before you apply a change to the `redis` image, pause producers, drain pending and active tasks, and save any results you still need. The broker keeps no data on disk, so the restart discards them.
- After a change to an image pin, pull the images, then start: `$COMPOSE pull`, then `$COMPOSE up -d`.

## Telemetry

The app and the worker send traces and health metrics to the `alloy` service. Alloy writes
them to its own log. With the address below, nothing leaves the host.

- Turn it on: set `OTEL_EXPORTER_OTLP_ENDPOINT=http://alloy:4318` in `docker/.env`, then `$COMPOSE up -d`.
- Turn it off: leave the value empty, then `$COMPOSE up -d --no-deps app celery-worker`, then `$COMPOSE stop alloy`. The app and the worker read the value only when they start.
- Read the health of each service (1 is healthy): `$COMPOSE logs --since 1m alloy`, metric `service.health`.
- The app and the worker send to whatever address you set. With an address outside the host, the traces and the health data leave the host. Before an upgrade, check that an old value still points to `alloy`.
- Alloy accepts data from each service in the Compose network without a password, so its log is no proof of who wrote a line.

## Develop

1. Edit the code.
2. Rebuild the app and the worker: `$COMPOSE up -d --build --no-deps app celery-worker`.
3. Read the logs: `$COMPOSE logs -f app`.

Run the fast tests without Docker:

```bash
.venv/bin/pytest -m "not integration"
```

Run the full suite:

```bash
$COMPOSE --profile test run --rm test
```

Run one-off commands:

```bash
$COMPOSE run --rm init
$COMPOSE exec celery-worker celery -A tasks.celery_app inspect ping
```

## Run init again

```bash
$COMPOSE run --rm init
```

It is safe to repeat. Init checks the state first and creates only what is missing.

## Connect the embedding server

The app talks to one OpenAI-compatible embedding server. The default model is EmbeddingGemma 2.
**This is the choice of the owner, not the result of an evaluation.** How well it finds Polish,
English and Ukrainian texts has not been measured. The project tests use a fake server only.

| Setting | Default | Meaning |
|---|---|---|
| `EMBEDDING_BASE_URL` | `http://localhost:1234/v1` | LM Studio on the same computer. Not inside Docker, see below. |
| `EMBEDDING_MODEL` | `text-embedding-embeddinggemma-2` | The id in LM Studio. On Hugging Face the model is `google/embeddinggemma-2`. |
| `QDRANT_VECTOR_SIZE` | `768` | Numbers in one vector. |
| `EMBEDDING_QUERY_PREFIX` | `"task: search result \| query: "` | The model needs it before a search query. |
| `EMBEDDING_DOCUMENT_PREFIX` | `"title: none \| text: "` | The model needs it before a document text. |

The last four values belong together. For another model change all of them. Set a prefix to an
empty value when the model needs none.

**English and Ukrainian questions in Search.** The texts are Polish, so such a question is
scored by the vector similarity alone. `SEARCH_FOREIGN_MIN_SIMILARITY` (default `0.72`, 0.5 to 1) is the
similarity that reaches the default `MIN_CONFIDENCE` of 0.5; a lower `MIN_CONFIDENCE` lowers the
cut too. The value belongs to the model. For another model, measure it again with
`scripts/eval_search.py run` (`evals/search.md`). Too low a value answers questions that the
documents do not cover.

**Warning for weak matches in Search.** Many Polish questions that the documents do not cover
still get quotes. When no hit of such a question reaches `SEARCH_WEAK_MATCH_SIMILARITY` (default
`0.75`, `0` turns it off) in vector similarity, the page keeps the quotes and warns that they may
not answer it. Some short questions that are covered get the warning too. The value belongs to
the model; `evals/search.md` has the numbers.

**Do not run the model with float16.** Its model card warns that float16 can give vectors that
are not numbers (NaN) or are bad.

### A private certificate authority

A model server over `https` with a certificate from your own authority needs that authority
in a PEM file. Set `MODEL_CA_BUNDLE` to the path of the file. The setting applies to the LLM
and embedding servers only.

- The file adds to the default authorities. Certificate and host name checks stay on, and
  `SSL_CERT_FILE` and proxy variables stay ignored.
- The path is inside the container. Mount the file into `app` and `celery-worker` in
  `docker/docker-compose.override.yml`. The project does not mount it for you.
- Restart `app` and `celery-worker` after a change.
- The check is strict. An authority or server certificate without the usual extensions is
  refused.
- A file that cannot be read or holds no certificate is a configuration error.

### Limit the model servers

Set `MODEL_HOST_ALLOWLIST` to stop the app from sending text to a server that you did not name.
It is empty by default, which means any host.

- Write host names or IP addresses, separated by commas. No scheme, port, path or `*`.
  Example: `MODEL_HOST_ALLOWLIST=host.docker.internal,api.example.com`.
- Write the host exactly as `LLM_BASE_URL`, each `LLM_BASE_URL_<AGENT>` and
  `EMBEDDING_BASE_URL` write it, for example a Compose service name. A subdomain is another
  host, and `localhost` must be listed too.
- A call to another host fails with a configuration error before any connection. A bad entry
  blocks every model call.
- The setting does not apply to OCR, Tavily or other services, and it does not check which
  address a name resolves to.
- Restart `app` and `celery-worker` after a change.

### A server on the host

`localhost` in `EMBEDDING_BASE_URL` means the container itself, not your computer. For a server
on your computer, for example LM Studio on port 1234:

1. Let the server accept connections from the network, not from `localhost` only. Check that
   your firewall keeps other computers out.
2. Set `EMBEDDING_BASE_URL=http://host.docker.internal:1234/v1` in `docker/.env`.
3. On Linux without Docker Desktop, add this name to `app` and `celery-worker` in
   `docker/docker-compose.override.yml`, and give that file to Compose with a second `-f`:

   ```yaml
   services:
     app:
       extra_hosts: ["host.docker.internal:host-gateway"]
     celery-worker:
       extra_hosts: ["host.docker.internal:host-gateway"]
   ```

4. Run `$COMPOSE up -d`.

A server on another computer that needs a key must use `https`.

To change the model or the document prefix later, see
[Change the embedding model](#change-the-embedding-model). Never change only the settings.

## Index documents for search

The worker indexes a document after a fetch saves it and after an admin approves it. It
splits the text into chunks, gets their vectors from the embedding server and writes them
to Qdrant. Connect the embedding server first.

Every night at 03:30 (UTC) the worker checks all documents again. It indexes each document
that is still pending, for example after the embedding server was down. It also removes
vectors of deleted documents. The Failed tasks page shows index runs that failed, with a
Re-run button.

Documents that existed before this feature, and documents from the demo seed, are pending
too. To index them now, queue the check once:

```bash
$COMPOSE exec celery-worker celery -A tasks.celery_app call backfill_document_vectors
```

You can run it again at any time. A document that is complete is not embedded again.

## Change the embedding model

`QDRANT_COLLECTION` is an alias. It points to a collection for one model, one vector
size and one document prefix. Vectors of two models or prefixes cannot be compared, also when
they have the same size. Do not only change `EMBEDDING_MODEL`: the worker then reports that
the collection is for another model, and the search uses the text search only. Build the new
vectors first. The search keeps the old ones until they are complete.

1. Make the new model available on the server of `EMBEDDING_BASE_URL`. That server must serve
   both models during the rebuild.
2. Start the rebuild with the name of the model, its vector size and its document prefix (an
   empty text for none):

   ```bash
   $COMPOSE exec celery-worker celery -A tasks.celery_app call rebuild_document_vectors \
     --args='["new-model", 768, "title: none | text: "]'
   ```

3. Wait for `vector alias moved to the new collection` in the log of `celery-worker`. The line
   names the old collection. If the rebuild stops with an error, repair the cause and start it
   again. It goes on where it stopped.
4. Set `EMBEDDING_MODEL`, `QDRANT_VECTOR_SIZE` and `EMBEDDING_DOCUMENT_PREFIX` in `docker/.env`
   to the same three values, and `EMBEDDING_QUERY_PREFIX` to the one of the new model. Then
   run `$COMPOSE up -d`. Between steps 3 and 4 the search uses the text search only, and the
   page shows a warning. The nightly check indexes documents that failed in this time.

To go back, run the same steps with the old model. Its collection still exists, so only
changed documents are embedded. Both collections use disk space. When you do not need the old
one any more, delete it by its name through the Qdrant API. Never delete the one behind the
alias.

### Update from a version without the alias

An older version made a real collection with the name `QDRANT_COLLECTION`, and not an alias.
After the update the worker cannot index documents, and its log says that the collection is for
another embedding model. The search uses the text search only. Run the rebuild once with the
values that you have now. These are the defaults:

```bash
$COMPOSE exec celery-worker celery -A tasks.celery_app call rebuild_document_vectors \
  --args='["text-embedding-embeddinggemma-2", 768, "title: none | text: "]'
```

The task deletes the old collection, but only after the new one is complete. When the log says
`vector alias moved to the new collection`, both parts of the search work again. You do not
need to change a setting or restart. A new installation does not need this step.

## Check health and resources

The sidebar of the app shows an admin the state of the services and the model servers:
`embedding`, and `llm` when `LAW_ANSWERS_WRITTEN=true`. Another user sees a line only when a
model server is down, and it says what they cannot do now. It shows no address or key.

The check asks the server for `<base URL>/models` and uses no tokens. `up` means that the
server answers. It does not mean that the model is loaded or that a call works. A status of
403, 404 or 405 also counts as up, so a wrong path in the base URL can show as up.

```bash
$COMPOSE ps
docker stats --no-stream
```

Measured limits:

| Service | Peak memory | Memory limit | CPUs | PIDs | Basis |
|---|---|---|---|---|---|
| `s3` | 377 MiB | 496m | 1.0 | 200 | One 50 MB multipart upload and download. |
| `celery-worker` | 798 MiB | 896m | 1.0 | 200 | Two 5,000,000-character documents at the same time, with small ones waiting: saved, indexed, changed and indexed again. |
| `app` | 476 MiB | 512m | 1.0 | 200 | Worst case: eight browsers that each open a 5,000,000-character document about 19 times. Eight sessions that only search need about 250 MiB. The use levels off and is no leak, but the app gives little memory back. |
| `postgres` | 183 MiB | 256m | 1.0 | 200 | Eight threads that search and read documents of 4.8 million characters, while the worker saves two more. With 128m the kernel killed a server process. |
| `redis` | 15 MiB | 32m | 0.5 | 100 | Provisional. Light load only. |
| `init` | 144 MiB | 256m | 0.5 | 100 | Runs once and exits. The search migration filled two 5,000,000-character documents. |

The `app`, `postgres` and `celery-worker` rows were measured on 2026-12-25, the `init` row on 2026-12-24, the other rows on 2026-11-05. The limits of `s3`, `celery-worker`, `app`, `postgres` and `redis` add up to 2192 MiB, and with `qdrant` (384m) to 2576 MiB. With `memgraph` (1g) the sum is 3600 MiB, and with `alloy` (192m) 3792 MiB. These are upper limits, not normal use. Re-measure the provisional rows with several sessions and a large database before you rely on them.

**Large documents in the worker.** A worker process keeps the memory that a large document
needed. So `--max-memory-per-child=350000` (KiB) ends a process that grew above this size after
its task, and Celery starts a new one. Waiting tasks are not lost. Measured with two documents
of 5,000,000 characters at the same time:

| Step | No restart, without telemetry | No restart, with telemetry | Restart above 350000 KiB, with telemetry |
|---|---|---|---|
| Save both | 591 MiB | 667 MiB | 628 MiB |
| Index both | 730 MiB | 793 MiB | 736 MiB |
| Save both again, changed | 809 MiB | 853 MiB | 798 MiB |
| Index both again | 826 MiB | 891 MiB | 773 MiB |

The first two columns had a limit of 1536m, the last one the real limit of 896m and 20 small
documents behind each save. With the old limit of 640m the kernel killed a process and its task
was lost. Do not set the restart size below 300000: a process that saved only small documents
has about 267000, so with 200000 each task got a new process.

To find out if the kernel stopped a container because it used too much memory, run:

```bash
docker inspect -f '{{.State.OOMKilled}}' <container>
```

`true` means an out-of-memory kill. Increase the limit of that service.

## Upload a file

An admin uploads a PDF, DOCX, text or image file of at most 2 MB on the Fetch page. The file waits
in one Redis slot (`upload:slot`, at most 15 minutes) until the worker reads it, so only one upload
waits at a time. Only the text is saved. The document is shared, waits for review and has no source
link. A scan needs `OCR_ENABLED=true`. With `OCR_PROVIDER=mistral` the scan leaves the server.

## Graph of laws

The graph in Memgraph is a copy. PostgreSQL holds the source. Each approve, reject, delete
or edit of a law puts the document in the table `graph_sync`, in the same transaction. The
worker reads the table each minute and updates the graph. So a rejected law can stay in the
graph for about a minute, or longer when many documents wait.

See what waits, and why it failed:

```bash
$COMPOSE exec postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT * FROM graph_sync ORDER BY attempts DESC LIMIT 20"'
```

- `last_error` is `GraphStoreError`: Memgraph did not answer. Check `$COMPOSE ps` and the
  log of `memgraph`. The worker tries again each minute. You do not have to do anything else.
- Another error with rising `attempts`: this document cannot be synced. The other documents
  are not blocked. The worker log has a line `graph sync failed: document=...`.

Build the graph again from PostgreSQL, for example after the volume of Memgraph was lost:

```bash
$COMPOSE exec celery-worker celery -A tasks.celery_app call rebuild_graph
```

The command only puts all laws in the queue. It is safe to run twice. The graph stays
readable, and is complete when `graph_sync` is empty.

The graph holds shared law only. An older release also wrote the laws of tenants to it,
and old Memgraph snapshots can keep them. After the upgrade, stop the stack, remove the
`memgraph_data` volume, start the stack and run `rebuild_graph` once.

Related laws on Documents name a law that is not in Documents by its title from the Sejm. The worker asks for up to 25 titles every five minutes (the task `fetch_act_titles`, so it needs `api.sejm.gov.pl`), only for laws that shared documents cite. Until then the page shows where the act was published.

## Article versions

The weekly job saves the versions of the laws in `LAW_VERSIONS`, then embeds each wording that
has no vectors yet. It needs the embedding server. The vectors are in the Qdrant collection
`<QDRANT_COLLECTION>_law--<model>-<size>-3`, where `3` is the form of the embedded text. After a change of the embedding model the next run
fills a new collection; delete the old one by hand. A count `unindexed` in the task result
means that the versions are saved and the vectors are not.

`docker/.env.example` has a ready `LAW_VERSIONS` line for the laws of the four areas. A trial
build on 2026-12-31 gave the numbers below. They change as the Sejm publishes new acts.

| Law | First text | Covered from | Covered to | Articles | In review |
| --- | --- | --- | --- | --- | --- |
| Civil Code | DU/2022/1360 | 2022-06-02 | 2025-07-12 | 1301 | 22 |
| Family and Guardianship Code | DU/2020/1359 | 2020-07-14 | 2025-10-07 | 247 | 7 |
| Labour Code | DU/2023/1465 | 2023-06-13 | 2024-08-08 | 513 | 3 |
| Personal income tax | DU/2024/226 | 2024-02-06 | 2024-06-10 | 269 | 28 |
| Act on foreigners | DU/2023/519 | 2023-01-24 | 2024-08-08 | 626 | 155 |
| Equal treatment | DU/2023/970 | 2023-05-09 | 2025-05-31 | 27 | 11 |

No law reaches the present day. A build stops before the first later amendment that has no
HTML text, or that the rules cannot date or tie to an article. The page accepts a date up to
the latest day that any loaded law covers, and lists a law that ends earlier as not searched
for that date. Once a build is saved, its first text cannot be moved later.

The Tax Ordinance (`DU/1997/926`) is not in the line. From `DU/2022/2651` it covers only
2022-11-30 to 2022-12-20; from `DU/2021/1540` it covers 2021-07-07 to 2022-12-20 with 168 of
730 articles in review.

A question can name an article of the Civil, Family, Labour, income tax, foreigners and equal
treatment acts by the law's name in Polish, English or Ukrainian ("art. 27 ustawy o PIT").
A name in a form that may mean another act shows no article.

An article that a question names without its law ("art. 415") is found only when every loaded
law covers the date. With this line that is 2024-02-06 to 2024-06-10, while the Civil Code
alone works on each of its days.

The run keeps every file it receives from the Sejm, compressed, in the S3 bucket under
`sources/`, and lists it in the table `source_file`. It keeps the PDF of an act that has no web
page text too. Nothing is overwritten. The record of each act is read on each run, about 800
requests for the six laws. A text is downloaded again only when the record has a new change date.

The first run makes about 1,600 requests to the Sejm API, one each `SEJM_MIN_INTERVAL` seconds,
so the requests alone add up to at least 13 minutes. Embedding the wordings takes longer and
was not measured for all these laws. Home stops waiting after 30 minutes and says that there is
no result yet, while the run goes on.

An admin can start the same run with **Update laws now** on Home, which then shows the counts.
Only one run works at a time: a second one changes nothing and says so.

Versions built by an older release have no law name, place or official text. An older release
also embedded the text without the place, in a collection with no `-2` at the end. Run
`update_law_versions` once after such an upgrade. Until it ends, the page "Law on a date"
cannot search. Then delete the old collection by hand.

```bash
$COMPOSE exec celery-worker celery -A tasks.celery_app call update_law_versions
```

A release that changes the wording of the articles (the labels `§`, `ust.` and `pkt`, tables and
formulas) also needs one run. The run saves a new build of each law and embeds it in a collection
that ends in `-3`, so until it ends the search of "Law on a date" uses the words only. Then delete
the collection that ends in `-2`.

Admins see the wordings that need review on the page "To approve", under Law wordings. A wording built by
an older release shows no reason there until the next run.

The page "Law on a date" shows these articles for the date that the reader enters. By default it
shows the quoted articles only. `LAW_ANSWERS_WRITTEN=true` also lets the model
`LLM_MODEL_LEGAL_RESEARCH` write a short text above them. Then the question is sent to the
server of that model. The model must pass the measurement in `evals/hosted-llm.md`, and the terms
of a hosted service must allow your users.

The tab **Read a law** opens an article without a question: the reader chooses a law, a date
and an article from the list. It needs the database only, no model server and no quota.

To check how well the page finds articles, for example before and after a change of the search
or of the model, run `scripts/eval_law_search.py`; its report is `evals/law-search.md`.

The **Link** button of an article gives an address with the law, the article and the date. A
signed-in user who opens it sees that article as it read on that day. The question is not in it.

## Change a password

A change to `POSTGRES_PASSWORD` in `docker/.env` does not change an existing database. Do one of these:

- Change the password in Postgres with `ALTER USER`, then update `docker/.env` and run `$COMPOSE up -d`.
- Delete the data with `$COMPOSE down -v`, then start again.

The S3 key pair comes from `docker/.env` on each start of the `s3` service. To change it, update `docker/.env` and run `$COMPOSE up -d`.

Init creates the first admin only once. A new `INIT_ADMIN_PASSWORD` does not change an existing admin. Every user changes their own password on the Account page, which needs the current one. A forgotten password is reset by another admin on the Users page.

## Back up the document versions and the source files

The table `document_version` is in `pgdata`, and the texts of the versions are in the volume `document_versions` (a bare Git repository). The official source files are in the volume `s3data`, and their list is the table `source_file` in `pgdata`. An old copy of a file that changed at the source cannot be downloaded again. Stop the worker and the file store, then back up all three together. Each backup gets a new directory, so a backup that fails does not damage the last good one:

```bash
B="backup-$(date +%Y%m%d-%H%M%S)"
mkdir "$B"
$COMPOSE stop celery-worker s3
$COMPOSE exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$B/dump.sql" \
  && $COMPOSE run --rm --no-deps -T celery-worker tar -C /var/lib/law-by-ai -cf - versions > "$B/versions.tar" \
  && tar -tf "$B/versions.tar" > /dev/null \
  && $COMPOSE run --rm --no-deps -T --entrypoint tar s3 -C /data -cf - . > "$B/s3data.tar" \
  && tar -tf "$B/s3data.tar" > /dev/null \
  && echo "backup complete: $B"
$COMPOSE start s3 celery-worker
```

Delete an older backup only after you see `backup complete`. Restore the three files of one directory together. Keep the worker and the file store stopped until all three are back. To put `s3data.tar` into an empty `s3data` volume, with the directory in `B`:

```bash
$COMPOSE stop celery-worker s3
$COMPOSE run --rm --no-deps -T --entrypoint tar s3 -C /data -xf - < "$B/s3data.tar"
```

When the database and the document versions are restored too, start both:

```bash
$COMPOSE start s3 celery-worker
```

A source file that the volume lost is downloaded again on the next run, but only as the Sejm serves it then.

Each version adds three small files. The worker packs them into one file each night at 03:40 (the task `pack_document_versions`). Packing deletes nothing.

If the volume is lost, new fetches still work. A diff that needs a lost version fails. If a worker was killed during a save, a file `refs/heads/documents/*.lock` can stay in the volume. Fetches of that document then fail. Stop the worker and delete the file.

## Upgrade to Postgres 18

The stack uses Postgres 18. Postgres 18 cannot open data from an older major version. The volume also mounts at `/var/lib/postgresql` now. If your `pgdata` volume has older data, do one of these:

- Delete the data with `$COMPOSE down -v`, then start again.
- Dump the data with the old stack (`pg_dump`). Start the new stack. Restore the dump (`psql` or `pg_restore`).

## Upgrade to the Qdrant API key

Qdrant now requires a key. Add `QDRANT_API_KEY` to your settings file before the next Compose command. Use letters and digits only.

Qdrant upgrades one minor version at a time. Upgrade a `qdrant_storage` volume from before 1.15 through 1.15 first.

## Security facts

- Published ports bind to `127.0.0.1` only.
- Qdrant requires an API key. The key crosses the internal backend network in clear text.
- The Qdrant health probe sends no key. `up` means that the server answers, not that the key is correct.
- The backend network has no internet access. Only `app` and `celery-worker` also join the edge network.
- Containers run as non-root users with all Linux capabilities dropped.
- The S3 service runs as UID 1000. This UID owns `/data` in the image.
- SeaweedFS telemetry is off (`-master.telemetry=false`). Keep it off.
- OCR is off by default. With `OCR_ENABLED=true`, `OCR_PROVIDER=tesseract` (the default) reads scans inside the worker, and nothing leaves the host.
- `OCR_PROVIDER=mistral` sends document content to the Mistral service. An install that used Mistral before `OCR_PROVIDER` existed must set it. Without it, the worker uses Tesseract.
- All services use one S3 key pair with admin rights until a scoped key exists.
- Keep `docker/.env` at mode 600. It holds every secret of the stack.

## Restart limits

After a host reboot, Docker restarts the containers. It does not wait for the health order. The app and the worker retry their connections. If a service stays unhealthy, run `$COMPOSE up -d`.

## Troubleshooting

Init exit codes:

| Code | Meaning | Action |
|---|---|---|
| 0 | All steps are done or were done before | None |
| 2 | The configuration is not valid | Read the log. Fix `docker/.env`. |
| 3 | Postgres or S3 did not answer after 5 tries of a step | Check `$COMPOSE ps` and the service logs. |
| 4 | A step failed | Read the log line with `result=failed`. |

`required variable ... is missing a value`: Compose found an empty required variable. Set it in `docker/.env`.

`Read-only file system`: the container root is read-only. The service writes only to `/tmp` or to its volume. Add a `tmpfs` entry for the path in the log, and write the reason as a comment next to it.

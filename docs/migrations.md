# Database Migrations

PostgreSQL schema is managed with **Alembic**. Models live in
`plugins/relational_db/postgres.py` (`Base.metadata`); migration scripts live
in `migrations/versions/`. The migration environment reads the owner database
URL from `config.settings` (`POSTGRES_OWNER_URL`, or `LAWBYAI_OWNER_PASSWORD`
and `POSTGRES_*`).

## Commands

Run through **uv** (the project's package manager):

| Task                                            | Command                                                          |
|-------------------------------------------------|------------------------------------------------------------------|
| Apply all pending migrations                    | `uv run alembic upgrade head`                                      |
| Apply up to a specific revision                 | `uv run alembic upgrade <rev>`                                     |
| Undo the last migration                         | `uv run alembic downgrade -1`                                      |
| Undo to a specific revision                     | `uv run alembic downgrade <rev>`                                   |
| Create a migration from model changes           | `uv run alembic revision --autogenerate -m "describe change"`      |
| Create an empty migration (manual SQL)          | `uv run alembic revision -m "describe change"`                     |
| Show the current revision                       | `uv run alembic current`                                           |
| Show migration history                          | `uv run alembic history`                                           |
| Show heads (tip revisions)                      | `uv run alembic heads`                                             |
| Stamp an existing DB as up-to-date (no SQL)     | `uv run alembic stamp head`                                        |

## Workflow

1. Change the ORM models in `plugins/relational_db/postgres.py`.
2. Generate a migration: `uv run alembic revision --autogenerate -m "what changed"`.
3. Review the generated file in `migrations/versions/` — autogenerate can miss
   column-level changes.
4. Apply it: `uv run alembic upgrade head`.

> **Note:** autogenerate compares against the live database, so run it against
> a schema that is at the latest revision (`upgrade head` first).

## Migrations in the data store

The app does not apply migrations on startup. `PostgreSQLStore.initialize()`
only reads the revision of the database. If the revision is not the head
revision, it raises `SchemaNotAtHeadError`.

Migrations run with the owner connection (`POSTGRES_OWNER_URL`, user
`lawbyai_owner`). The app role (`POSTGRES_URL`, user `lawbyai_app`) cannot
change the schema. RLS policies for `users`/`tenants` live in the migrations
(ADR-0003).

## Seed the procedures

Run order: first migrate, then seed. The seed needs the procedure tables at
head.

```bash
uv run alembic upgrade head
uv run python scripts/seed_db.py
```

The seed reads `data/procedures/*.yaml` and connects as `lawbyai_app`
(`POSTGRES_URL`). It imports each file as the admin principal `system:seed`.
It checks all files first. If a file is invalid or two files share a slug, it
writes nothing, names the file or files and exits with a non-zero code. It
prints one line per file with the slug, the revision and whether it changed.
A rerun is safe: identical content writes no new revision.

## Overlapping upgrade runs

Each online run of `alembic upgrade head` takes a session-level advisory lock
with the key `0x6C61775F6D6967` ("law_mig") before it reads `alembic_version`.
When two runs overlap, the second run waits. It then sees head and applies
nothing, so each migration runs once.

The run tries `pg_try_advisory_lock` every 1 s until a deadline. The default
deadline is 300 s. Set `MIGRATION_LOCK_TIMEOUT_S` to change it. The value must
be a positive number. If the value is `0`, negative or not a number, the run
fails before it connects. The error names the variable.

- If the first try fails, the run logs one line. The line gives the key and
  the deadline.
- If the lock becomes free before the deadline, the run takes it at the next
  try. Then it applies only the missing revisions.
- The last try runs at the deadline. If the operating system wakes the run a
  little late and the lock is free at that try, the run takes the lock and
  continues. The deadline limits the wait for a held lock only.
- If a lock try fails at or after the deadline, the run fails with a timeout
  error. The timed-out run applies no revision and does not write
  `alembic_version`. Another run can still change it in that time.
- The timeout error gives the key, the deadline in seconds and the pid of the
  backend that holds the lock. If that backend ended before the run read
  `pg_locks`, the error gives "unknown" as the pid.
- After a timeout, the process exits with a non-zero code. The one-shot
  `init` service then fails, and the services that depend on it do not start.
- If a poll query fails, for example because the connection is lost, the run
  raises the database error. The run does not report it as a timeout.
- When a process dies, PostgreSQL ends its session and frees the lock.
- Offline mode (`--sql`) takes no lock and does not read the deadline.

## Docker / test compose

The `init` service runs `alembic upgrade head` with the owner connection, then
runs the bootstrap program. Start it before the app services.

The `test` service runs `alembic upgrade head` with the owner connection, then
runs the tests. The tests truncate tables. Run them in a separate Compose
project, so that they use their own volume and not the `pgdata` volume of your
normal stack:

```bash
docker compose -p law-by-ai-test --profile test -f docker/docker-compose.yml run --rm test
docker compose -p law-by-ai-test --profile test -f docker/docker-compose.yml down -v
```

Existing local databases created before Alembic (tables created via
`create_all`) usually hold only local test data. Prefer a fresh volume for
them. `create_all` does not create the RLS policies of the initial migration,
and the later revisions change those policies, so the upgrade stops without
them.

Adopt such a database only when it matches the initial migration in full:
the tables, the `users_isolation` and `tenants_isolation` policies, and
ENABLE and FORCE ROW LEVEL SECURITY on `users` and `tenants`. On such a
volume `lawbyai_owner` does not exist yet. Do these steps in order:

1. Make sure that the two policies exist and that RLS is enabled. Run this
   query with `psql` as the bootstrap superuser, on the app database:

   ```sql
   SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, p.polname
   FROM pg_class c
   JOIN pg_namespace n ON n.oid = c.relnamespace
   LEFT JOIN pg_policy p
     ON p.polrelid = c.oid AND p.polname = c.relname || '_isolation'
   WHERE n.nspname = 'public' AND c.relname IN ('tenants', 'users');
   ```

   The result must have two rows. In each row, `relrowsecurity` and
   `relforcerowsecurity` must be `t`, and `polname` must be
   `tenants_isolation` or `users_isolation`. If a row is missing, a flag is
   `f` or `polname` is empty, do not adopt the database. Use a fresh volume.
2. Stamp the initial revision with the bootstrap superuser connection. This
   creates the `alembic_version` table:
   `POSTGRES_OWNER_URL=<superuser URL> uv run alembic stamp 4439761c5e40`.
3. Upgrade to the revision before the RLS hardening, with the same
   connection. This creates the objects that the next step expects:
   `POSTGRES_OWNER_URL=<superuser URL> uv run alembic upgrade 77985ac8fa22`.
4. Do steps 1 and 2 of "Upgrade an old volume" below. They create the roles
   and give every object, `alembic_version` included, to `lawbyai_owner`.
5. Run `uv run alembic upgrade head` with the owner connection (step 3 below).

Do not stamp `head`, because the later revisions would then never run.

## Upgrade an old volume

The Postgres init script makes the database roles. It runs on a fresh volume
only. An old volume has one role, the bootstrap superuser (`POSTGRES_USER`),
and that role owns every object. The new migration stops on such a volume.
Use this procedure to move an old volume to the new role model.

The procedure makes three roles:

- `lawbyai_owner` runs the migrations and owns every object.
- `lawbyai_app` is the role that the app, the worker and the tests use. It owns
  nothing.
- `lawbyai_auth` cannot log in. It owns the login lookup function only.

You cannot use `REASSIGN OWNED BY` to change the owners. The old owner is the
bootstrap superuser, and Postgres does not reassign objects that a superuser
owns. The block changes the owner of each object one at a time.

1. Set `LAWBYAI_OWNER_PASSWORD` and `LAWBYAI_APP_PASSWORD` in the shell. Use
   the values from the Docker env file. Do not write a password in the SQL.
2. Run the block below with `psql -v ON_ERROR_STOP=1` as the bootstrap
   superuser, on the app database. This option stops `psql` at the first
   error. `psql` reads the two passwords from env with `\getenv`.
3. Run `uv run alembic upgrade head` with the owner URL. Set `POSTGRES_OWNER_URL` to
   a URL with the user `lawbyai_owner` and the owner password.

```sql
-- Read the passwords from env, so they are not in the SQL text.
\getenv owner_password LAWBYAI_OWNER_PASSWORD
\getenv app_password LAWBYAI_APP_PASSWORD
-- Keep the statement text (with the password) out of the server log on error.
SET log_min_error_statement = panic;
SET log_statement = 'none';

BEGIN;

-- The same roles, attributes and grants as the init script.
CREATE ROLE lawbyai_owner
  LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE
  PASSWORD :'owner_password';

CREATE ROLE lawbyai_app
  LOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT NOCREATEDB NOCREATEROLE
  PASSWORD :'app_password';

CREATE ROLE lawbyai_auth
  NOLOGIN NOSUPERUSER BYPASSRLS NOINHERIT NOCREATEDB NOCREATEROLE;

GRANT CREATE, USAGE ON SCHEMA public TO lawbyai_owner;
GRANT CREATE, USAGE ON SCHEMA public TO lawbyai_auth;
GRANT lawbyai_auth TO lawbyai_owner WITH INHERIT FALSE, SET TRUE;

-- Give each object to the owner role.
ALTER TABLE tenants OWNER TO lawbyai_owner;
ALTER TABLE users OWNER TO lawbyai_owner;
ALTER TABLE legal_document OWNER TO lawbyai_owner;
ALTER TABLE rejected_document OWNER TO lawbyai_owner;
ALTER TABLE alembic_version OWNER TO lawbyai_owner;
-- The sequence belongs to its table. Keep this line after the table line.
ALTER SEQUENCE rejected_document_id_seq OWNER TO lawbyai_owner;
ALTER FUNCTION users_bump_session_version() OWNER TO lawbyai_owner;

COMMIT;
```

The block runs in one transaction. If a statement fails, no change stays.
If the database has more objects that the superuser owns, change their owner
in the same way before you run the migration.

## Last-admin trigger and the admin audit table

Revision `c4a91e7f2b58` adds `trg_users_last_admin` on `users`. It refuses a change
that leaves a tenant with no active admin (SQLSTATE 23514, constraint name
`trg_users_last_admin`). The owner `lawbyai_owner` can skip it for maintenance
with `SET LOCAL app.skip_last_admin_check = 'on'`. The trigger ignores this setting
for every other role.

The same revision adds `admin_action_audit`, an append-only log. `lawbyai_app` has
only SELECT and INSERT. The downgrade stops while the table holds rows.

Row level security is forced on this table, so it binds `lawbyai_owner` too. Without
`app.current_tenant` the owner sees no rows, and a plain export or `DELETE` does
nothing. To purge, run one owner transaction in `psql` that lifts FORCE, exports to
a client file, checks the export, deletes, and restores FORCE before it commits.
`\copy` writes on the client. Server-side `COPY ... TO` needs `pg_write_server_files`,
which the owner does not have.

```sql
BEGIN;
ALTER TABLE public.admin_action_audit NO FORCE ROW LEVEL SECURITY;
\copy public.admin_action_audit TO 'audit.csv' CSV HEADER
-- Check audit.csv (row count and content) before you go on.
DELETE FROM public.admin_action_audit;
ALTER TABLE public.admin_action_audit FORCE ROW LEVEL SECURITY;
COMMIT;
```

Then run the downgrade again.

## Answer and citation tables

Revision `f1b4c8d2a6e9` adds `citation.verify_with_office` and `citation.last_checked`. Old
rows keep both empty. The upgrade can run again after a lock timeout. The downgrade stops
while a row holds a value.

Revision `e5a3c91d7b24` adds the tables `answer` and `citation`, with forced
row level security, and the function `purge_expired_answers`. It follows
revision `11728fef4f4a`.

Prerequisite check. The upgrade runs this check first. If a check fails, it
raises an error that names each problem and changes nothing. It needs:

- the roles `lawbyai_app` and `lawbyai_auth`. `lawbyai_auth` has `BYPASSRLS`
  and no login.
- the tables `users` and `tenants`, owned by the migration role.
- row level security enabled and forced on both tables.

On an old volume, do the steps in "Upgrade an old volume" first.

Lock on `users`. The upgrade adds a unique key on `users (tenant_id, id)`. This
takes an ACCESS EXCLUSIVE lock on `users`. Logins wait while it runs. The
migration sets `lock_timeout` to 5 s. It fails fast and changes nothing if it
cannot get the lock. The table is small, so the build takes milliseconds.
Run the upgrade at a quiet time and retry if it times out.

Downgrade guard. The downgrade stops, and changes nothing, while `answer` holds
rows. It reports the row count. Export the rows, erase them, then run the
downgrade again. Row level security is forced, so the owner sees no rows
without `app.current_tenant`. Use the same single-transaction method as for
the admin audit table above.

## Checklist progress table

Revision `d4c8a1e97f36` adds the table `procedure_progress`, with forced row
level security, and the function `purge_expired_progress`. The upgrade needs the
roles `lawbyai_app` and `lawbyai_auth`, as the answer tables do. The foreign keys
take a short lock on `users`, `tenants` and `procedure`. `lock_timeout` is 5 s.

Downgrade guard. The downgrade stops, and changes nothing, while the table holds
rows. Use the same method as for the answer tables.

## Audit action for erased user data

Revision `c7e2b95a4d18` lets `admin_action_audit.action` also hold `erase_user_data`.
It replaces the CHECK, which takes a short ACCESS EXCLUSIVE lock on the table.
`lock_timeout` is 5 s.

Downgrade guard. The downgrade stops, and changes nothing, while an audit row uses the
new name. These rows are the proof of an erasure, so export them first, with the method
for the admin audit table above.

## Search vector of documents

Revision `f3b8c1d52a47` adds `legal_document.search_vector` and its GIN index,
and fills the column for existing rows. It follows revision `21c909dd73e4`.

Upgrade order:

1. Stop `app`, `celery-worker` and any running `seed-demo` job. The table stays
   locked until the end of the upgrade, and an old process can write a row with no
   vector or leave an old one.
2. Run the upgrade.
3. Start the new `app` and `celery-worker`.

The upgrade sets `lock_timeout` to 5 s. If it cannot get the lock in that time,
it fails and changes nothing.

Plain SQL does not maintain the vector. An inserted row has none, and an update of
the text leaves the old one.

Offline mode (`--sql`) emits the column and the index. It does not fill existing
rows.

A later change of the reduction rules in `core.polish_text` needs a new
migration that fills the column again.

## Links between laws

Revision `c1d7a4e93b60` adds `document_link`: the links that the extraction finds in the
text of approved laws. The rows are derived data and go with their document. The downgrade
drops the table. `lawbyai_app` can read, insert and delete rows, not update them. Forced row
level security gives a link the rule of its document. The functions `current_law_ids` and
`law_document_tenant` belong to `lawbyai_auth` and return ids only. The revision follows
`c7e2b95a4d18`.

## Queue of the graph sync

Revision `d2e8b5f0a471` follows `c1d7a4e93b60`. It adds the table `graph_sync`, three
triggers on `legal_document` that fill it, and the index `ix_legal_document_eli`. It queues
the approved laws that exist, so the worker builds the graph after the upgrade.

It also adds the functions `law_copy_ids` and `links_into_law`, owned by `lawbyai_auth`. This
role gets `SELECT` on `document_link` and may write `graph_sync`, because the approve and
reject functions run as this role and fire the triggers.

The upgrade sets `lock_timeout` to 5 s. If it cannot get the lock in that time, it fails and
changes nothing.

The downgrade drops the queue. Changes that wait in it do not reach the graph. After the
next upgrade run `rebuild_graph` (see `docs/operations.md`): it also removes data of
documents that were deleted in the meantime.

## Facet columns and the tenant index

Revision `d4f1a7c2e8b5` adds `legal_document.doc_type`, `jurisdiction` and `area`.
Existing rows keep NULL. The downgrade drops the columns and their values.

Revision `e7b39c60d1f4` builds an index on `(tenant_id, status, last_updated DESC,
id DESC)` with `CONCURRENTLY`, so writes continue. The build cannot run in a
transaction. The run therefore commits the revisions before it first. If the build
fails, the database stays at `d4f1a7c2e8b5`. Run the upgrade again: it drops the
incomplete index and builds a new one.

Revision `a2c5e81f7d36` builds an index on `(tenant_id, source)` in the same way.

## Document lookups for the indexer

Revision `b61e0d7f4a25` adds the functions `document_ids_after` and `document_tenants` and
lets the app role update the three facet columns of `chunk`. It needs the role
`lawbyai_auth`. It changes no rows, and the downgrade has no guard.

## Row level security on chunks

Revision `f2c9a7d41e60` adds row level security to `chunk`, with the rule of the parent
document. It is forced, so it binds `lawbyai_owner` too: a later migration that must reach the
chunks of every tenant has to lift it first. Stop `app` and `celery-worker` before the upgrade.

## Review audit and row level security on documents

Revision `c9d4b72e15a8` adds `document_review_audit`, the functions
`approve_document`, `reject_document` and `search_document_ids`, and row level
security on `legal_document`. Stop `app` and `celery-worker` before the upgrade:
an old process does not set the tenant that it passes as an argument, and its
writes then fail.

Row level security does not bind `lawbyai_owner` on `legal_document`, so a later
migration can fill a column for every tenant.

Documents that were approved before the upgrade have no audit row.

The downgrade stops while the audit table holds rows. Row level security is forced
on that table, so purge it with the same single-transaction method as the admin audit
table above.

## Procedure aliases and Polish text

Revision `a4c7e2d95b18` adds `procedure.aliases` and `procedure_step.text_pl`. It follows
revision `f2c9a7d41e60`. No grant changes and no row changes.

After the upgrade the aliases are empty, and the assistant matches no procedure. The
`init` service loads the seed files after the migration, which fills the aliases of the
starter procedures. A procedure that an admin uploaded needs a new upload with
`schema_version: 2` and `aliases`.

Before the upgrade, take a `pg_dump` of `procedure`, `procedure_step` and
`procedure_revision`, and test the restore in a scratch database.

Rollback order. Code from before this revision cannot read a stored version 2 row:

1. With the new code still running, import the version 1 YAML of each procedure again.
   At a later revision with approvals, approve each draft too.
2. Run the downgrade. It drops both columns and keeps all rows. The history keeps the
   version 2 content.
3. Start the old code.

## Draft and approval of procedure revisions

Revision `c9e1f4a7d230` adds `state`, `approved_by` and `approved_at` to
`procedure_revision` and makes `procedure.revision` nullable. It follows revision
`a4c7e2d95b18`. Every existing revision becomes `approved`, with no approver on record, so
readers see the same procedures as before.

`lawbyai_app` gets UPDATE on the three new columns only. A trigger refuses to change them
after the approval.

Stop the old code before the upgrade. It writes revisions without a state. They become
drafts, but the old code shows them as current.

Rollback: the downgrade stops while a draft exists. Approve each draft, or delete it as
`lawbyai_owner`, with its `procedure` row if that has no approved revision. Then run the
downgrade again. It drops who approved a revision and when.

## One row per source URL

Revision `d3f18a7c4b20` adds `legal_document.source_url_norm` and the unique index
`uq_legal_document_source_url_norm_tenant`. It follows revision `c9e1f4a7d230`.
**It removes rows from `legal_document`.** Make a backup before you run it on data
that you cannot fetch again.

Which rows go: rows with the same tenant and the same normalized URL are one group.
Shared rows (no tenant) are a group of their own. The row with the newest
`last_updated` stays and does not change. If two are equal, the highest `id` stays.
Every other row of the group moves to the table `legal_document_duplicate`. Rows
with an empty URL are never merged.

The data derived from a removed row goes too. Its chunks and links are deleted with it.
The graph sync removes it from the graph within minutes of the next worker start. Its
vectors stay in Qdrant until the task `backfill_document_vectors` runs, each night or
when you start it by hand. The search does not show them, because it reads each document
from PostgreSQL.

An older row can be `approved` while the newest one is `needs_review`. The approval
then moves to the archive with the older row, and an admin reviews the newest text.

To see what will go, before the upgrade (this compares raw URLs, so it can miss
pairs that differ only in form):

```sql
SELECT tenant_id, source_url, count(*) FROM public.legal_document
GROUP BY tenant_id, source_url HAVING count(*) > 1;
```

To see what went, after it, as `lawbyai_owner` (the app role has no access):

```sql
SELECT id, kept_document_id, status, last_updated, source_url
FROM public.legal_document_duplicate ORDER BY kept_document_id;
```

The downgrade puts every archived row back with its old id and drops the archive. The
rows come back as not processed, and `backfill_document_vectors` indexes them again.
Do not drop the archive by hand while you may still need the downgrade.

Stop `app` and `celery-worker` before the upgrade, as for the search vector. An
insert with plain SQL must give `source_url_norm`. The offline script (`--sql`)
merges nothing and works on an empty table only.

## Hash of the document text

Revision `e10a5c7d9f31` adds `legal_document.content_hash` and fills it for existing
rows. It follows revision `d3f18a7c4b20`. The column can be NULL. NULL means that the
hash is not known, so the next fetch of that URL counts as a change and sets it.

Plain SQL does not maintain the hash. After an `UPDATE` of `content` with plain SQL,
set `content_hash` to NULL in the same statement.

## Document versions

Revision `f28b6d0e1a42` adds the table `document_version` (ADR-0007). It follows
revision `e10a5c7d9f31`. The table starts empty. The first changed fetch of an old
document records the text that is stored now as version 1 and the new text as version 2.

Stop `celery-worker` before the upgrade, and start only the new image after it. A worker
of the old image saves a changed text without a version, and that text can be lost.

The downgrade drops the table, and the version numbers and times are lost. The texts
stay in the Git volume. After a new upgrade, the numbers start at 1 again.

## Approval of the text that was read

Revision `a9c3e7d15f62` replaces the function `approve_document`. It follows revision
`f28b6d0e1a42`. The new function also takes the SHA-256 of the text that the admin read,
and approves only when the stored text is the same. No row and no table grant changes.

An `app` of the old image cannot approve after the upgrade, because its function is gone. It
shows an error and writes nothing. Start the new image after the upgrade.

The downgrade brings back the function that approves by id only. An `app` of the new image cannot
approve after it: stop that `app` first, and start the old image after the downgrade.

## Source URL indexes with no size limit

Revision `b3e9d5a17c62` follows revision `a9c3e7d15f62`. It changes indexes only, no rows.
A long URL in a non-Latin script did not fit in the old ones, so the document could not be
saved or rejected.

The unique index `uq_legal_document_source_url_norm_tenant` keeps its name and its rule.
Its key is now `md5(source_url_norm)`. Plain SQL that looks for a URL must compare the hash
too, or it does not use the index:

```sql
SELECT id FROM public.legal_document
WHERE md5(source_url_norm) = md5('https://example.org/a')
  AND source_url_norm = 'https://example.org/a';
```

The downgrade fails and changes nothing while a stored URL is too large for the old
indexes. The error names the index. Delete or shorten that URL first.

An upgrade from a revision before `d3f18a7c4b20` builds the old index first. It fails there
if such a URL is already stored. Delete or shorten that URL, then run the upgrade again.

## Article versions of shared law

Revision `c5f0a82d9b17` follows revision `b3e9d5a17c62`. It adds the table `law_version`
(ADR-0020): the wording of each article of a public law with the days it is in force. It
has no tenant and no row level security. `lawbyai_app` can read and add rows only, so each
save is a new build and readers take the newest one. A build that covers less time is refused.

`scripts/law_versions.py ... --save` fills it. The downgrade drops the table, and the same
command builds it again.

## The graph queue takes the other copies of a law

Revision `e8a4b17c3f20` follows revision `c5f0a82d9b17`. It replaces the function of the
`graph_sync` triggers only. A change of an approved law now also queues the other approved
copies of that law in the same tenant, so that the next one gets its links.

## Search vector of article versions

Revision `a6c3e9f1b5d8` follows revision `f1b4c8d2a6e9`. It adds
`law_version.search_vector` (Polish base forms of the location and the text of an article)
and fills it for the stored rows. No other column changes. Stop `app` and `celery-worker`
before the upgrade and start them on the new code. An old worker adds rows with no vector,
which the word search does not find, and an equal build is not saved again. A change of the
rules of `core.polish_text` needs a new migration that fills the column again. Offline mode
(`--sql`) adds the column only.

## Procedure translations

Revision `c3e9a1f7b504` follows `a4c9e2d7b513`. It adds `procedure.translations` and `procedure_step.translations`, both JSONB objects that are empty for the rows that exist. Downgrade stops while a procedure revision uses schema version 3, because older code cannot read it.

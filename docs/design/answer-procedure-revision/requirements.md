# Requirements: answer-procedure-revision

Source: issue #332 "Answer history: store procedure slug and revision", reconciled with the
untracked near-duplicate issue #317 (same request, found by a DBA review of the Ask page
issue on 2026-12-11, carries a more detailed contract). Facts come from `src/core/answers.py`,
`src/plugins/relational_db/answers.py`, `src/plugins/relational_db/tenant_models.py`,
`src/core/procedures/models.py`, `src/core/procedures/service.py`,
`src/agents/bureaucracy_assistant/{agent.py,types.py}`, `src/ui/views/ask.py`, and the
`answer-persistence` and `procedure-kb` design records (checked 2026-12-22). A solution-architect
review and a DBA review of the schema change are both applied below.

## Business Goals
- A saved Ask-page history entry keeps the slug and revision of the procedure its checklist came
  from, so a later procedure revision can be told apart from the one the user actually saw.
- Today `ui/views/ask.py::_save` saves only `result.answer` and drops `Checklist.slug` entirely;
  `Checklist` itself has no revision field. This is the root cause: nothing links a stored answer
  back to a procedure today.
- Non-goals (out of scope for #332, left for a follow-up issue): rendering the full checklist
  (title, office hints, last-checked date) from history — issue #317 also asked for this, but
  storing the key for it is not the same as reading `procedure_revision` back and rendering it.
  No link from history to the Procedures page (it shows only the current revision, which can
  differ from the one a user saw). No cap on `procedure.slug` itself at the DB level (only the
  import-time cap needed so a valid procedure can still be saved as an answer).

## Technical Constraints
- PostgreSQL, SQLAlchemy, Alembic. One migration after head `b7d2e4f9a613` (confirmed via
  `alembic heads`; nothing later touches `answer`).
- `answer` keeps forced RLS and the `tenant_id` NOT NULL invariant unchanged (ADR-0003). The new
  columns carry no tenant information of their own and need no RLS change.
- No foreign key from `answer` to any procedure table: `procedure_revision` is keyed by
  `(procedure_id, revision)` and has no slug column, so `(slug, revision)` has no key to
  reference; `procedure` itself is mutable (title, steps and revision all change in place), while
  `procedure_revision` is append-only for the app role. A real FK would also tie tenant-scoped
  answer history to shared procedure data. The accepted cost: the database does not prove the
  pair ever existed; the agent takes both values from one `Procedure` it just loaded.
- No new index: no query filters by the new columns; `ix_answer_tenant_user_created` already
  covers history reads.
- `procedure.slug` has no DB-level or pydantic length cap today (only the kebab-case pattern).
  `answer.procedure_slug` must cap at a width that keeps every procedure a human can actually
  import (not meant to be the structural fix for the unbounded source column — that is a
  follow-up, see Open items). `core.procedures.check_caps` ("refuse a procedure that could not be
  saved as an answer") gets a matching length check so an over-long slug fails at import, not at
  save time with no earlier warning.
- Migration lock safety: a plain `ADD CONSTRAINT ... CHECK (...)` takes `ACCESS EXCLUSIVE` for
  the whole validation scan. This repo's `migrations/env.py` runs a whole `alembic upgrade` in one
  transaction, so a `NOT VALID` add followed by `VALIDATE CONSTRAINT` in the *same* transaction
  gives no benefit (the lock from `ADD CONSTRAINT ... NOT VALID` is held until commit regardless).
  The upgrade must therefore commit between the `NOT VALID` adds and the `VALIDATE CONSTRAINT`
  calls, using Alembic's `autocommit_block()`, so the validation scan only needs
  `SHARE UPDATE EXCLUSIVE`. (The DBA review separately flagged that
  `migrations/versions/963e40b83003_document_status_and_reject_audit.py` has the same unfixed gap;
  that is out of scope here and is noted to the owner as a follow-up, not touched in this PR.)
- Downgrade must mirror the house pattern (`e5a3c91d7b24`, `b7d2e4f9a613`): refuse while any row
  still has a procedure set. Because this downgrade drops only two columns and keeps the table
  (unlike the table-dropping downgrades it mirrors), it must itself re-run
  `ALTER TABLE public.answer FORCE ROW LEVEL SECURITY` after dropping the columns — the existing
  downgrades never need to restore FORCE because they drop the whole table.
- Layering: `ProcedureRef` (the `(slug, revision)` pair) lives in `core/answers.py`, next to
  `StoredAnswer` and the other input rules — `core/answers.py` must not import `core/procedures`
  (no cycle), so the slug cap is a literal repeated in both modules, pinned together by a unit
  test that asserts the two constants are equal (the same convention `core/procedures/models.py`
  already uses for `MAX_STEPS`/`MAX_STEP_TEXT_CHARS`/`MAX_STEP_KEY_CHARS`).

## Edge Cases
- A `Checklist` is saved: `procedure=ProcedureRef(slug, revision)` is passed to `save`. Both
  columns are written, `kind = 'answer'`.
- A refusal (`NoReliableAnswer`) is saved: `procedure=None`. Both columns stay NULL.
- `procedure` given together with a `NoReliableAnswer` result: `ValueError` before any SQL (the
  DB CHECK repeats this as a second line of defence for a writer that skips the store).
- A slug over 128 characters, or one that does not match the kebab pattern, or a revision below 1:
  `ValueError` before any SQL (and the matching DB CHECK).
- Only one of `procedure_slug`/`procedure_revision` set on an app code path that bypasses the
  Python validator: rejected by `ck_answer_procedure`.
- An existing row from before this migration: both columns are NULL, `get`/`list_for_user` return
  `StoredAnswer.procedure = None`, and the Ask page history shows no procedure line for it.
- A procedure imported with a slug over 128 characters (previously accepted, since
  `core.procedures` had no cap): `check_caps` now refuses the import with
  `ProcedureValidationError`. A deployment can check for existing over-cap slugs with
  `SELECT slug FROM procedure WHERE char_length(slug) > 128`.
- Downgrade attempted while any `answer` row has a procedure set: refused, nothing dropped, RLS
  stays forced (same guard shape as the existing answer/citation migration).

## Failure Modes
- A bug writes a `(slug, revision)` pair that `procedure_revision` never actually issued: the
  database cannot catch this (no FK is possible here — see Technical Constraints). The only
  guard is that `BureaucracyAssistantAgent` always takes both values from one `Procedure` it just
  loaded in the same request.
- A `BYPASSRLS` role (`lawbyai_auth`) writing to `answer`: still bound by the CHECK constraints —
  RLS/FORCE RLS only gates which rows a role sees or writes, never which constraints apply, so
  `ck_answer_procedure` cannot be bypassed this way.
- The `NOT VALID` → commit → `VALIDATE CONSTRAINT` split, if the second step is skipped by a
  future edit, silently leaves an unvalidated constraint; a catalog test asserts
  `pg_constraint.convalidated = true` for all three new constraints after migrating.

## Success Metrics
- A saved checklist's slug and revision round-trip through `save` → `get`/`list_for_user` and
  appear in the Ask page history as plain text; a refusal round-trips with `procedure = None`.
- Every `ValueError` case (half-set pair, pair with a refusal, over-length/bad-pattern slug,
  revision < 1) is covered by a unit test; the same four cases are covered by an integration CHECK
  test asserting SQLSTATE 23514.
- Migration: upgrade, downgrade (no rows with a procedure set) and upgrade again pass on an empty
  database; downgrade with a procedure-bearing row raises and changes nothing; the successful
  downgrade leaves `relforcerowsecurity = true` on `answer` and the `answer_isolation` policy
  still blocks a cross-tenant read/write afterward.
- The tenant leak tests in `tests/integration/test_answer_store.py` and
  `tests/integration/test_answer_schema.py` still pass unchanged.
- `MAX_PROCEDURE_SLUG_LENGTH` (core.answers) and `MAX_SLUG_CHARS` (core.procedures) stay equal,
  checked by a unit test.
- Quality gate: ruff check, ruff format --check, pyright, pytest all pass with 0 errors.

## Open items
- OPEN: `procedure.slug` has no length cap at all in its own table or pydantic model (only the
  kebab-case pattern). This issue caps `answer.procedure_slug` at 128 and caps the *import* at the
  same width so nothing already accepted can fail to save, but the structural fix (an explicit
  `max_length` on `Procedure.slug` plus a matching CHECK on `public.procedure`) is a follow-up for
  the owner, not built here.
- OPEN: `migrations/versions/963e40b83003_document_status_and_reject_audit.py` has the same
  `NOT VALID`/`VALIDATE CONSTRAINT`-in-one-transaction gap this issue fixes for its own migration.
  Flagged to the owner as a separate follow-up; not touched in this PR.
- OPEN: rendering the full checklist from history (title, office hints, last-checked date, as
  issue #317 also asked for) needs a new read of one stored `procedure_revision` row and is left
  for a follow-up issue once #317 is closed as a duplicate of #332.

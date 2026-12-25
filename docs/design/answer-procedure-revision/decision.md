# Decision: answer-procedure-revision

Status: chosen. Two nullable columns on the existing `answer` table, no foreign key, no new
index. A solution-architect review reconciled issue #332 with the untracked near-duplicate #317
into one contract; a DBA review of the migration is applied (lock-safety fix, widened slug
column, mirrored `AnswerRow` constraints, extra tests). Requirements: `requirements.md`.

## Context
The Ask page (`src/ui/views/ask.py`) already saves and lists answers through
`core.answers.AnswerStore`. A bureaucracy checklist (`agents.bureaucracy_assistant.types.Checklist`)
has a `slug` but no revision, and `ask.py::_save` saves only `result.answer`
(an `Answer`/`NoReliableAnswer` value object), discarding `result.slug` outright. Nothing links a
stored answer back to the procedure it came from. One lens was sketched, not four: the scope is
two columns on one existing table plus threading one value through four call sites already named
in the issue's Contract section.

## Options
- Chosen: `answer.procedure_slug varchar(128) NULL` + `answer.procedure_revision integer NULL`,
  CHECK-only integrity, no FK, no index.
- Rejected: a foreign key to `procedure.slug` (unique). Proves the slug exists, not that the
  specific revision did — the real invariant this issue needs. Also ties tenant-scoped answer
  history to shared procedure data that can change after the fact.
- Rejected: a composite FK to `procedure_revision (procedure_id, revision)`. Not reachable from a
  bare slug — `procedure_revision` carries no slug column.
- Rejected: store the full checklist (title, steps, office hints) as a JSON snapshot instead of a
  slug+revision pointer. Issue #317 raised this as its real goal, but it is materially more work
  (a new read path, a rendering change) and is left for a follow-up once this pointer exists.

## Decision

```mermaid
flowchart LR
  AGENT[BureaucracyAssistantAgent._checklist] -->|Checklist.slug, Checklist.revision| ASK[ask.py::_save]
  ASK -->|procedure=ProcedureRef slug,revision or None| STORE[PostgresAnswerStore.save]
  STORE -->|validate_answer| CHECK{ValueError?}
  CHECK -->|ok| DB[(answer.procedure_slug / procedure_revision<br/>CHECK-only, no FK, no index)]
  DB -->|get / list_for_user| ASK2[ask.py::_show_entry<br/>'Procedure: slug, revision n']
```

### Module changes

| Place | Change |
|---|---|
| `core/answers.py` | Add `ProcedureRef(NamedTuple)` with fields `slug: str`, `revision: int`. Add `MAX_PROCEDURE_SLUG_LENGTH = 128` (comment: must match `MAX_SLUG_CHARS` in `core.procedures.models`). Add `StoredAnswer.procedure: ProcedureRef \| None = None` as the last field. `validate_answer` gains a keyword-only `procedure: ProcedureRef \| None = None` parameter and raises `ValueError` for: `procedure` set with a `NoReliableAnswer` result; a slug over 128 characters or not matching `core.procedures.models.KEBAB_PATTERN` (re-declared as a local compiled pattern, not imported, to avoid a `core.procedures` dependency — see Open items in requirements.md); a revision below 1. |
| `AnswerStore` protocol | `save(self, user_id, question, result, *, procedure: ProcedureRef \| None = None) -> StoredAnswer`. Default keeps every existing caller valid. |
| `PostgresAnswerStore` (`plugins/relational_db/answers.py`) | `_answer_values` writes `procedure_slug`/`procedure_revision` (or `None`/`None`). `_to_result`/`_stored` (renamed path: add a small `_procedure_of(row)` helper) build `ProcedureRef(row.procedure_slug, row.procedure_revision)` or `None` and set `StoredAnswer.procedure`. `save` calls `validate_answer(question, result, procedure=procedure)` before opening a session. |
| `AnswerRow` (`plugins/relational_db/tenant_models.py`) | Add `procedure_slug: Mapped[str \| None] = mapped_column(String(128))` and `procedure_revision: Mapped[int \| None] = mapped_column(Integer)`. Add the three `CheckConstraint`s below to `__table_args__`, matching the DDL names exactly (for `compare_metadata`/house-style consistency; Alembic's default comparator does not diff CHECK bodies, but every other constraint in this file is mirrored this way). |
| `Checklist` (`agents/bureaucracy_assistant/types.py`) | Add a required field `revision: int \| None`, placed after `answer` and before `runner_up` (no default — a default would let a builder drop it silently, which is this bug; `None` stays valid only for a future retriever with no revisions, as `Candidate.revision` already allows). |
| `BureaucracyAssistantAgent._checklist` (`agents/bureaucracy_assistant/agent.py`) | Pass `revision=procedure.revision` when building the `Checklist`. `answer()` already refuses on a revision mismatch before this point, and `replace(result, runner_up=...)` preserves the field. |
| `core/procedures/models.py` | Add `MAX_SLUG_CHARS = 128  # must match MAX_PROCEDURE_SLUG_LENGTH (core.answers)`, next to the existing `MAX_STEPS`/`MAX_STEP_TEXT_CHARS`/`MAX_STEP_KEY_CHARS` trio. |
| `core/procedures/service.py::check_caps` | Add: refuse (`ProcedureValidationError`) a `procedure.slug` longer than `MAX_SLUG_CHARS`. Same function, same "refuse a procedure that could not be saved as an answer" contract it already documents. |
| `ui/views/ask.py::_save` | For a `Checklist` with `result.revision is not None`: `answers.save(user_id, question, saved, procedure=ProcedureRef(result.slug, result.revision))`. Otherwise (refusal, or a checklist with no revision): `procedure=None`. Error handling unchanged. |
| `ui/views/ask.py::_show_entry` | In the `Answer` branch, if `entry.procedure` is set, add one line: `st.text(f"Procedure: {entry.procedure.slug}, revision {entry.procedure.revision}")`. An entry with `procedure is None` shows no such line (covers both old rows and refusals). |

No change to `get`/`list_for_user` signatures — they already return `StoredAnswer`, which now
carries `procedure`.

### DDL (one migration, `down_revision = "b7d2e4f9a613"`, the confirmed current head)

Upgrade, first transaction (default alembic behaviour — no `autocommit_block()` yet):

```sql
SET LOCAL lock_timeout = '5s';

ALTER TABLE public.answer
  ADD COLUMN procedure_slug     varchar(128),
  ADD COLUMN procedure_revision integer;

ALTER TABLE public.answer ADD CONSTRAINT ck_answer_procedure CHECK (
  (procedure_slug IS NULL AND procedure_revision IS NULL)
  OR (kind = 'answer' AND procedure_slug IS NOT NULL AND procedure_revision IS NOT NULL)
) NOT VALID;

ALTER TABLE public.answer ADD CONSTRAINT ck_answer_procedure_slug
  CHECK (procedure_slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$') NOT VALID;

ALTER TABLE public.answer ADD CONSTRAINT ck_answer_procedure_revision
  CHECK (procedure_revision >= 1) NOT VALID;
```

`ADD COLUMN` with no default and no `NOT NULL` is metadata-only in PostgreSQL (no table rewrite),
so it is safe to combine with the three `NOT VALID` adds in this first, short transaction.

Then, in `op.get_context().autocommit_block()` (a new, separate transaction — the
`ACCESS EXCLUSIVE` lock from the statements above has already been released by the commit at the
block boundary):

```sql
SET lock_timeout = '5s';  -- no LOCAL: each statement is its own transaction here
ALTER TABLE public.answer VALIDATE CONSTRAINT ck_answer_procedure;
ALTER TABLE public.answer VALIDATE CONSTRAINT ck_answer_procedure_slug;
ALTER TABLE public.answer VALIDATE CONSTRAINT ck_answer_procedure_revision;
```

`VALIDATE CONSTRAINT` now needs only `SHARE UPDATE EXCLUSIVE` and does not block readers or
writers, because it runs after the `ACCESS EXCLUSIVE` lock above was released at the commit
boundary.

No index, no FK, no RLS change (the existing `answer_isolation` policy and FORCE RLS cover the
new columns automatically — RLS gates rows, not columns), no grant change (the new columns are
covered by the existing table-level `SELECT, INSERT, DELETE` for `lawbyai_app`; `lawbyai_auth`'s
column-scoped `SELECT (id, created_at)` is unaffected and does not need the new columns).

### Downgrade

1. `SET LOCAL lock_timeout = '5s'`.
2. `ALTER TABLE public.answer NO FORCE ROW LEVEL SECURITY` (as in the existing answer/citation
   downgrade: with FORCE on, the table owner would see 0 rows and the guard below would pass on a
   full table).
3. `LOCK TABLE public.answer IN ACCESS EXCLUSIVE MODE`.
4. `SELECT count(*) FROM public.answer WHERE procedure_slug IS NOT NULL` — scoped to rows that
   actually hold a procedure, unlike the table-dropping downgrades this mirrors (this downgrade
   only removes two columns, not the table, so rows with no procedure lose nothing). If the count
   is above 0, raise `RuntimeError` and change nothing (the transaction rolls back, FORCE stays
   on).
5. `ALTER TABLE public.answer DROP CONSTRAINT ck_answer_procedure_revision, DROP CONSTRAINT
   ck_answer_procedure_slug, DROP CONSTRAINT ck_answer_procedure, DROP COLUMN procedure_revision,
   DROP COLUMN procedure_slug`.
6. `ALTER TABLE public.answer FORCE ROW LEVEL SECURITY` — **required here** and not in the
   migrations this one mirrors: those drop the whole table, so FORCE never needs restoring; this
   downgrade keeps the table, so leaving step 2 unreversed would leave RLS unforced for the table
   owner.

### Tenant leak / schema tests (integration, real PostgreSQL in docker, connected as `lawbyai_app`)

Added to `tests/integration/test_answer_schema.py`:
1. `ck_answer_procedure`: inserting a row with only one of the two columns set, or with both set
   and `kind = 'no_reliable_answer'`, raises SQLSTATE 23514 (`CHECK_VIOLATION`).
2. `ck_answer_procedure_slug`: a non-kebab slug (uppercase, underscore, leading/trailing hyphen)
   raises SQLSTATE 23514.
3. `ck_answer_procedure_revision`: `procedure_revision = 0` raises SQLSTATE 23514.
4. Catalog: after migrating, `pg_constraint.convalidated = true` for all three new constraints
   (proves the `NOT VALID`/`VALIDATE` split actually completed).
5. Successful downgrade (no row has a procedure set): run it, then assert
   `pg_class.relforcerowsecurity = true` on `answer` again, and that the `answer_isolation` policy
   still blocks a cross-tenant read and write afterward — this is a new test, not an extension of
   the existing failing-downgrade test, because restoring FORCE is new behaviour unique to this
   migration.
6. `compare_metadata` (existing round-trip test) reports no difference once `AnswerRow` mirrors
   the two new columns.

Added to `tests/unit/core/test_answers.py`: every `ValueError` case from Edge Cases in
`requirements.md` (half-set pair, pair with a refusal, slug of 128 vs 129 characters, bad kebab
pattern, revision 0). Added to `tests/unit/core/procedures/test_service.py` (or wherever
`check_caps` is already tested): a slug of 128 vs 129 characters at import. Added to
`tests/unit/agents/bureaucracy_assistant/test_agent.py` or `test_types.py`: `Checklist.revision`
is set from the loaded procedure's revision. A unit test asserts
`core.answers.MAX_PROCEDURE_SLUG_LENGTH == core.procedures.models.MAX_SLUG_CHARS`.

Existing tests needing a mechanical update for the new `Checklist` field and `save` keyword:
`tests/unit/ui/test_ask_page.py` (`Checklist(...)` call and `FakeAnswerStore.save`),
`tests/unit/agents/bureaucracy_assistant/test_types.py` (`Checklist(...)` call),
`tests/integration/test_ask_flow.py` (`_save`/`flow.answers.save` calls).

## Consequences
- A saved checklist's slug and revision survive into history; a refusal still stores nothing
  extra. Old rows remain valid with both columns NULL.
- The database cannot prove a stored `(slug, revision)` pair was ever actually issued by
  `procedure_revision` (no FK is possible here) — that invariant rests entirely on
  `BureaucracyAssistantAgent` always sourcing both values from one `Procedure` it just loaded.
- A procedure with a slug over 128 characters can no longer be imported; this did not fail before
  because `core.procedures` had no cap at all. `requirements.md` Open items flags the deeper fix
  (an explicit cap on `procedure.slug` itself) as a follow-up, not built here.
- This migration fixes, for itself, a lock-safety gap (`NOT VALID` and `VALIDATE CONSTRAINT` in
  one transaction giving no benefit) that the DBA review found is also present, unfixed, in
  `migrations/versions/963e40b83003_document_status_and_reject_audit.py`; that file is flagged to
  the owner as a separate follow-up and is not touched here.
- Rendering the full checklist from history (title, office hints, last-checked date — the rest of
  what issue #317 asked for) is left for a follow-up once #317 is closed as a duplicate of #332.

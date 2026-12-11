# Brief: atomic seed ownership guard

## Overview
The seed must not overwrite an admin upload. Today the ownership check and the
write run in two transactions, so an admin upload that commits between them is
lost from the current content. This brief moves the check into the write
transaction, under the row lock that the repository already takes.

## Analysis
- `seed()` in `src/core/procedures/seed.py` calls `_admin_owns` (a read through
  `ProcedureService.list_revisions`), then `_import` (`ProcedureService.import_procedure`).
  Each call opens its own session. The gap between them is the race.
- `PostgresProcedureRepository.save` runs `_write` in one session. `_lock_row`
  upserts the `procedure` row with `ON CONFLICT DO UPDATE`, which locks the row
  until commit. Every concurrent `save` on the same slug waits on that lock.
  For a new slug, the unique index on `slug` makes the second insert wait for the
  first transaction.
- `_latest_state` already reads the newest revision row under that lock. It must
  change to select `actor` as well; its return type and its one caller change.
- Size: M. The change adds one keyword to an existing port method and its service
  method, and one field to `ImportResult`.
  No new service, no data model change, no migration. So no divergence paths.

## Goals vs. Non-Goals
Goals:
- The check and the write are one transaction under one row lock.
- The seed result and skip count stay as today.
- One code path for the check (the separate read goes away).

Non-Goals:
- No change to the admin upload: it never checks ownership, and it writes whenever
  the content changed (equal content writes nothing, as before).
- No change to the schema, the RLS, the roles or the reader page.
- No retry on a lock timeout (the seed fails and init reports it, as today).

## Alternatives Weighed
### A. Owner flag on the existing write (recommended)
Mechanism: `ProcedureRepository.save` and `ProcedureService.import_procedure` get a
keyword `only_if_owner: bool = False`. With the flag, `_write` runs one extra step
right after the lock and BEFORE the content compare: if the newest revision
exists and its actor is not *actor*, it returns `ImportResult(changed=False,
skipped=True)`, and `save` rolls back. `ImportResult` gets the field
`skipped: bool = False`. The seed calls `import_procedure(text, source=...,
only_if_owner=True)` and counts `skipped` results.
Trade-off: one write path, one return type, and callers that omit the flag do not
change. The flag is generic ("write only if I wrote last"), not seed-only, but only
the seed passes it. `_latest_state` changes: it selects `actor` too and returns it
with the state.
Fails when: a future writer needs a different ownership rule (then the rule must
become a parameter).

### A2. Separate method `save_if_owned` returning `ImportResult | None` (rejected in review)
Mechanism: as A, but a new port method and a new service method; `None` means skip.
Trade-off: two write paths, a second return type with no reason, and every fake
needs a new method.

### B. Transaction handle exposed to core
Mechanism: the port gets a `transaction(slug)` context that locks the row; the
seed calls `list_revisions` and `save` inside it.
Trade-off: the seed keeps its current logic, but core then controls a database
transaction, and every repository method needs a "use this session" path.
Fails when: a caller forgets the context; the race returns silently. It also
breaks the rule that core holds no session.

### C. Database guard (trigger or `SECURITY DEFINER` function)
Mechanism: a trigger on `procedure_revision` rejects an insert by `system:seed`
when the newest revision has another actor.
Trade-off: the guard holds for every writer, but it needs a migration, puts the
seed actor name in SQL, and turns a normal skip into a database error that the
adapter must decode by SQLSTATE.
Fails when: the seed principal email changes in code but not in the trigger.

## Key Decisions
- Choose A. It closes the race with the lock that exists, keeps core free of
  transactions, needs no migration, and keeps one write path.
- The owner check runs before the content compare, so an admin-owned slug with
  equal content is still a skip, as today.
- A skip rolls back explicitly in `save` (the lock upsert must not commit).
- `_admin_owns` is deleted. `list_revisions` stays for the page history.
- The seed logs one info line per skipped slug (slug only, no actor email).
- Docstrings that say "the actor does not count" (port `save`, adapter module)
  are updated.

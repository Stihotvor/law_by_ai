# Decision: procedure upload page

## Context
Admins need to add and update curated procedures at runtime. The knowledge base has `ProcedureService.import_procedure(text)` and append-only `procedure_revision` rows, but no way to upload a file or read the history. The page must show validation errors by step, the import result (new revision or unchanged) and the revision history. Requirements: `requirements.md`.

## Options
1. Path 1: extend `ProcedureService` and the existing port with `list_revisions` and `import_procedure_bytes`. One entry point.
2. Path 2: leave the write path as is. Add a separate history port, a `HistoryService` and a UI presenter layer.

Reviews: the architect found both feasible and prefers path 1. The DBA found no migration is needed, because the unique index on `(procedure_id, revision)` serves the query and `lawbyai_app` already has SELECT.

## Decision
The owner chose path 1.

### Contracts
- `RevisionInfo(revision: int, actor: str, created_at: datetime)` in `src/core/procedures/models.py`. Frozen. `created_at` is timezone-aware (column `TIMESTAMP(timezone=True)`). It holds no `content`.
- Port `ProcedureRepository.list_revisions(slug: str, limit: int) -> list[RevisionInfo]`.
  - Newest first. An unknown slug returns `[]`.
  - The adapter bound `limit` in 1..100 is a guard. It raises `ValueError` outside the range (a programming error, not a user error).
  - A database failure raises `ProcedureStoreError` (cause chained, via `_store_errors("list_revisions")`).
- Service `ProcedureService.list_revisions(slug: str) -> list[RevisionInfo]`.
  - It checks the admin principal first (`PrincipalRequiredError`). History shows who changed what, so it is admin-only, unlike the public `get_procedure`.
  - A malformed slug returns `[]` with no store call.
  - The service owns the cap: `MAX_REVISIONS = 100`, passed as `limit`. No paging.
  - Errors: `PrincipalRequiredError`, `ProcedureStoreError`.
- Service `ProcedureService.import_procedure_bytes(data: bytes, *, source: str = DEFAULT_SOURCE) -> ImportResult`.
  - Order: admin check, size over `MAX_YAML_BYTES`, strict UTF-8 decode, then `import_procedure`.
  - Size and decode failures raise `ProcedureValidationError(source, None, reason)`. The text holds no content.
  - Empty bytes are not special-cased. They fall to the parser error "top level must be a mapping".
  - Errors: `PrincipalRequiredError`, `ProcedureValidationError`, `ProcedureStoreError`.
- Export `RevisionInfo` and `MAX_YAML_BYTES` from `src/core/procedures/__init__.py`.

### Engine wiring
- `PostgreSQLStore.procedure_repository() -> ProcedureRepository`. It calls `_ensure_initialized()`, then returns `PostgresProcedureRepository(self._engine)`. The return type is the port, so the UI never sees the adapter. The raw engine stays private.
- `postgres.py` imports the adapter at module level. There is no import cycle: `procedures.py` imports only `core.procedures`, `data.models` and `sqlalchemy`. Do not add a lazy import.
- `_ensure_initialized()` can raise `SchemaNotAtHeadError`, `ValueError` (bad pool setting) or `SQLAlchemyError`. The page maps any of these from the wiring step to the same generic store message and logs only the class name.
- Staleness: `close()` resets the engine, so a repository built earlier would keep a dead engine. The page builds the service in a `_service()` helper on each rerun, like `users.py`. The repository is cheap (it holds only the engine). The store stays process-wide in `get_store()`. `get_procedure_service()` is not added to `auth.py`, because that module is the auth adapter.
- The store-built engine has the `apply_tenant_rls` hook (one `set_config` per transaction). The procedure tables have no RLS, so this is harmless. The integration test for `list_revisions` and for the page flow must use the store-built engine, not a bare engine.

### Page
- `src/ui/pages/procedures.py`: `require_admin()` first, registered for admins in `src/ui/app.py`.
- It checks `file.size` before it reads, and does not treat the `type` filter as a security control.
- Error map: `ProcedureValidationError` to a step error (when `step_key` is set) or a procedure-level error. `ProcedureStoreError` to a fixed generic message. `PrincipalRequiredError` to a sign-in message and `st.stop()`.
- A history read that fails after a good save shows the result plus a history error.
- `source` is the uploaded file name. It is user-controlled, so the page shows error text with `st.text` or `st.code` (no markdown rendering). The error module already truncates the name to 80 characters and quotes it with `repr`.

### Upload size
- Streamlit buffers the full upload before the page runs, so a bounded read saves no memory.
- Add `.streamlit/config.toml` with `[server] maxUploadSize = 1` (MB, the minimum). A unit test reads the file with `tomllib` and asserts the value. No other page uses `st.file_uploader` today (checked in `src/ui/pages/`), so the 1 MB limit costs nothing now. The deployment task must confirm the app starts from the repo root so Streamlit reads this file (`docker/` start command).

### Scope
No migration. No change to the parser or the write path.

## Consequences
- The port grows by one method. Any other adapter must add it.
- The service takes bytes, a small step beyond its text-in contract. All callers get the same admin and input checks.
- History older than 100 revisions is stored but not shown.
- `PostgreSQLStore` gains one narrow factory, `procedure_repository()`, not the raw engine. It adds an import from the store module to the procedure adapter.
- A new `.streamlit/config.toml` limits every upload in the app to 1 MB.
- A UI-only change to the byte checks needs a core change.
- Follow-up (not in this task): draft and approval state, a content view and diff of old revisions.

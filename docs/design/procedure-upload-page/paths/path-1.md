# Path 1: single service, extend the existing port

Lens: one entry point. `ProcedureService` stays the only thing the page calls.

## Core idea
`ProcedureService` gets `list_revisions` and `import_procedure_bytes`. The byte checks (size, UTF-8) live in the service, so they are tested without Streamlit.

## Components
- `src/core/procedures/ports.py`: add `list_revisions(slug, limit) -> list[RevisionInfo]` to `ProcedureRepository`.
- `src/core/procedures/models.py`: frozen `RevisionInfo(revision, actor, created_at)`. Metadata only, never `content`.
- `src/plugins/relational_db/procedures.py`: `PostgresProcedureRepository.list_revisions`. Join to `ProcedureRow` by slug, order by revision desc, `LIMIT`. Uses `_store_errors("list_revisions")`.
- `src/core/procedures/service.py`: `list_revisions(slug)` and `import_procedure_bytes(data, *, source)`.
- `src/core/procedures/__init__.py`: export `RevisionInfo` and `MAX_YAML_BYTES`.
- `src/plugins/relational_db/postgres.py`: public read-only `engine` property on `PostgreSQLStore` (calls `_ensure_initialized()`).
- `src/ui/components/auth.py`: `get_procedure_service()`, following `get_store` and `get_redis`.
- `src/ui/pages/procedures.py`: new page, `require_admin()` first. `src/ui/app.py` registers it in the admin block.

## Contracts
- `list_revisions(slug) -> list[RevisionInfo]`: admin check first (`PrincipalRequiredError`). A malformed slug returns `[]` with no store call. Unknown slug returns `[]`. Newest first, cap 100. A store failure raises `ProcedureStoreError`.
- `import_procedure_bytes(data, *, source) -> ImportResult`: order is admin check, size over 262144 bytes, strict UTF-8, then `import_procedure`. Size and UTF-8 failures raise `ProcedureValidationError(source, None, reason)` before parse.

## Data flow
Page checks `file.size`, reads at most `MAX_YAML_BYTES + 1` bytes, calls the service, then maps the result or error to a view. The history table calls `list_revisions(slug)` after an upload or for a typed slug.

## Tests
Service unit tests with a fake repository (boundary 262144 and 262145 bytes, bad UTF-8, empty, 0 repository calls for non-admin). Adapter integration test (same YAML twice gives 1 then 1, changed gives 2, newest first, unknown slug empty, more than 100 rows capped). AppTest for the page with a stub service.

## Effort and risk
Effort M. Risks: the public `engine` property widens `PostgreSQLStore`. Streamlit buffers the upload up to `server.maxUploadSize` before the page sees it. The 100-row cap has no paging.

## Gives up
The port grows, so every adapter needs the new method. The service takes bytes, a small step beyond its text-in contract.

# Path 2: separate read side plus a presenter

Lens: CQRS-lite. The write path stays frozen. History is a new read port. A pure presenter turns upload bytes and errors into view data.

## Core idea
`ProcedureRepository` and `ProcedureService.import_procedure` stay unchanged. A new `ProcedureHistoryReader` port, a `HistoryService` and a Streamlit-free presenter carry the new behavior. The page only renders.

## Components
- `src/core/procedures/ports.py`: add `ProcedureHistoryReader.list_revisions(slug) -> list[RevisionInfo]`.
- `src/core/procedures/models.py`: frozen `RevisionInfo(revision, actor, created_at)`.
- `src/plugins/relational_db/procedures.py`: `PostgresProcedureHistoryReader(engine)`. One SELECT, order by revision desc, `LIMIT 100`.
- `src/core/procedures/history.py`: `HistoryService(reader)` with `list_revisions(slug)`. Admin check first. Malformed slug returns `[]`.
- `src/ui/presenters/procedures.py`: pure functions `present_upload(raw, name)`, `present_error(exc)`, `present_result(ImportResult)`, `present_history(rows)`.
- `src/ui/pages/procedures.py`: render only. `src/ui/app.py` registers it for admins.
- `src/plugins/relational_db/postgres.py`: public `engine` property on `PostgreSQLStore`.
- Wiring: a cached helper builds `ProcedureService` and `HistoryService` from `get_store().engine` (one pool).

## Contracts
- `HistoryService.list_revisions(slug)`: at most 100 items, newest first, `[]` for unknown or malformed slug. Errors: `PrincipalRequiredError`, `ProcedureStoreError`.
- `present_upload(raw, name) -> UploadInput | UploadRejected`: size check, then strict UTF-8, both before any parse. Messages hold no file content.
- `present_error(exc) -> ErrorView(kind, step_key, message)`: step error, procedure-level error, generic store message, or sign-in message with `stop=True`.

## Data flow
Page runs `require_admin()`, reads at most `MAX_YAML_BYTES + 1` bytes, calls `present_upload`. On acceptance it calls `import_procedure` and passes the result or error to the presenter. Then it calls `HistoryService.list_revisions` and renders the rows.

## Tests
Presenter tests in plain pytest. `HistoryService` with a fake reader. Reader integration test on the real DB. A few AppTests with mocks.

## Effort and risk
Effort M. Four new modules, one port, one adapter, one accessor. Risks: the `engine` property widens `PostgreSQLStore`. Presenter and page can drift.

## Gives up
It does not follow the requirement text that puts `list_revisions` on the repository port and `ProcedureService`. The page wires two services. A failed history read after a good save needs a page rule.

# Core (application kernel)

`core/` holds domain code, ports and cross-cutting concerns (security,
observability). `core/` imports only `config` and `data` from the project. It
never imports `agents`, `plugins`, `tasks` or `ui`.

- `security/` — auth, RBAC, tenant context (ADR-0013, ADR-0003)
- `observability/` — structlog JSON logging, OTel metrics/traces (ADR-0005)
- `procedures/` — procedure knowledge base for the bureaucracy assistant: `models`, `errors`, `parse` (YAML to a validated `Procedure`), `ports` (`ProcedureRepository`) and `service` (`ProcedureService`). The SQL adapter is `src/plugins/relational_db/procedures.py`.

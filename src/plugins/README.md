# Plugins (implementations)

The folder name is historical: there is no plugin system (ADR-0014). It holds
direct integrations.

- `relational_db/` — PostgreSQL: `postgres.py` provides `PostgreSQLStore`;
  schema via Alembic migrations.

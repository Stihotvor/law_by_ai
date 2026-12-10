"""Seed the curated procedures from ``data/procedures/*.yaml``.

Run after the migrations (``uv run alembic upgrade head``). The seed parses
every file first, with the file name as ``source``. If any file is invalid, or
two files share a slug, it writes nothing and exits non-zero. Then it imports
each file through ``ProcedureService`` as the admin principal ``system:seed``,
connected as ``lawbyai_app`` (``POSTGRES_URL``). The check and the import use
one ``today``. A rerun is safe: identical content writes nothing.

Usage: uv run python scripts/seed_db.py [directory]
"""

import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from sqlalchemy import Engine, create_engine

from config.settings import get_settings
from core.procedures import ProcedureService, SeedError, seed
from plugins.relational_db.procedures import PostgresProcedureRepository

DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "procedures"


def build_engine() -> Engine:
    """Return the engine on the app connection (``lawbyai_app``, ``POSTGRES_URL``)."""
    return create_engine(get_settings().postgres_url)


def build_service(engine: Engine, today: date) -> ProcedureService:
    """Return the service on *engine* with a clock fixed at *today*."""
    return ProcedureService(PostgresProcedureRepository(engine), today=lambda: today)


def main(argv: Sequence[str]) -> int:
    directory = Path(argv[0]) if argv else DATA_DIR
    today = date.today()
    engine = build_engine()
    try:
        report = seed(directory, build_service(engine, today), today)
    except SeedError as exc:
        print(exc, file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    for result in report.results:
        print(f"{result.slug} revision={result.revision} changed={result.changed}")
    print(f"skipped={report.skipped}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

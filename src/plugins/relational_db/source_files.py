"""PostgreSQL index of the source archive (``storage.source_archive``).

The table has no tenant: it lists files of public law. The app role only reads and inserts.
"""

from __future__ import annotations

from sqlalchemy import Engine, insert, select
from sqlalchemy.orm import Session

from data.models import SourceFileRow
from storage.source_archive import SourceRecord

__all__ = ["PostgresSourceIndex"]


class PostgresSourceIndex:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def newest(self, address: str) -> SourceRecord | None:
        with Session(self._engine) as session:
            row = session.scalars(
                select(SourceFileRow)
                .where(SourceFileRow.address == address)
                .order_by(SourceFileRow.received_at.desc())
                .limit(1)
            ).first()
            if row is None:
                return None
            return SourceRecord(row.address, row.sha256, row.size, row.changed)

    def add(self, record: SourceRecord) -> None:
        with Session(self._engine) as session, session.begin():
            session.execute(
                insert(SourceFileRow).values(
                    address=record.address,
                    sha256=record.sha256,
                    size=record.size,
                    changed=record.changed,
                )
            )

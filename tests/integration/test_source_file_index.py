"""The index of the source archive against a real PostgreSQL."""

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import ProgrammingError

from plugins.relational_db.source_files import PostgresSourceIndex
from storage.source_archive import SourceRecord

pytestmark = pytest.mark.integration

ADDRESS = "https://example.test/source-index"
OLD = SourceRecord(ADDRESS, "a" * 64, 3, "2026-01-01")
NEW = SourceRecord(ADDRESS, "b" * 64, 4, "")


@pytest.fixture
def index(postgres_url: str, owner_url: str) -> Iterator[PostgresSourceIndex]:
    app, owner = create_engine(postgres_url), create_engine(owner_url)
    yield PostgresSourceIndex(app)
    with owner.begin() as connection:
        connection.execute(text("DELETE FROM source_file WHERE address = :a"), {"a": ADDRESS})
    app.dispose()
    owner.dispose()


def test_gives_the_newest_row_of_an_address(index: PostgresSourceIndex) -> None:
    assert index.newest(ADDRESS) is None

    index.add(OLD)
    index.add(NEW)

    assert index.newest(ADDRESS) == NEW


@pytest.mark.parametrize(
    "statement", ["DELETE FROM source_file", "UPDATE source_file SET size = 1"]
)
def test_the_app_role_only_reads_and_inserts(postgres_url: str, statement: str) -> None:
    engine = create_engine(postgres_url)
    with engine.connect() as connection, pytest.raises(ProgrammingError, match="denied"):
        connection.execute(text(statement))
    engine.dispose()

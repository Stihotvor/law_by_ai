"""PostgresProcedureRepository.list_revisions against PostgreSQL.

The repository runs on the engine built by ``PostgreSQLStore.initialize`` (with
the ``apply_tenant_rls`` hook), not a bare engine. The owner ``lawbyai_owner``
removes the test procedures. Skipped if PostgreSQL is unreachable, except the
limit guard, which never opens a connection.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import date
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from core.procedures import (
    Procedure,
    ProcedureRepository,
    ProcedureService,
    ProcedureStoreError,
    Step,
)
from core.procedures.models import RevisionInfo
from core.security import ADMIN, RequestPrincipal, principal_context
from plugins.relational_db.postgres import PostgreSQLStore
from plugins.relational_db.procedures import PostgresProcedureRepository

pytestmark = pytest.mark.integration

ACTOR = "a@x.pl"


def _run(url: str, sql: str, **params: Any) -> None:
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(text(sql), params)
    finally:
        engine.dispose()


def _procedure(slug: str, step_text: str = "One.") -> Procedure:
    step = Step(
        key="step-0",
        text=step_text,
        source_url="https://example.gov.pl/pesel",
        last_checked=date(2026, 11, 1),
        verify_with_office="Ask the municipal office.",
    )
    return Procedure(schema_version=1, slug=slug, title="Get a PESEL", steps=(step,))


def _import(repo: ProcedureRepository, slug: str, times: int) -> None:
    for number in range(times):
        repo.save(_procedure(slug, step_text=f"Text {number}."), ACTOR)


@pytest.fixture
def slug(owner_url: str) -> Iterator[str]:
    made = f"t1rev-{uuid.uuid4().hex[:12]}"
    try:
        yield made
    finally:
        _run(
            owner_url,
            "DELETE FROM procedure_revision WHERE procedure_id IN "
            "(SELECT id FROM procedure WHERE slug = :slug)",
            slug=made,
        )
        _run(owner_url, "DELETE FROM procedure WHERE slug = :slug", slug=made)


@pytest.fixture
def repo(postgres_url: str) -> Iterator[ProcedureRepository]:
    store = PostgreSQLStore()
    store.initialize()
    try:
        yield store.procedure_repository()
    finally:
        store.close()


def test_two_imports_give_two_rows_newest_first(repo: ProcedureRepository, slug: str) -> None:
    _import(repo, slug, 2)

    rows = repo.list_revisions(slug, 100)

    assert len(rows) == 2
    assert all(isinstance(row, RevisionInfo) for row in rows)
    assert [row.revision for row in rows] == [2, 1]
    assert all(row.actor == ACTOR for row in rows)
    assert all(row.created_at.tzinfo is not None for row in rows)


def test_unknown_slug_gives_empty_list(repo: ProcedureRepository) -> None:
    assert repo.list_revisions("no-such-slug", 100) == []


@pytest.mark.parametrize("limit", [0, 101, -1])
def test_limit_outside_range_raises_value_error(limit: int) -> None:
    engine = create_engine("postgresql+psycopg://u:p@localhost:1/none")
    repo = PostgresProcedureRepository(engine)

    with pytest.raises(ValueError, match="limit"):
        repo.list_revisions("any-slug", limit)


def test_limit_cuts_the_result(repo: ProcedureRepository, slug: str) -> None:
    _import(repo, slug, 3)

    rows = repo.list_revisions(slug, 2)

    assert [row.revision for row in rows] == [3, 2]


def test_database_failure_raises_store_error(postgres_url: str) -> None:
    url = make_url(postgres_url).set(port=1)
    engine = create_engine(url, connect_args={"connect_timeout": 2})
    repo = PostgresProcedureRepository(engine)
    slug_text = "secret-slug-value"

    with pytest.raises(ProcedureStoreError) as info:
        repo.list_revisions(slug_text, 10)

    assert isinstance(info.value.__cause__, SQLAlchemyError)
    assert slug_text not in str(info.value)
    engine.dispose()


@pytest.mark.parametrize(
    ("count", "returned", "oldest"),
    [(120, 100, 21), (100, 100, 1), (101, 100, 2)],
)
def test_service_history_is_capped_at_100(
    repo: ProcedureRepository, slug: str, count: int, returned: int, oldest: int
) -> None:
    """QA-006 and QA-007: 120, 100 and 101 revisions."""
    _import(repo, slug, count)

    with principal_context(RequestPrincipal(ACTOR, ADMIN)):
        rows = ProcedureService(repo).list_revisions(slug)

    assert len(rows) == returned
    assert rows[0].revision == count
    assert rows[-1].revision == oldest


def test_get_revision_returns_the_old_content(repo: ProcedureRepository, slug: str) -> None:
    _import(repo, slug, 3)
    found = repo.get_revision(slug, 1)
    assert found is not None
    assert (found.revision, found.actor) == (1, ACTOR)
    assert found.procedure == _procedure(slug, "Text 0.").model_copy(update={"revision": 1})


def test_get_revision_unknown_gives_none(repo: ProcedureRepository, slug: str) -> None:
    _import(repo, slug, 1)
    assert repo.get_revision(slug, 2) is None
    assert repo.get_revision("no-such-slug", 1) is None


def test_service_diff_between_stored_revisions(repo: ProcedureRepository, slug: str) -> None:
    _import(repo, slug, 3)
    with principal_context(RequestPrincipal(ACTOR, ADMIN)):
        diff = ProcedureService(repo).diff_revisions(slug, 1, 3)
    assert "-  text: Text 0." in diff
    assert "+  text: Text 2." in diff


def test_unreadable_content_maps_to_store_error(
    repo: ProcedureRepository, slug: str, owner_url: str
) -> None:
    _import(repo, slug, 1)
    _run(
        owner_url,
        "INSERT INTO procedure_revision (procedure_id, revision, content, actor) "
        "SELECT id, 2, '{\"title\": \"SECRET\"}'::jsonb, 'x' FROM procedure WHERE slug = :slug",
        slug=slug,
    )
    with pytest.raises(ProcedureStoreError) as info:
        repo.get_revision(slug, 2)
    assert str(info.value) == "procedure store failed: get_revision"

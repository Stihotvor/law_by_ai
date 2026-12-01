"""Upload flow: ProcedureService bytes import and history on the store-built repository.

The repository comes from ``PostgreSQLStore.procedure_repository()`` (the engine
with the ``apply_tenant_rls`` hook). Nothing is mocked. The owner
``lawbyai_owner`` removes the test procedure, because the app role has no DELETE
on ``procedure``. Skipped if PostgreSQL is unreachable.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import create_engine, text

from core.procedures import ProcedureService
from core.security import ADMIN, RequestPrincipal, principal_context
from plugins.relational_db.postgres import PostgreSQLStore

pytestmark = pytest.mark.integration

ADMIN_EMAIL = "admin@example.com"

YAML_TEMPLATE = """\
schema_version: 1
slug: {slug}
title: "Get a PESEL"
steps:
  - key: step-one
    text: "{step_text}"
    source_url: https://example.gov.pl/pesel
    last_checked: 2026-11-01
    verify_with_office: "Ask the municipal office."
"""


def _yaml(slug: str, step_text: str = "One.") -> bytes:
    return YAML_TEMPLATE.format(slug=slug, step_text=step_text).encode("utf-8")


def _run(url: str, sql: str, **params: Any) -> None:
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(text(sql), params)
    finally:
        engine.dispose()


@pytest.fixture
def slug(owner_url: str) -> Iterator[str]:
    made = f"t6up-{uuid.uuid4().hex[:12]}"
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
def service(postgres_url: str) -> Iterator[ProcedureService]:
    store = PostgreSQLStore()
    store.initialize()
    try:
        with principal_context(RequestPrincipal(ADMIN_EMAIL, ADMIN)):
            yield ProcedureService(store.procedure_repository())
    finally:
        store.close()


def test_same_yaml_twice_is_unchanged(service: ProcedureService, slug: str) -> None:
    """Scenario: same YAML twice."""
    data = _yaml(slug)

    first = service.import_procedure_bytes(data)
    second = service.import_procedure_bytes(data)

    assert (first.revision, first.changed) == (1, True)
    assert (second.revision, second.changed) == (1, False)


def test_changed_yaml_is_revision_two(service: ProcedureService, slug: str) -> None:
    """Scenario: changed YAML."""
    service.import_procedure_bytes(_yaml(slug))

    result = service.import_procedure_bytes(_yaml(slug, "One, changed."))

    assert result.slug == slug
    assert (result.revision, result.changed) == (2, True)


def test_history_after_three_uploads(service: ProcedureService, slug: str) -> None:
    """Scenario: history after three uploads."""
    service.import_procedure_bytes(_yaml(slug))
    service.import_procedure_bytes(_yaml(slug))
    service.import_procedure_bytes(_yaml(slug, "One, changed."))

    rows = service.list_revisions(slug)

    assert [row.revision for row in rows] == [2, 1]
    assert all(row.actor == ADMIN_EMAIL for row in rows)
    assert all(row.created_at.tzinfo is not None for row in rows)

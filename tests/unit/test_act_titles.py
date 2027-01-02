"""``fetch_act_titles``: what each answer of the Sejm stores, with fakes."""

from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
from sqlalchemy.dialects import postgresql

from agents.fetch.errors import DocumentNotFoundError, FetchTransportError, PayloadError
from core.document_links import ActTitle
from core.security import get_current_tenant, tenant_context
from plugins.relational_db import act_titles as store_module
from storage.advisory_lock import AdvisoryLockTimeout
from tasks import act_titles

KEYS = ["DU/2000/1", "DU/2000/2", "DU/2000/3"]


class FakeFetcher:
    answers: ClassVar[dict[str, Any]] = {}

    def __enter__(self) -> FakeFetcher:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def make_ref(self, source: str, external_id: str) -> str:
        assert source == "sejm_eli"
        return external_id

    def get_document_meta(self, source: str, ref: str) -> Any:
        answer = self.answers[ref]
        if isinstance(answer, Exception):
            raise answer
        return answer


class FakeStore:
    keys: ClassVar[list[str]] = []
    saved: ClassVar[list[ActTitle]] = []

    def __init__(self, _engine: object) -> None:
        pass

    def missing(self, limit: int) -> list[str]:
        return self.keys[:limit]

    def save(self, act: ActTitle) -> None:
        self.saved.append(act)


def _meta(title: str, html: bool = True) -> Any:
    return SimpleNamespace(title=title, extra={"text_html": html, "text_pdf": True})


@pytest.fixture(autouse=True)
def fakes(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeStore.keys[:] = KEYS
    FakeStore.saved.clear()
    FakeFetcher.answers.clear()
    monkeypatch.setattr(act_titles, "PostgresActTitleStore", FakeStore)
    monkeypatch.setattr(act_titles, "DocumentFetcherAgent", FakeFetcher)


def test_a_missing_or_unreadable_act_is_stored_without_a_title() -> None:
    FakeFetcher.answers.update(
        zip(
            KEYS,
            [_meta("One", html=False), DocumentNotFoundError("x"), PayloadError("y")],
            strict=True,
        )
    )
    engine: Any = None
    assert act_titles._fill(engine) == 3
    assert FakeStore.saved == [
        ActTitle(KEYS[0], "One", text_pdf=True),
        ActTitle(KEYS[1], None),
        ActTitle(KEYS[2], None),
    ]


def test_an_outage_stops_the_run_and_stores_nothing_for_that_act() -> None:
    FakeFetcher.answers.update(
        zip(KEYS, [_meta("One"), FetchTransportError("down"), _meta("Three")], strict=True)
    )
    engine: Any = None
    assert act_titles._fill(engine) == 1
    assert [act.law_key for act in FakeStore.saved] == KEYS[:1]


def test_the_run_stops_at_its_time_limit() -> None:
    FakeFetcher.answers.update({key: _meta(key) for key in KEYS})
    ticks = iter([0.0, 1.0, act_titles.RUN_SECONDS + 1.0])
    engine: Any = None
    assert act_titles._fill(engine, clock=lambda: next(ticks)) == 1


def test_nothing_missing_sends_no_request() -> None:
    FakeStore.keys.clear()
    engine: Any = None
    assert act_titles._fill(engine) == 0


class FakeEngine:
    disposed = False

    def connect(self) -> Any:
        return nullcontext(object())

    def dispose(self) -> None:
        self.disposed = True


@pytest.mark.parametrize(("busy", "saved"), [(False, 3), (True, 0)])
def test_the_task_runs_once_at_a_time(
    monkeypatch: pytest.MonkeyPatch, busy: bool, saved: int
) -> None:
    def lock(*_: object) -> Any:
        if busy:
            raise AdvisoryLockTimeout(1, 0, None)
        return nullcontext()

    engine = FakeEngine()
    FakeFetcher.answers.update({key: _meta(key) for key in KEYS})
    monkeypatch.setattr(act_titles, "_make_engine", lambda: engine)
    monkeypatch.setattr(act_titles, "advisory_lock", lock)
    assert act_titles.fetch_act_titles() == saved
    assert engine.disposed


def test_the_task_has_a_small_engine() -> None:
    engine = act_titles._make_engine()
    assert engine.pool.size() == 2  # type: ignore[attr-defined]
    engine.dispose()


class FakeSession:
    def __init__(self) -> None:
        self.sql: list[str] = []
        self.tenants: list[str | None] = []

    def __call__(self, _engine: object) -> FakeSession:
        return self

    def __enter__(self) -> FakeSession:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def begin(self) -> FakeSession:
        return self

    def execute(self, stmt: Any) -> FakeSession:
        self.sql.append(" ".join(str(stmt.compile(dialect=postgresql.dialect())).split()))
        self.tenants.append(get_current_tenant())
        return self

    def scalars(self) -> list[str]:
        return KEYS


def test_the_store_reads_shared_documents_with_no_tenant(monkeypatch: pytest.MonkeyPatch) -> None:
    session = FakeSession()
    monkeypatch.setattr(store_module, "Session", session)
    engine: Any = None
    store = store_module.PostgresActTitleStore(engine)
    with tenant_context("A"):
        assert store.missing(5) == KEYS
    store.save(ActTitle(KEYS[0], "One"))
    assert not session.tenants[0]
    assert "legal_document.tenant_id IS NULL" in session.sql[0]
    assert "ON CONFLICT (law_key) DO UPDATE" in session.sql[1]
    # A failing act stops its run, so each run takes the keys in another order.
    assert "GROUP BY document_link.target_law ORDER BY random()" in session.sql[0]

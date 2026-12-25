"""The purge task with a fake store, and the beat entry."""

from __future__ import annotations

import logging

import pytest

from tasks import purge
from tasks.celery_app import PURGE_EXPIRED_ANSWERS, PURGE_EXPIRED_PROGRESS, app

DAYS = 45


def test_beat_schedule_has_the_daily_answer_entry() -> None:
    schedule = app.conf.beat_schedule
    assert len(schedule) == 3
    entry = schedule["purge-expired-answers"]
    assert entry["task"] == PURGE_EXPIRED_ANSWERS
    assert entry["schedule"].hour == {3}
    assert entry["schedule"].minute == {0}
    assert PURGE_EXPIRED_ANSWERS in app.tasks or "tasks.purge" in app.conf.include


def test_beat_schedule_has_the_daily_progress_entry() -> None:
    entry = app.conf.beat_schedule["purge-expired-progress"]
    assert entry["task"] == PURGE_EXPIRED_PROGRESS
    assert (entry["schedule"].hour, entry["schedule"].minute) == ({3}, {20})


class FakeEngine:
    def __init__(self) -> None:
        self.disposed = False

    def dispose(self) -> None:
        self.disposed = True


class FakeStore:
    def __init__(self, count: int) -> None:
        self.count = count
        self.calls: list[tuple[int, int]] = []

    def purge_expired(self, retention_days: int, batch: int) -> int:
        self.calls.append((retention_days, batch))
        return self.count


def _patch_task(monkeypatch: pytest.MonkeyPatch, engine: FakeEngine, store: FakeStore) -> None:
    monkeypatch.setattr(purge, "_make_engine", lambda: engine)
    monkeypatch.setattr(purge, "PostgresAnswerStore", lambda _engine: store)
    monkeypatch.setattr(
        purge, "get_settings", lambda: type("S", (), {"answer_retention_days": DAYS})()
    )


def test_task_makes_one_call_logs_and_disposes_engine(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    engine, store = FakeEngine(), FakeStore(1005)
    _patch_task(monkeypatch, engine, store)
    with caplog.at_level(logging.INFO, logger=purge.__name__):
        assert purge.purge_expired_answers() == 1005
    assert store.calls == [(DAYS, 10000)]
    assert engine.disposed
    assert "deleted=1005 retention_days=45" in caplog.text


def test_task_disposes_engine_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = FakeEngine()

    class Broken:
        def purge_expired(self, retention_days: int, batch: int) -> int:
            raise RuntimeError("boom")

    _patch_task(monkeypatch, engine, Broken())  # type: ignore[arg-type]
    with pytest.raises(RuntimeError):
        purge.purge_expired_answers()
    assert engine.disposed


def test_make_engine_is_small_and_uses_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def fake_create(url: str, **kw: object) -> str:
        captured.update(url=url, **kw)
        return "engine"

    monkeypatch.setattr(purge, "create_engine", fake_create)
    monkeypatch.setattr(purge, "get_settings", lambda: type("S", (), {"postgres_url": "pg://x"})())
    assert purge._make_engine() == "engine"  # type: ignore[comparison-overlap]
    assert captured == {"url": "pg://x", "future": True, "pool_size": 1, "max_overflow": 0}


def test_progress_purge_uses_the_answer_retention_logs_and_disposes_engine(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    engine, store = FakeEngine(), FakeStore(12)
    _patch_task(monkeypatch, engine, store)
    monkeypatch.setattr(purge, "PostgresProgressStore", lambda _engine: store)
    with caplog.at_level(logging.INFO, logger=purge.__name__):
        assert purge.purge_expired_progress() == 12
    assert store.calls == [(DAYS, 10000)]
    assert engine.disposed
    assert "progress purge done: deleted=12 retention_days=45" in caplog.text


def test_failed_task_purge_makes_one_call_logs_and_disposes_engine(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    engine, store = FakeEngine(), FakeStore(7)
    monkeypatch.setattr(purge, "_make_engine", lambda: engine)
    monkeypatch.setattr(purge, "PostgresFailedTaskStore", lambda _engine: store)
    monkeypatch.setattr(
        purge, "get_settings", lambda: type("S", (), {"failed_task_retention_days": 31})()
    )
    with caplog.at_level(logging.INFO, logger=purge.__name__):
        assert purge.purge_expired_failed_tasks() == 7
    assert store.calls == [(31, 10000)]
    assert engine.disposed
    assert "deleted=7 retention_days=31" in caplog.text

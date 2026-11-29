"""Batch loop of the purge task with a fake store, and the beat entry."""

from __future__ import annotations

import logging

import pytest

from tasks import purge
from tasks.celery_app import PURGE_EXPIRED_ANSWERS, app

BATCH = 1000
DAYS = 90


class FakeStore:
    """Returns the scripted counts; repeats the last one when the script runs out."""

    def __init__(self, counts: list[int]) -> None:
        self.counts = counts
        self.calls: list[tuple[int, int]] = []

    def purge_expired(self, retention_days: int, batch: int) -> int:
        self.calls.append((retention_days, batch))
        index = min(len(self.calls), len(self.counts)) - 1
        return self.counts[index]


def test_empty_table_makes_one_call() -> None:
    store = FakeStore([0])
    assert purge.run_purge(store, DAYS, BATCH, 1000) == 0
    assert store.calls == [(DAYS, BATCH)]


def test_loops_until_a_short_batch() -> None:
    store = FakeStore([1000, 1000, 500])
    assert purge.run_purge(store, DAYS, BATCH, 1000) == 2500
    assert len(store.calls) == 3


def test_a_full_last_batch_needs_one_more_call() -> None:
    store = FakeStore([1000, 1000, 0])
    assert purge.run_purge(store, DAYS, BATCH, 1000) == 2000
    assert len(store.calls) == 3


def test_cap_stops_the_loop_with_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    store = FakeStore([BATCH])
    with caplog.at_level(logging.WARNING, logger=purge.__name__):
        assert purge.run_purge(store, DAYS, BATCH, 5) == 5 * BATCH
    assert len(store.calls) == 5
    assert "call cap" in caplog.text


def test_no_warning_when_the_last_call_is_short(caplog: pytest.LogCaptureFixture) -> None:
    store = FakeStore([BATCH, 10])
    with caplog.at_level(logging.WARNING, logger=purge.__name__):
        purge.run_purge(store, DAYS, BATCH, 2)
    assert caplog.text == ""


def test_a_store_error_propagates() -> None:
    class Broken:
        def purge_expired(self, retention_days: int, batch: int) -> int:
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        purge.run_purge(Broken(), DAYS, BATCH, 3)


def test_constants_follow_the_decision() -> None:
    assert (purge.BATCH, purge.MAX_CALLS) == (1000, 1000)


def test_beat_schedule_has_one_daily_entry() -> None:
    schedule = app.conf.beat_schedule
    assert len(schedule) == 1
    entry = next(iter(schedule.values()))
    assert entry["task"] == PURGE_EXPIRED_ANSWERS
    assert entry["schedule"].hour == {3}
    assert entry["schedule"].minute == {0}
    assert PURGE_EXPIRED_ANSWERS in app.tasks or "tasks.purge" in app.conf.include


class FakeEngine:
    def __init__(self) -> None:
        self.disposed = False

    def dispose(self) -> None:
        self.disposed = True


def _patch_task(
    monkeypatch: pytest.MonkeyPatch, engine: FakeEngine, counts: list[int]
) -> list[object]:
    seen: list[object] = []
    store = FakeStore(counts)

    def make_store(arg: object) -> FakeStore:
        seen.append(arg)
        return store

    monkeypatch.setattr(purge, "_make_engine", lambda: engine)
    monkeypatch.setattr(purge, "PostgresAnswerStore", make_store)
    monkeypatch.setattr(
        purge, "get_settings", lambda: type("S", (), {"answer_retention_days": 45})()
    )
    seen.append(store)
    return seen


def test_task_runs_purge_and_disposes_engine(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    engine = FakeEngine()
    seen = _patch_task(monkeypatch, engine, [1000, 5])
    with caplog.at_level(logging.INFO, logger=purge.__name__):
        assert purge.purge_expired_answers() == {"deleted": 1005}
    assert seen[1:] == [engine]
    assert seen[0].calls == [(45, 1000), (45, 1000)]  # type: ignore[attr-defined]
    assert engine.disposed
    assert "deleted=1005 retention_days=45" in caplog.text


def test_task_disposes_engine_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = FakeEngine()
    _patch_task(monkeypatch, engine, [0])

    def boom(*_a: object) -> int:
        raise RuntimeError("boom")

    monkeypatch.setattr(purge, "run_purge", boom)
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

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

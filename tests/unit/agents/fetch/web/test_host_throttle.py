import threading

import pytest

from agents.fetch.web.throttle import HostThrottles


class Fake:
    def __init__(self) -> None:
        self.now = 100.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def test_same_host_gap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WEB_MIN_INTERVAL", "2.0")
    fake = Fake()
    throttles = HostThrottles(clock=fake.clock, sleep=fake.sleep)
    throttles.wait("a.pl")
    throttles.wait("a.pl")
    assert len(fake.sleeps) == 1
    assert fake.sleeps[0] >= 2.0


def test_two_hosts_do_not_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WEB_MIN_INTERVAL", "2.0")
    fake = Fake()
    throttles = HostThrottles(clock=fake.clock, sleep=fake.sleep)
    throttles.wait("a.pl")
    throttles.wait("b.pl")
    assert fake.sleeps == []


def test_dict_lock_is_free_during_a_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WEB_MIN_INTERVAL", "2.0")
    fake = Fake()
    results: list[bool] = []
    holder: dict[str, HostThrottles] = {}

    def sleep(seconds: float) -> None:
        lock: threading.Lock = holder["t"]._lock  # type: ignore[attr-defined]
        got = lock.acquire(blocking=False)
        results.append(got)
        if got:
            lock.release()
        fake.sleep(seconds)

    throttles = HostThrottles(clock=fake.clock, sleep=sleep)
    holder["t"] = throttles
    throttles.wait("a.pl")
    throttles.wait("a.pl")
    assert results == [True]


def test_interval_change_takes_effect(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = Fake()
    throttles = HostThrottles(clock=fake.clock, sleep=fake.sleep)
    monkeypatch.setenv("WEB_MIN_INTERVAL", "1.0")
    throttles.wait("a.pl")
    monkeypatch.setenv("WEB_MIN_INTERVAL", "3.0")
    throttles.wait("a.pl")
    assert fake.sleeps == [3.0]

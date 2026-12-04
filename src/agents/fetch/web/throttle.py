"""Per-host request spacing for the web source."""

import threading
import time
from collections.abc import Callable

from agents.fetch.shared import Throttle
from config.settings import get_settings


def _interval() -> float:
    return get_settings().web_min_interval


class HostThrottles:
    """One ``Throttle`` per host, so two hosts never wait for each other.

    The dict of throttles is unbounded; the decision accepts this. The dict
    lock is released before any wait, so a sleeping host never blocks others.
    """

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._throttles: dict[str, Throttle] = {}

    def wait(self, host: str, deadline: float | None = None) -> None:
        """Sleep out the gap for ``host``; ``deadline`` is on the throttle clock."""
        with self._lock:
            throttle = self._throttles.get(host)
            if throttle is None:
                throttle = Throttle(_interval, clock=self._clock, sleep=self._sleep)
                self._throttles[host] = throttle
        throttle.wait(deadline)

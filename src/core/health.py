"""Health check for the backing services (PostgreSQL, Redis, Qdrant and Memgraph).

``health()`` never raises. Each probe runs in its own thread and all probes share one
deadline of ``PROBE_TIMEOUT_S`` seconds. A failed probe logs the service name and the
exception class only, never the exception text.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from concurrent.futures import Future, ThreadPoolExecutor, wait
from typing import Protocol

import httpx
import redis
from redis.backoff import NoBackoff
from redis.retry import Retry
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from config.settings import get_settings
from storage.memgraph import MemgraphStore

_log = logging.getLogger(__name__)

PROBE_TIMEOUT_S = 2


class Probe(Protocol):
    """A check that returns when the service answers and raises otherwise."""

    def __call__(self) -> None: ...


def probe_redis() -> None:
    """Send PING over a dedicated client without retry."""
    client = redis.Redis.from_url(  # pyright: ignore[reportUnknownMemberType]
        get_settings().redis_url,
        retry=Retry(NoBackoff(), 0),
        socket_connect_timeout=PROBE_TIMEOUT_S,
        socket_timeout=PROBE_TIMEOUT_S,
    )
    try:
        client.ping()  # pyright: ignore[reportUnknownMemberType]
    finally:
        client.close()


def probe_postgres() -> None:
    """Run ``SELECT 1`` over a dedicated engine that is always disposed."""
    engine = create_engine(
        get_settings().postgres_url,
        poolclass=NullPool,
        connect_args={
            "connect_timeout": PROBE_TIMEOUT_S,
            "options": f"-c statement_timeout={PROBE_TIMEOUT_S * 1000}",
        },
    )
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    finally:
        engine.dispose()


def probe_qdrant() -> None:
    """GET ``/readyz`` (no key is sent) and raise unless Qdrant answers 2xx within the deadline."""
    url = get_settings().qdrant_url.rstrip("/") + "/readyz"
    timeout = httpx.Timeout(PROBE_TIMEOUT_S)
    response = httpx.get(url, timeout=timeout, follow_redirects=False, trust_env=False)
    response.raise_for_status()


def probe_memgraph() -> None:
    """Log in and run ``RETURN 1`` within the probe deadline."""
    with MemgraphStore(get_settings(), timeout=PROBE_TIMEOUT_S) as store:
        store.ping()


def _default_probes() -> dict[str, Probe]:
    return {
        "postgres": probe_postgres,
        "redis": probe_redis,
        "qdrant": probe_qdrant,
        "memgraph": probe_memgraph,
    }


def _outcome(name: str, future: Future[None], done: set[Future[None]]) -> str:
    if future not in done:
        _log.warning("health probe failed: %s %s", name, TimeoutError.__name__)
        return "down"
    error = future.exception()
    if error is not None:
        _log.warning("health probe failed: %s %s", name, type(error).__name__)
        return "down"
    return "up"


def health(probes: Mapping[str, Probe] | None = None) -> dict[str, str]:
    """Return the state of each service and an overall ``ok`` or ``degraded`` status."""
    active = _default_probes() if probes is None else dict(probes)
    executor = ThreadPoolExecutor(max_workers=max(1, len(active)))
    try:
        futures = {name: executor.submit(probe) for name, probe in active.items()}
        done, _ = wait(futures.values(), timeout=PROBE_TIMEOUT_S)
        result = {name: _outcome(name, fut, done) for name, fut in futures.items()}
    except Exception as exc:
        _log.warning("health probe failed: orchestration %s", type(exc).__name__)
        result = dict.fromkeys(active, "down")
    finally:
        executor.shutdown(wait=False, cancel_futures=True)
    result["status"] = "ok" if all(v == "up" for v in result.values()) else "degraded"
    return result

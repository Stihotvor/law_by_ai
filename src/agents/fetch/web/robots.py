"""Robots policy: one robots.txt per host, with size cap and redirect limit."""

import logging
import threading
import time
from collections.abc import Callable
from enum import StrEnum
from urllib.parse import SplitResult, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from agents.fetch.errors import FetchError, FetchTransportError
from agents.fetch.strategies._hosts import check_public_host
from config.settings import get_settings

USER_AGENT = "LawByAIBot/1.0"
MAX_ROBOTS_BYTES = 512 * 1024
MAX_REDIRECTS = 3
_CHUNK = 16 * 1024
_OK = 200
_NOT_FOUND = 404
_DENIED = frozenset({401, 403})
_REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})

_log = logging.getLogger(__name__)


class RobotsDecision(StrEnum):
    ALLOW = "allow"
    DISALLOW = "disallow"
    UNAVAILABLE = "unavailable"


class _Unavailable(Exception):
    """robots.txt could not be read."""


class _Expired(FetchTransportError):
    """The total deadline ran out while robots.txt was being read."""

    def __init__(self) -> None:
        super().__init__("total timeout")


def public_only(host: str) -> None:
    check_public_host(host, allow_private=False)


def _parser(lines: list[str]) -> RobotFileParser:
    parser = RobotFileParser()
    parser.parse(lines)
    return parser


_ALLOW_ALL = _parser([])
_DENY_ALL = _parser(["User-agent: *", "Disallow: /"])


_DEFAULT_PORTS = {"https": 443, "http": 80}


def _host_key(parts: SplitResult) -> tuple[str, str, int | None]:
    port = parts.port or _DEFAULT_PORTS.get(parts.scheme)
    return (parts.scheme, (parts.hostname or "").lower(), port)


def _robots_url(parts: SplitResult) -> str:
    """Build the robots.txt URL from scheme, host and a non-default port only."""
    host = (parts.hostname or "").lower()
    if ":" in host:
        host = f"[{host}]"
    port = parts.port
    suffix = f":{port}" if port and port != _DEFAULT_PORTS.get(parts.scheme) else ""
    return f"{parts.scheme}://{host}{suffix}/robots.txt"


class RobotsPolicy:
    """Answer whether a URL may be fetched, caching one verdict per host."""

    def __init__(
        self,
        client: httpx.Client,
        *,
        check_host: Callable[[str], None] = public_only,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client
        self._check_host = check_host
        self._clock = clock
        self._cache: dict[tuple[str, str, int | None], RobotFileParser] = {}
        self._lock = threading.Lock()

    def check(self, url: str, deadline: float | None = None) -> RobotsDecision:
        """Decide for ``url``; ``deadline`` is on the policy clock and caps each request.

        Raises ``FetchTransportError("total timeout")`` when the deadline has passed.
        """
        parts = urlsplit(url)
        key = _host_key(parts)
        # The lock is held across the fetch on purpose: it guarantees one
        # robots.txt request per new host, and the fetch is bounded by the
        # client timeout, size cap, redirect limit and the deadline. Failures
        # are not cached.
        with self._lock:
            parser = self._cache.get(key)
            if parser is None:
                try:
                    parser = self._load(_robots_url(parts), deadline)
                except _Unavailable:
                    return RobotsDecision.UNAVAILABLE
                self._cache[key] = parser
        return self._decide(parser, url)

    @staticmethod
    def _decide(parser: RobotFileParser, url: str) -> RobotsDecision:
        if parser.can_fetch(USER_AGENT, url):
            return RobotsDecision.ALLOW
        return RobotsDecision.DISALLOW

    def _load(self, robots_url: str, deadline: float | None) -> RobotFileParser:
        try:
            return self._load_following(robots_url, deadline)
        except _Expired:
            raise
        except httpx.HTTPError as exc:
            _log.warning("robots.txt request failed: %s", type(exc).__name__)
        except FetchError as exc:
            _log.warning("robots.txt address check failed: %s", type(exc).__name__)
        raise _Unavailable

    def _timeout(self, deadline: float | None) -> httpx.Timeout:
        if deadline is None:
            return self._client.timeout
        left = deadline - self._clock()
        if left <= 0:
            raise _Expired
        return httpx.Timeout(min(get_settings().fetch_http_timeout, left))

    def _load_following(self, robots_url: str, deadline: float | None) -> RobotFileParser:
        url = robots_url
        for _ in range(MAX_REDIRECTS + 1):
            self._check_host(urlsplit(url).hostname or "")
            timeout = self._timeout(deadline)
            with self._client.stream(
                "GET",
                url,
                headers={"User-Agent": USER_AGENT},
                follow_redirects=False,
                timeout=timeout,
            ) as response:
                if response.status_code not in _REDIRECT_CODES:
                    return self._parse(response)
                url = self._next_url(url, response)
        _log.warning("robots.txt redirected more than %d times", MAX_REDIRECTS)
        raise _Unavailable

    @staticmethod
    def _next_url(url: str, response: httpx.Response) -> str:
        location = response.headers.get("Location")
        target = urljoin(url, location) if location else ""
        if not target.startswith("https://"):
            _log.warning("robots.txt redirect refused")
            raise _Unavailable
        return target

    @staticmethod
    def _parse(response: httpx.Response) -> RobotFileParser:
        status = response.status_code
        if status == _NOT_FOUND:
            return _ALLOW_ALL
        if status in _DENIED:
            return _DENY_ALL
        if status != _OK:
            _log.warning("robots.txt answered HTTP %d", status)
            raise _Unavailable
        body = bytearray()
        for chunk in response.iter_bytes(_CHUNK):
            body.extend(chunk)
            if len(body) > MAX_ROBOTS_BYTES:
                _log.warning("robots.txt is over %d bytes", MAX_ROBOTS_BYTES)
                raise _Unavailable
        return _parser(body.decode("utf-8", errors="replace").splitlines())

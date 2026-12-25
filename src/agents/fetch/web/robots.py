"""Robots policy: one robots.txt per host, read with an RFC 9309 matcher.

The file is size-capped, redirects are limited and every request waits on the
per-host interval. Addresses are checked before each request; the connection is
not pinned to the checked address (accepted gap of ADR-0016, as for the REST
strategy).
"""

import logging
import re
import string
import threading
import time
from collections.abc import Callable
from enum import StrEnum
from urllib.parse import SplitResult, urljoin, urlsplit

import httpx

from agents.fetch.errors import FetchError, FetchTransportError
from agents.fetch.strategies._hosts import check_public_host
from config.settings import get_settings

USER_AGENT = "LawByAIBot/1.0"
MAX_ROBOTS_BYTES = 512 * 1024
MAX_REDIRECTS = 3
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


_AGENT_TOKEN = USER_AGENT.partition("/")[0].lower()


_ESCAPE_RE = re.compile(r"%([0-9A-Fa-f]{2})")
_UNRESERVED = frozenset(string.ascii_letters + string.digits + "-._~")


def _unescape(match: re.Match[str]) -> str:
    char = chr(int(match.group(1), 16))
    return char if char in _UNRESERVED else match.group(0).upper()


def _normalise(text: str) -> str:
    """Decode percent-encoded unreserved octets and upper-case the other escapes."""
    return _ESCAPE_RE.sub(_unescape, text)


def _matches(pattern: str, path: str) -> bool:
    """Match a robots path pattern (``*`` wildcard, trailing ``$`` anchor) at the path start."""
    anchored = pattern.endswith("$")
    parts = (pattern[:-1] if anchored else pattern).split("*")
    if not path.startswith(parts[0]):
        return False
    pos = len(parts[0])
    if len(parts) == 1:
        return not anchored or pos == len(path)
    for middle in parts[1:-1]:
        index = path.find(middle, pos)
        if index < 0:
            return False
        pos = index + len(middle)
    last = parts[-1]
    if anchored:
        return path.endswith(last) and len(path) - len(last) >= pos
    return path.find(last, pos) >= 0


class _Group:
    def __init__(self) -> None:
        self.agents: list[str] = []
        self.rules: list[tuple[bool, str]] = []


class _Rules:
    """Allow and disallow rules for our agent, chosen by RFC 9309 group selection."""

    def __init__(self, lines: list[str]) -> None:
        self._rules = self._select(self._groups(lines))

    @staticmethod
    def _groups(lines: list[str]) -> list[_Group]:
        groups: list[_Group] = []
        current: _Group | None = None
        for raw in lines:
            field, sep, value = raw.partition("#")[0].partition(":")
            field = field.strip().lower()
            value = value.strip()
            if not sep:
                continue
            if field == "user-agent":
                if current is None or current.rules:
                    current = _Group()
                    groups.append(current)
                current.agents.append(value.lower())
            elif field in ("allow", "disallow") and current is not None:
                current.rules.append((field == "allow", _normalise(value)))
        return groups

    @staticmethod
    def _select(groups: list[_Group]) -> list[tuple[bool, str]]:
        for agent in (_AGENT_TOKEN, "*"):
            chosen = [g for g in groups if agent in g.agents]
            if chosen:
                return [rule for group in chosen for rule in group.rules if rule[1]]
        return []

    def allows(self, path: str) -> bool:
        """The longest matching pattern wins; Allow wins a tie; no match allows."""
        best = (-1, True)
        path = _normalise(path)
        for allow, pattern in self._rules:
            if _matches(pattern, path):
                best = max(best, (len(pattern), allow))
        return best[1]


_ALLOW_ALL = _Rules([])
_DENY_ALL = _Rules(["User-agent: *", "Disallow: /"])


def _lock_timeout(left: float | None) -> float:
    """``Lock.acquire`` timeout for the time left; ``-1`` waits without limit."""
    return -1.0 if left is None else left


def _target(parts: SplitResult) -> str:
    path = parts.path or "/"
    return f"{path}?{parts.query}" if parts.query else path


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
    """Answer whether a URL may be fetched, caching one verdict per host.

    ``wait`` is called before every robots request. It must be the ``wait`` of the
    same ``HostThrottles`` instance the ``WebFetcher`` uses, so that robots and
    page requests of one host share one interval counter (``build_web_fetcher``
    wires it so). Responses with a content encoding are refused, so every network
    read passes the deadline check.
    """

    def __init__(
        self,
        client: httpx.Client,
        *,
        check_host: Callable[[str], None] = public_only,
        clock: Callable[[], float] = time.monotonic,
        wait: Callable[[str, float | None], None],
    ) -> None:
        self._client = client
        self._wait = wait
        self._check_host = check_host
        self._clock = clock
        self._cache: dict[tuple[str, str, int | None], _Rules] = {}
        self._guard = threading.Lock()
        self._locks: dict[tuple[str, str, int | None], threading.Lock] = {}

    def check(self, url: str, deadline: float | None = None) -> RobotsDecision:
        """Decide for ``url``; ``deadline`` is on the policy clock and caps each request.

        Raises ``FetchTransportError("total timeout")`` when the deadline has passed.
        """
        parts = urlsplit(url)
        key = _host_key(parts)
        self._remaining(deadline)
        parser = self._cache.get(key) or self._load_once(key, parts, deadline)
        if parser is None:
            return RobotsDecision.UNAVAILABLE
        return self._decide(parser, parts)

    def _load_once(
        self,
        key: tuple[str, str, int | None],
        parts: SplitResult,
        deadline: float | None,
    ) -> _Rules | None:
        """Load robots.txt under the host lock; ``None`` when it is unavailable.

        One lock per host: exactly one robots.txt request per new host, and a slow
        host never blocks another. A waiter gives up at the deadline. Failures are
        not cached.
        """
        lock = self._host_lock(key, deadline)
        if not lock.acquire(timeout=_lock_timeout(self._remaining(deadline))):
            raise _Expired
        try:
            self._remaining(deadline)
            parser = self._cache.get(key)
            if parser is None:
                try:
                    parser = self._load(_robots_url(parts), deadline)
                except _Unavailable:
                    return None
                self._cache[key] = parser
            return parser
        finally:
            lock.release()

    def _remaining(self, deadline: float | None) -> float | None:
        """Seconds left until ``deadline`` (``None`` without one); raise when none are."""
        if deadline is None:
            return None
        left = deadline - self._clock()
        if left <= 0:
            raise _Expired
        return left

    def _host_lock(
        self, key: tuple[str, str, int | None], deadline: float | None
    ) -> threading.Lock:
        """Return the lock of ``key``; the short guard wait is bounded by the deadline too."""
        if not self._guard.acquire(timeout=_lock_timeout(self._remaining(deadline))):
            raise _Expired
        try:
            return self._locks.setdefault(key, threading.Lock())
        finally:
            self._guard.release()

    @staticmethod
    def _decide(parser: _Rules, parts: SplitResult) -> RobotsDecision:
        if parser.allows(_target(parts)):
            return RobotsDecision.ALLOW
        return RobotsDecision.DISALLOW

    def _load(self, robots_url: str, deadline: float | None) -> _Rules:
        try:
            return self._load_following(robots_url, deadline)
        except _Expired:
            raise
        except httpx.HTTPError as exc:
            _log.warning("robots.txt request failed: %s", type(exc).__name__)
        except FetchError as exc:
            _log.warning("robots.txt address check failed: %s", type(exc).__name__)
        raise _Unavailable

    def _wait_turn(self, host: str, deadline: float | None) -> None:
        try:
            self._wait(host, deadline)
        except FetchTransportError:
            raise _Expired from None

    def _timeout(self, deadline: float | None) -> httpx.Timeout:
        if deadline is None:
            return self._client.timeout
        left = deadline - self._clock()
        if left <= 0:
            raise _Expired
        return httpx.Timeout(min(get_settings().fetch_http_timeout, left))

    def _load_following(self, robots_url: str, deadline: float | None) -> _Rules:
        url = robots_url
        for _ in range(MAX_REDIRECTS + 1):
            host = urlsplit(url).hostname or ""
            self._check_host(host)
            self._wait_turn(host, deadline)
            timeout = self._timeout(deadline)
            with self._client.stream(
                "GET",
                url,
                headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"},
                follow_redirects=False,
                timeout=timeout,
            ) as response:
                if response.status_code not in _REDIRECT_CODES:
                    return self._parse(response, deadline)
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

    def _parse(self, response: httpx.Response, deadline: float | None) -> _Rules:
        status = response.status_code
        if status == _NOT_FOUND:
            return _ALLOW_ALL
        if status in _DENIED:
            return _DENY_ALL
        if status != _OK:
            _log.warning("robots.txt answered HTTP %d", status)
            raise _Unavailable
        encoding = response.headers.get("Content-Encoding", "identity").strip().lower()
        if encoding not in ("", "identity"):
            # Never decode: every network read must pass the deadline check.
            _log.warning("robots.txt has a content encoding")
            raise _Unavailable
        body = bytearray()
        for chunk in response.iter_bytes():
            if deadline is not None and self._clock() > deadline:
                raise _Expired
            body.extend(chunk)
            if len(body) > MAX_ROBOTS_BYTES:
                _log.warning("robots.txt is over %d bytes", MAX_ROBOTS_BYTES)
                raise _Unavailable
        return _Rules(body.decode("utf-8-sig", errors="replace").splitlines())

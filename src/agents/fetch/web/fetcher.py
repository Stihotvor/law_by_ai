"""WebFetcher: one polite GET of a web page, returning a page or a skip result."""

import time
from collections.abc import Callable
from datetime import UTC, datetime

import httpx

from agents.fetch.errors import (
    DocumentNotFoundError,
    DocumentRejectedError,
    FetchTransportError,
    RedirectNotAllowedError,
    ResponseTooLargeError,
)
from agents.fetch.web.extractor import extract
from agents.fetch.web.models import SkipReason, WebPage, WebSkip
from agents.fetch.web.robots import (
    MAX_REDIRECTS,
    USER_AGENT,
    RobotsDecision,
    RobotsPolicy,
    public_only,
)
from agents.fetch.web.throttle import HostThrottles
from agents.fetch.web.transport import pinned_transport
from agents.fetch.web.urls import canonical_web_url
from config.settings import get_settings
from core.http_deadline import call_deadline

__all__ = ["WebFetcher", "build_web_fetcher"]

_REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
_HTML_TYPES = frozenset({"text/html", "application/xhtml+xml"})
_NOT_FOUND = 404
# A web page is parsed whole in memory and after the deadline, so its cap is far below
# FETCH_MAX_BYTES, which is sized for document files.
MAX_PAGE_BYTES = 5 * 1024 * 1024
_ERROR_FLOOR = 300
_ROBOTS_REASONS: dict[RobotsDecision, SkipReason] = {
    RobotsDecision.DISALLOW: "robots_disallowed",
    RobotsDecision.UNAVAILABLE: "robots_unavailable",
}


def _charset(response: httpx.Response) -> tuple[str, str | None]:
    """Return the media type and the charset of the ``Content-Type`` header."""
    media, _, params = response.headers.get("content-type", "").partition(";")
    charset: str | None = None
    for param in params.split(";"):
        name, _, text = param.partition("=")
        if name.strip().lower() == "charset":
            charset = text.strip().strip("\"'") or None
    return media.strip().lower(), charset


class WebFetcher:
    """Fetch one HTML page, honouring robots, spacing, redirects and a deadline.

    The fetcher owns ``client`` and closes it in ``close`` (or on leaving a
    ``with`` block). Pass the same client to the ``RobotsPolicy``, and build the
    policy with ``wait=throttles.wait`` of the very ``HostThrottles`` given here.
    """

    def __init__(
        self,
        robots: RobotsPolicy,
        throttles: HostThrottles,
        client: httpx.Client,
        *,
        check_host: Callable[[str], None] = public_only,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._robots = robots
        self._throttles = throttles
        self._client = client
        self._check_host = check_host
        self._clock = clock

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "WebFetcher":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def fetch(self, url: str) -> WebPage | WebSkip:
        settings = get_settings()
        deadline = self._clock() + settings.fetch_total_timeout
        try:
            first = httpx.URL(url)
        except httpx.InvalidURL:
            raise DocumentRejectedError("malformed URL") from None
        if first.scheme != "https":
            raise DocumentRejectedError("only https URLs are fetched")
        if canonical_web_url(url) is None:
            raise DocumentRejectedError("URL is not accepted")
        # The socket deadline of the transport runs on the real clock.
        token = call_deadline.set(time.monotonic() + settings.fetch_total_timeout)
        try:
            current = url
            limit = min(settings.fetch_max_bytes, MAX_PAGE_BYTES)
            for _ in range(MAX_REDIRECTS + 1):
                outcome = self._hop(
                    current, deadline, min(settings.fetch_max_bytes, MAX_PAGE_BYTES)
                )
                if isinstance(outcome, str):
                    current = outcome
                    continue
                return outcome
            raise RedirectNotAllowedError(f"more than {MAX_REDIRECTS} redirects")
        finally:
            call_deadline.reset(token)

    def _hop(self, url: str, deadline: float, limit: int) -> WebPage | WebSkip | str:
        """Fetch one hop; return a result, or the next URL for a redirect."""
        parsed = httpx.URL(url)  # already validated: first URL or a joined target
        if parsed.scheme != "https":
            raise RedirectNotAllowedError("redirect to a non-https URL")
        canonical = canonical_web_url(url)
        if canonical is None:
            raise RedirectNotAllowedError("redirect to a URL that is not accepted")
        url = canonical
        host = httpx.URL(url).host
        self._check_host(host)
        decision = self._robots.check(url, deadline)
        if decision is not RobotsDecision.ALLOW:
            return WebSkip(reason=_ROBOTS_REASONS[decision], url=url)
        self._throttles.wait(host, deadline)
        try:
            with self._client.stream(
                "GET",
                url,
                headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"},
                timeout=self._remaining(deadline),
            ) as response:
                return self._handle(response, url, deadline, limit)
        except httpx.RemoteProtocolError as exc:
            # httpx itself parses Location while building the redirect request.
            if "location header" in str(exc).lower():
                raise RedirectNotAllowedError("redirect with an invalid Location") from None
            raise FetchTransportError(f"GET {host}: {type(exc).__name__}") from exc
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise FetchTransportError(f"GET {host}: {type(exc).__name__}") from exc

    def _remaining(self, deadline: float) -> httpx.Timeout:
        left = deadline - self._clock()
        if left <= 0:
            raise FetchTransportError("total timeout")
        return httpx.Timeout(min(get_settings().fetch_http_timeout, left))

    def _handle(
        self, response: httpx.Response, url: str, deadline: float, limit: int
    ) -> WebPage | WebSkip | str:
        status = response.status_code
        if status in _REDIRECT_CODES:
            return self._redirect_target(response, url)
        if status == _NOT_FOUND:
            raise DocumentNotFoundError("page: not found")
        if status >= _ERROR_FLOOR:
            raise FetchTransportError(f"page: HTTP {status}", status_code=status)
        media, charset = _charset(response)
        if media not in _HTML_TYPES:
            return WebSkip(reason="unsupported_content_type", url=url)
        encoding = response.headers.get("content-encoding", "identity").strip().lower()
        if encoding not in ("", "identity"):
            # Never decode: one small chunk can unpack to far more than the size limit.
            return WebSkip(reason="unsupported_encoding", url=url)
        data = self._read(response, deadline, limit)
        title, text = extract(data, charset)
        return WebPage(title=title, text=text, url=url, fetched_at=datetime.now(UTC))

    @staticmethod
    def _redirect_target(response: httpx.Response, url: str) -> str:
        location = response.headers.get("location")
        if not location:
            raise FetchTransportError("redirect without Location", status_code=response.status_code)
        # httpx has already joined and validated this Location while building
        # its redirect request, so the join cannot fail here.
        return str(httpx.URL(url).join(location))

    def _read(self, response: httpx.Response, deadline: float, limit: int) -> bytes:
        declared = response.headers.get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > limit:
            raise ResponseTooLargeError(f"page: body larger than {limit} bytes")
        chunks: list[bytes] = []
        size = 0
        # As in RestApiStrategy._consume the deadline is checked between chunks.
        # A stalled read can overrun it by at most the per-request timeout, which
        # ``_remaining`` already caps at the time left when the hop started.
        for chunk in response.iter_bytes():
            if self._clock() > deadline:
                raise FetchTransportError("page: total timeout")
            size += len(chunk)
            if size > limit:
                raise ResponseTooLargeError(f"page: body larger than {limit} bytes")
            chunks.append(chunk)
        return b"".join(chunks)


def build_web_fetcher(transport: httpx.BaseTransport | None = None) -> WebFetcher:
    """Wire the real robots policy, throttles and HTTP client."""
    client = httpx.Client(
        follow_redirects=False,
        trust_env=False,
        timeout=httpx.Timeout(get_settings().fetch_http_timeout),
        transport=transport or pinned_transport(),
    )
    throttles = HostThrottles()
    return WebFetcher(RobotsPolicy(client, wait=throttles.wait), throttles, client)

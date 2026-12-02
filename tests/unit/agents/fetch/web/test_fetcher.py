"""WebFetcher: redirects, robots, throttle, errors, size cap and deadline."""

import logging
from collections.abc import Callable, Iterator

import httpx
import pytest

from agents.fetch.errors import (
    DocumentNotFoundError,
    FetchError,
    FetchTransportError,
    RedirectNotAllowedError,
    ResponseTooLargeError,
    SourceConfigError,
)
from agents.fetch.web import WebFetcher, WebPage, WebSkip, build_web_fetcher
from agents.fetch.web.robots import RobotsPolicy
from agents.fetch.web.throttle import HostThrottles

HTML = {"content-type": "text/html; charset=utf-8"}
PAGE = b"<html><head><title>Tytul</title></head><body><p>Tresc</p></body></html>"
Handler = Callable[[httpx.Request], httpx.Response]


class Fake:
    def __init__(self) -> None:
        self.now = 100.0
        self.waits: list[str] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class Site:
    """Routes robots.txt and page requests and records them."""

    def __init__(self, pages: Handler, robots: bytes | int = b"") -> None:
        self.pages = pages
        self.robots = robots
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/robots.txt":
            if isinstance(self.robots, int):
                return httpx.Response(self.robots)
            return httpx.Response(200, content=self.robots)
        return self.pages(request)

    def page_requests(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path != "/robots.txt"]


def _build(
    site: Site,
    fake: Fake | None = None,
    check_host: Callable[[str], None] | None = None,
) -> WebFetcher:
    fake = fake or Fake()
    client = httpx.Client(transport=httpx.MockTransport(site), follow_redirects=False)
    noop: Callable[[str], None] = lambda host: None  # noqa: E731
    check = check_host or noop
    throttles = HostThrottles(clock=fake.clock, sleep=fake.sleep)
    robots = RobotsPolicy(client, check_host=check, clock=fake.clock, wait=throttles.wait)
    return WebFetcher(robots, throttles, client, check_host=check, clock=fake.clock)


def _ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, headers=HTML, content=PAGE)


def _redirect(location: str, status: int = 301) -> httpx.Response:
    return httpx.Response(status, headers={"location": location})


def test_page_returned() -> None:
    result = _build(Site(_ok)).fetch("https://a.pl/x")
    assert isinstance(result, WebPage)
    assert (result.title, result.text, result.url) == ("Tytul", "Tytul\nTresc", "https://a.pl/x")
    assert result.fetched_at.tzinfo is not None


def test_relative_redirect_and_final_url() -> None:
    def pages(request: httpx.Request) -> httpx.Response:
        return _redirect("/b") if request.url.path == "/a" else _ok(request)

    site = Site(pages)
    result = _build(site).fetch("https://a.pl/a")
    assert [str(r.url) for r in site.page_requests()] == ["https://a.pl/a", "https://a.pl/b"]
    assert isinstance(result, WebPage)
    assert result.url == "https://a.pl/b"


def test_http_hop_refused() -> None:
    site = Site(lambda request: _redirect("http://a.pl/x"))
    with pytest.raises(RedirectNotAllowedError):
        _build(site).fetch("https://a.pl/a")
    assert all(r.url.scheme == "https" for r in site.requests)


def test_first_url_must_be_https() -> None:
    from agents.fetch.errors import DocumentRejectedError

    site = Site(_ok)
    with pytest.raises(DocumentRejectedError):
        _build(site).fetch("http://a.pl/x")
    assert site.requests == []


def test_fourth_redirect_refused() -> None:
    site = Site(lambda request: _redirect("/next"))
    with pytest.raises(RedirectNotAllowedError):
        _build(site).fetch("https://a.pl/a")
    assert len(site.page_requests()) == 4


def test_three_redirects_allowed() -> None:
    def pages(request: httpx.Request) -> httpx.Response:
        n = int(request.url.path[1:] or 0)
        return _redirect(f"/{n + 1}") if n < 3 else _ok(request)

    assert isinstance(_build(Site(pages)).fetch("https://a.pl/0"), WebPage)


def test_cross_host_redirect_uses_own_robots_and_throttle() -> None:
    def pages(request: httpx.Request) -> httpx.Response:
        if request.url.host == "a.pl":
            return _redirect("https://b.pl/x")
        return _ok(request)

    site = Site(pages)
    fake = Fake()
    waited: list[str] = []
    fetcher = _build(site, fake)
    real = fetcher._throttles.wait

    def spy(host: str, deadline: float | None = None) -> None:
        waited.append(host)
        real(host, deadline)

    fetcher._throttles.wait = spy  # type: ignore[method-assign]
    fetcher.fetch("https://a.pl/a")
    robots_hosts = [r.url.host for r in site.requests if r.url.path == "/robots.txt"]
    assert robots_hosts == ["a.pl", "b.pl"]
    assert waited == ["a.pl", "b.pl"]


def test_non_html_is_skipped() -> None:
    site = Site(lambda request: httpx.Response(200, headers={"content-type": "application/pdf"}))
    result = _build(site).fetch("https://a.pl/x")
    assert result == WebSkip(reason="unsupported_content_type", url="https://a.pl/x")


def test_robots_disallow() -> None:
    site = Site(_ok, robots=b"User-agent: *\nDisallow: /x\n")
    result = _build(site).fetch("https://a.pl/x")
    assert result == WebSkip(reason="robots_disallowed", url="https://a.pl/x")
    assert site.page_requests() == []


def test_robots_unavailable() -> None:
    site = Site(_ok, robots=500)
    result = _build(site).fetch("https://a.pl/x")
    assert isinstance(result, WebSkip)
    assert result.reason == "robots_unavailable"
    assert site.page_requests() == []


def test_oversize_streamed_body(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCH_MAX_BYTES", "100")
    site = Site(lambda request: httpx.Response(200, headers=HTML, content=b"a" * 500))
    with pytest.raises(ResponseTooLargeError):
        _build(site).fetch("https://a.pl/x")


def test_oversize_declared_body(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCH_MAX_BYTES", "100")
    headers = {**HTML, "content-length": "5000"}
    site = Site(lambda request: httpx.Response(200, headers=headers, content=b"a"))
    with pytest.raises(ResponseTooLargeError):
        _build(site).fetch("https://a.pl/x")


def test_not_found() -> None:
    site = Site(lambda request: httpx.Response(404))
    with pytest.raises(DocumentNotFoundError):
        _build(site).fetch("https://a.pl/x")


def test_server_error() -> None:
    site = Site(lambda request: httpx.Response(503))
    with pytest.raises(FetchTransportError) as info:
        _build(site).fetch("https://a.pl/x")
    assert info.value.status_code == 503


def test_network_error_is_transport_error() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    with pytest.raises(FetchTransportError):
        _build(Site(boom)).fetch("https://a.pl/x")


def test_internal_host_refused(set_dns: Callable[..., None]) -> None:
    set_dns("127.0.0.1")
    site = Site(_ok)
    client = httpx.Client(transport=httpx.MockTransport(site))
    throttles = HostThrottles()
    fetcher = WebFetcher(RobotsPolicy(client, wait=throttles.wait), throttles, client)
    with pytest.raises(SourceConfigError):
        fetcher.fetch("https://internal.example/x")
    assert site.requests == []


class _SlowBody(httpx.SyncByteStream):
    def __init__(self, fake: Fake) -> None:
        self._fake = fake

    def __iter__(self) -> Iterator[bytes]:
        for _ in range(3):
            self._fake.now += 5
            yield b"<p>x</p>"


def test_total_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCH_TOTAL_TIMEOUT", "5")
    fake = Fake()
    site = Site(lambda request: httpx.Response(200, headers=HTML, stream=_SlowBody(fake)))
    with pytest.raises(FetchTransportError, match="total timeout"):
        _build(site, fake).fetch("https://a.pl/x")


def test_throttle_wait_past_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCH_TOTAL_TIMEOUT", "10")
    monkeypatch.setenv("WEB_MIN_INTERVAL", "2.0")
    fake = Fake()
    fetcher = _build(Site(_ok), fake)
    fetcher.fetch("https://a.pl/x")
    monkeypatch.setenv("FETCH_TOTAL_TIMEOUT", "0.5")
    with pytest.raises(FetchTransportError, match="total timeout"):
        fetcher.fetch("https://a.pl/y")


def test_no_body_in_errors(caplog: pytest.LogCaptureFixture) -> None:
    secret = b"SECRET-BODY"
    for status in (404, 500, 301):
        site = Site(lambda request, s=status: httpx.Response(s, content=secret))
        with caplog.at_level(logging.DEBUG), pytest.raises(FetchError) as info:
            _build(site).fetch("https://a.pl/x")
        assert "SECRET-BODY" not in str(info.value)
    assert "SECRET-BODY" not in caplog.text


def test_malformed_first_url_rejected() -> None:
    from agents.fetch.errors import DocumentRejectedError

    with pytest.raises(DocumentRejectedError):
        _build(Site(_ok)).fetch("https://a.pl:bad/x")


def test_malformed_redirect_target_refused() -> None:
    site = Site(lambda request: _redirect("https://a.pl:bad/x"))
    with pytest.raises(RedirectNotAllowedError):
        _build(site).fetch("https://a.pl/a")


def test_context_manager_closes_client() -> None:
    fetcher = _build(Site(_ok))
    with fetcher as inner:
        assert inner is fetcher
    assert fetcher._client.is_closed


class _Chunks(httpx.SyncByteStream):
    def __iter__(self) -> Iterator[bytes]:
        yield b"a" * 60
        yield b"a" * 60


def test_oversize_chunked_body_without_length(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCH_MAX_BYTES", "100")
    site = Site(lambda request: httpx.Response(200, headers=HTML, stream=_Chunks()))
    with pytest.raises(ResponseTooLargeError):
        _build(site).fetch("https://a.pl/x")


def test_unparsable_location_refused() -> None:
    site = Site(lambda request: _redirect("//[::1"))
    with pytest.raises(RedirectNotAllowedError):
        _build(site).fetch("https://a.pl/x")


def test_protocol_error_is_transport_error() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.RemoteProtocolError("peer closed connection")

    with pytest.raises(FetchTransportError, match="RemoteProtocolError"):
        _build(Site(boom)).fetch("https://a.pl/x")


class _SlowThrottles(HostThrottles):
    def __init__(self, fake: Fake) -> None:
        super().__init__(clock=fake.clock, sleep=fake.sleep)
        self._fake = fake

    def wait(self, host: str, deadline: float | None = None) -> None:
        self._fake.now += 10


def test_deadline_spent_before_page_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCH_TOTAL_TIMEOUT", "5")
    fake = Fake()
    site = Site(_ok)
    client = httpx.Client(transport=httpx.MockTransport(site), follow_redirects=False)
    throttles = _SlowThrottles(fake)
    robots = RobotsPolicy(
        client, check_host=lambda host: None, clock=fake.clock, wait=throttles.wait
    )
    fetcher = WebFetcher(robots, throttles, client, check_host=lambda host: None, clock=fake.clock)
    with pytest.raises(FetchTransportError, match="total timeout"):
        fetcher.fetch("https://a.pl/x")
    assert all(r.url.path == "/robots.txt" for r in site.requests)


def test_built_fetcher_spaces_robots_requests_by_the_host_interval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waits: list[tuple[str, float | None]] = []
    monkeypatch.setattr(
        HostThrottles, "wait", lambda self, host, deadline=None: waits.append((host, deadline))
    )
    site = Site(_ok)
    build_web_fetcher(httpx.MockTransport(site))._robots.check("https://a.pl/x", None)
    assert waits == [("a.pl", None)]


def test_robots_and_page_requests_respect_the_host_gap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WEB_MIN_INTERVAL", "2")
    fake = Fake()
    times: list[tuple[str, float]] = []

    def pages(request: httpx.Request) -> httpx.Response:
        times.append((request.url.path, fake.now))
        return _ok(request)

    class Timed(Site):
        def __call__(self, request: httpx.Request) -> httpx.Response:
            if request.url.path == "/robots.txt":
                times.append((request.url.path, fake.now))
            return super().__call__(request)

    _build(Timed(pages), fake).fetch("https://a.pl/x")
    assert times == [("/robots.txt", 100.0), ("/x", 102.0)]


def test_repeated_uncached_robots_requests_are_spaced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WEB_MIN_INTERVAL", "2")
    fake = Fake()
    stamps: list[float] = []

    class Down(Site):
        def __call__(self, request: httpx.Request) -> httpx.Response:
            stamps.append(fake.now)
            return httpx.Response(500)

    fetcher = _build(Down(_ok), fake)
    fetcher.fetch("https://a.pl/x")
    fetcher.fetch("https://a.pl/x")
    assert stamps == [100.0, 102.0]

"""Exact messages, headers, timeouts and boundaries of the web fetcher and robots policy."""

import logging
from collections.abc import Callable, Iterator
from urllib.parse import urlsplit

import httpx
import pytest

from agents.fetch.errors import (
    DocumentNotFoundError,
    DocumentRejectedError,
    FetchTransportError,
    RedirectNotAllowedError,
    ResponseTooLargeError,
)
from agents.fetch.web import WebFetcher, WebPage, WebSkip
from agents.fetch.web import fetcher as fetcher_module
from agents.fetch.web import robots as robots_module
from agents.fetch.web.robots import RobotsDecision, RobotsPolicy
from agents.fetch.web.throttle import HostThrottles

from .test_fetcher import HTML, PAGE, Fake, Site, _build, _ok, _redirect

Handler = Callable[[httpx.Request], httpx.Response]


# --- _charset -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, ("", None)),
        ("text/html", ("text/html", None)),
        ("text/html; charset=utf-8", ("text/html", "utf-8")),
        ('Text/HTML; Charset="ISO-8859-2"', ("text/html", "ISO-8859-2")),
        ("text/html; charset='utf-8X'", ("text/html", "utf-8X")),
        ("text/html; charset=", ("text/html", None)),
        ("text/html; charset=utf-8; x=y", ("text/html", "utf-8")),
        ("text/html; x=y; charset=latin-2", ("text/html", "latin-2")),
        ("text/html; charset=a=b", ("text/html", "a=b")),
        ("text/html; other=charset", ("text/html", None)),
    ],
)
def test_charset_parsing(header: str | None, expected: tuple[str, str | None]) -> None:
    headers = {} if header is None else {"content-type": header}
    assert fetcher_module._charset(httpx.Response(200, headers=headers)) == expected


def test_declared_charset_reaches_the_decoder() -> None:
    headers = {"content-type": "text/html; charset=iso-8859-2"}
    site = Site(lambda r: httpx.Response(200, headers=headers, content=b"<p>\xb1</p>"))
    result = _build(site).fetch("https://a.pl/x")
    assert isinstance(result, WebPage)
    assert result.text == "ą"


# --- exact error messages -----------------------------------------------------


def test_malformed_url_message() -> None:
    with pytest.raises(DocumentRejectedError) as info:
        _build(Site(_ok)).fetch("https://a.pl:bad/x")
    assert str(info.value) == "malformed URL"


def test_non_https_first_url_message() -> None:
    with pytest.raises(DocumentRejectedError) as info:
        _build(Site(_ok)).fetch("http://a.pl/x")
    assert str(info.value) == "only https URLs are fetched"


def test_redirect_limit_message() -> None:
    site = Site(lambda request: _redirect("/next"))
    with pytest.raises(RedirectNotAllowedError) as info:
        _build(site).fetch("https://a.pl/a")
    assert str(info.value) == "more than 3 redirects"


def test_downgrade_message() -> None:
    site = Site(lambda request: _redirect("http://a.pl/x"))
    with pytest.raises(RedirectNotAllowedError) as info:
        _build(site).fetch("https://a.pl/a")
    assert str(info.value) == "redirect to a non-https URL"


def test_invalid_location_message() -> None:
    site = Site(lambda request: _redirect("//[::1"))
    with pytest.raises(RedirectNotAllowedError) as info:
        _build(site).fetch("https://a.pl/x")
    assert str(info.value) == "redirect with an invalid Location"


def test_transport_error_messages() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    def closed(request: httpx.Request) -> httpx.Response:
        raise httpx.RemoteProtocolError("peer closed connection")

    with pytest.raises(FetchTransportError) as info:
        _build(Site(down)).fetch("https://a.pl/x")
    assert str(info.value) == "GET a.pl: ConnectError"
    with pytest.raises(FetchTransportError) as info:
        _build(Site(closed)).fetch("https://a.pl/x")
    assert str(info.value) == "GET a.pl: RemoteProtocolError"


def test_not_found_message() -> None:
    site = Site(lambda request: httpx.Response(404))
    with pytest.raises(DocumentNotFoundError) as info:
        _build(site).fetch("https://a.pl/x")
    assert str(info.value) == "page: not found"


@pytest.mark.parametrize("status", [300, 400, 503])
def test_error_status_message(status: int) -> None:
    site = Site(lambda request: httpx.Response(status))
    with pytest.raises(FetchTransportError) as info:
        _build(site).fetch("https://a.pl/x")
    assert str(info.value) == f"page: HTTP {status}"
    assert info.value.status_code == status


def test_299_is_not_an_error() -> None:
    site = Site(lambda request: httpx.Response(299, headers=HTML, content=PAGE))
    assert isinstance(_build(site).fetch("https://a.pl/x"), WebPage)


def test_redirect_without_location() -> None:
    site = Site(lambda request: httpx.Response(307))
    with pytest.raises(FetchTransportError) as info:
        _build(site).fetch("https://a.pl/x")
    assert str(info.value) == "redirect without Location"
    assert info.value.status_code == 307


def test_declared_oversize_message(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCH_MAX_BYTES", "100")
    headers = {**HTML, "content-length": "101"}
    site = Site(lambda request: httpx.Response(200, headers=headers, content=b"a"))
    with pytest.raises(ResponseTooLargeError) as info:
        _build(site).fetch("https://a.pl/x")
    assert str(info.value) == "page: body larger than 100 bytes"


class _Parts(httpx.SyncByteStream):
    def __init__(self, *parts: bytes, on_chunk: Callable[[], None] = lambda: None) -> None:
        self._parts = parts
        self._on_chunk = on_chunk

    def __iter__(self) -> Iterator[bytes]:
        for part in self._parts:
            self._on_chunk()
            yield part


def test_streamed_oversize_message(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCH_MAX_BYTES", "100")
    stream = _Parts(b"a" * 60, b"a" * 60)
    site = Site(lambda request: httpx.Response(200, headers=HTML, stream=stream))
    with pytest.raises(ResponseTooLargeError) as info:
        _build(site).fetch("https://a.pl/x")
    assert str(info.value) == "page: body larger than 100 bytes"


def test_chunks_are_joined_without_separator() -> None:
    stream = _Parts(b"<p>ab", b"cd</p>")
    site = Site(lambda request: httpx.Response(200, headers=HTML, stream=stream))
    result = _build(site).fetch("https://a.pl/x")
    assert isinstance(result, WebPage)
    assert result.text == "abcd"


def test_body_deadline_message_and_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCH_TOTAL_TIMEOUT", "5.5")
    monkeypatch.setenv("WEB_MIN_INTERVAL", "0.5")
    fake = Fake()

    def tick() -> None:
        fake.now += 5

    # One chunk that ends exactly at the deadline is still accepted.
    one = _Parts(b"<p>x</p>", on_chunk=tick)
    site = Site(lambda request: httpx.Response(200, headers=HTML, stream=one))
    assert isinstance(_build(site, fake).fetch("https://a.pl/x"), WebPage)

    fake.now = 100.0
    two = _Parts(b"<p>x</p>", b"<p>y</p>", on_chunk=tick)
    site = Site(lambda request: httpx.Response(200, headers=HTML, stream=two))
    with pytest.raises(FetchTransportError) as info:
        _build(site, fake).fetch("https://a.pl/x")
    assert str(info.value) == "page: total timeout"


# --- robots call, request headers and timeouts ---------------------------------


def test_robots_gets_the_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCH_TOTAL_TIMEOUT", "30")
    fetcher = _build(Site(_ok))
    seen: list[float | None] = []
    real = fetcher._robots.check

    def spy(url: str, deadline: float | None = None) -> RobotsDecision:
        seen.append(deadline)
        return real(url, deadline)

    fetcher._robots.check = spy  # type: ignore[method-assign]
    fetcher.fetch("https://a.pl/x")
    assert seen == [130.0]


def test_page_request_method_and_user_agent() -> None:
    site = Site(_ok)
    _build(site).fetch("https://a.pl/x")
    (request,) = site.page_requests()
    assert request.method == "GET"
    assert request.headers["User-Agent"] == "LawByAIBot/1.0"


def test_page_request_timeout_is_the_http_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCH_HTTP_TIMEOUT", "7")
    monkeypatch.setenv("FETCH_TOTAL_TIMEOUT", "30")
    site = Site(_ok)
    _build(site).fetch("https://a.pl/x")
    (request,) = site.page_requests()
    assert request.extensions["timeout"] == dict.fromkeys(("connect", "read", "write", "pool"), 7.0)


def test_page_request_timeout_is_capped_by_the_time_left(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCH_HTTP_TIMEOUT", "7")
    monkeypatch.setenv("FETCH_TOTAL_TIMEOUT", "3.5")
    monkeypatch.setenv("WEB_MIN_INTERVAL", "0.5")
    site = Site(_ok)
    _build(site).fetch("https://a.pl/x")
    (request,) = site.page_requests()
    assert request.extensions["timeout"] == dict.fromkeys(("connect", "read", "write", "pool"), 3.0)


class _SpendAll(HostThrottles):
    def __init__(self, fake: Fake) -> None:
        super().__init__(clock=fake.clock, sleep=fake.sleep)
        self._fake = fake

    def wait(self, host: str, deadline: float | None = None) -> None:
        self._fake.now += 10


def test_no_time_left_exactly_is_a_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCH_TOTAL_TIMEOUT", "10")
    fake = Fake()
    site = Site(_ok)
    client = httpx.Client(transport=httpx.MockTransport(site), follow_redirects=False)
    robots = RobotsPolicy(
        client, check_host=lambda host: None, clock=fake.clock, wait=lambda host, deadline: None
    )
    fetcher = WebFetcher(
        robots, _SpendAll(fake), client, check_host=lambda host: None, clock=fake.clock
    )
    with pytest.raises(FetchTransportError) as info:
        fetcher.fetch("https://a.pl/x")
    assert str(info.value) == "total timeout"
    assert site.page_requests() == []


# --- build_web_fetcher ---------------------------------------------------------


def test_build_web_fetcher_client_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCH_HTTP_TIMEOUT", "7")
    fetcher = fetcher_module.build_web_fetcher(httpx.MockTransport(Site(_ok)))
    client = fetcher._client
    assert client.follow_redirects is False
    assert client.trust_env is False
    assert client.timeout == httpx.Timeout(7.0)
    assert fetcher._robots._client is client


# --- robots policy -------------------------------------------------------------


def _policy(
    handler: Handler,
    check_host: Callable[[str], None] | None = None,
    *,
    follow_redirects: bool = False,
    clock: Callable[[], float] = lambda: 100.0,
) -> RobotsPolicy:
    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=follow_redirects)
    return RobotsPolicy(
        client,
        check_host=check_host or (lambda host: None),
        clock=clock,
        wait=lambda host, deadline: None,
    )


def _messages(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == robots_module.__name__]


def test_expired_deadline_message_and_boundary() -> None:
    for deadline in (100.0, 99.0):
        with pytest.raises(FetchTransportError) as info:
            _policy(lambda request: httpx.Response(404)).check("https://a.pl/x", deadline)
        assert str(info.value) == "total timeout"


def test_deadline_one_second_ahead_is_enough() -> None:
    policy = _policy(lambda request: httpx.Response(404))
    assert policy.check("https://a.pl/x", 101.0) is RobotsDecision.ALLOW


def test_cache_key_includes_the_port() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(404)

    policy = _policy(handler)
    policy.check("https://a.pl/x")
    policy.check("https://a.pl:8443/x")
    policy.check("https://a.pl:443/y")
    assert [str(r.url) for r in requests] == [
        "https://a.pl/robots.txt",
        "https://a.pl:8443/robots.txt",
    ]


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://A.PL/x", "https://a.pl/robots.txt"),
        ("https:///x", "https:///robots.txt"),
        ("https://a.pl:443/x", "https://a.pl/robots.txt"),
        ("http://a.pl:80/x", "http://a.pl/robots.txt"),
        ("https://a.pl:8443/x", "https://a.pl:8443/robots.txt"),
        ("https://[::1]:8443/x", "https://[::1]:8443/robots.txt"),
    ],
)
def test_robots_url(url: str, expected: str) -> None:
    assert robots_module._robots_url(urlsplit(url)) == expected


def test_robots_requests_use_get_user_agent_and_own_redirects() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.host == "a.pl":
            return httpx.Response(301, headers={"location": "https://b.pl/robots.txt"})
        return httpx.Response(404)

    hosts: list[str] = []
    policy = _policy(handler, hosts.append, follow_redirects=True)
    assert policy.check("https://a.pl/x") is RobotsDecision.ALLOW
    assert hosts == ["a.pl", "b.pl"]
    assert [r.method for r in requests] == ["GET", "GET"]
    assert [r.headers["User-Agent"] for r in requests] == ["LawByAIBot/1.0"] * 2


def test_robots_request_timeout_uses_the_time_left(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCH_HTTP_TIMEOUT", "7")
    seen: list[object] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.extensions["timeout"])
        return httpx.Response(404)

    policy = _policy(handler)
    policy.check("https://a.pl/x", 102.0)
    assert seen == [dict.fromkeys(("connect", "read", "write", "pool"), 2.0)]


def test_request_failure_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    with caplog.at_level(logging.WARNING):
        assert _policy(down).check("https://a.pl/x") is RobotsDecision.UNAVAILABLE
    assert _messages(caplog) == ["robots.txt request failed: ConnectError"]


def test_address_failure_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    from agents.fetch.errors import SourceConfigError

    def refuse(host: str) -> None:
        raise SourceConfigError("private")

    policy = _policy(lambda request: httpx.Response(404), refuse)
    with caplog.at_level(logging.WARNING):
        assert policy.check("https://a.pl/x") is RobotsDecision.UNAVAILABLE
    assert _messages(caplog) == ["robots.txt address check failed: SourceConfigError"]


def test_too_many_redirects_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    requests: list[httpx.Request] = []

    def loop(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(302, headers={"location": "/robots.txt"})

    with caplog.at_level(logging.WARNING):
        assert _policy(loop).check("https://a.pl/x") is RobotsDecision.UNAVAILABLE
    assert len(requests) == 4
    assert _messages(caplog) == ["robots.txt redirected more than 3 times"]


@pytest.mark.parametrize("headers", [{}, {"location": ""}, {"location": "http://a.pl/robots.txt"}])
def test_bad_redirect_is_refused_and_logged(
    headers: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(301, headers=headers)

    with caplog.at_level(logging.WARNING):
        assert _policy(handler).check("https://a.pl/x") is RobotsDecision.UNAVAILABLE
    assert len(requests) == 1
    assert _messages(caplog) == ["robots.txt redirect refused"]


def test_unexpected_status_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        policy = _policy(lambda request: httpx.Response(503))
        assert policy.check("https://a.pl/x") is RobotsDecision.UNAVAILABLE
    assert _messages(caplog) == ["robots.txt answered HTTP 503"]


def test_oversize_body_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    body = b"#" * (robots_module.MAX_ROBOTS_BYTES + 1)
    with caplog.at_level(logging.WARNING):
        policy = _policy(lambda request: httpx.Response(200, content=body))
        assert policy.check("https://a.pl/x") is RobotsDecision.UNAVAILABLE
    assert _messages(caplog) == ["robots.txt is over 524288 bytes"]


def test_body_of_exactly_the_cap_is_read() -> None:
    rules = b"User-agent: *\nDisallow: /p\n"
    body = rules + b"#" * (robots_module.MAX_ROBOTS_BYTES - len(rules))
    policy = _policy(lambda request: httpx.Response(200, content=body))
    assert policy.check("https://a.pl/p") is RobotsDecision.DISALLOW


def test_invalid_utf8_is_replaced_not_fatal() -> None:
    body = b"User-agent: *\nDisallow: /p\n# \xff\xfe\n"
    policy = _policy(lambda request: httpx.Response(200, content=body))
    assert policy.check("https://a.pl/p") is RobotsDecision.DISALLOW
    assert policy.check("https://a.pl/q") is RobotsDecision.ALLOW


def test_skip_result_type_is_exported() -> None:
    assert WebSkip(reason="robots_disallowed", url="u").reason == "robots_disallowed"


def test_exactly_one_second_left_is_enough(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCH_HTTP_TIMEOUT", "7")
    monkeypatch.setenv("FETCH_TOTAL_TIMEOUT", "1")
    fake = Fake()
    site = Site(_ok)
    client = httpx.Client(transport=httpx.MockTransport(site), follow_redirects=False)
    throttles = HostThrottles(clock=fake.clock, sleep=lambda seconds: None)
    robots = RobotsPolicy(
        client, check_host=lambda host: None, clock=fake.clock, wait=throttles.wait
    )
    fetcher = WebFetcher(robots, throttles, client, check_host=lambda host: None, clock=fake.clock)
    fetcher.fetch("https://a.pl/x")
    (request,) = site.page_requests()
    assert request.extensions["timeout"] == dict.fromkeys(("connect", "read", "write", "pool"), 1.0)

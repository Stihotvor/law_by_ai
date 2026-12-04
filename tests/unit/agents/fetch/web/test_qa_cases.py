"""QA cases without full coverage elsewhere (docs/design/web-source-fetcher/qa/cases.md)."""

import logging
from collections.abc import Callable
from datetime import timedelta

import httpx
import pytest

from agents.fetch.errors import (
    DocumentRejectedError,
    FetchError,
    FetchTransportError,
    RedirectNotAllowedError,
    ResponseTooLargeError,
)
from agents.fetch.web import WebFetcher, WebPage, WebSkip
from agents.fetch.web.robots import RobotsPolicy, public_only
from agents.fetch.web.throttle import HostThrottles

HTML = {"content-type": "text/html; charset=utf-8"}
PAGE = b"<html><head><title>Tytul</title></head><body><p>Tresc</p></body></html>"
ALLOW = b"User-agent: *\nAllow: /\n"
Handler = Callable[[httpx.Request], httpx.Response]


class Fake:
    def __init__(self) -> None:
        self.now = 100.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class Site:
    def __init__(
        self, pages: Handler, robots: bytes | int = ALLOW, fake: Fake | None = None
    ) -> None:
        self.pages = pages
        self.robots = robots
        self.fake = fake
        self.requests: list[httpx.Request] = []
        self.times: list[tuple[str, str, float]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        now = self.fake.now if self.fake else 0.0
        self.times.append((request.url.host, request.url.path, now))
        if request.url.path == "/robots.txt":
            if isinstance(self.robots, int):
                return httpx.Response(self.robots)
            return httpx.Response(200, content=self.robots)
        return self.pages(request)

    def page_requests(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path != "/robots.txt"]

    def robots_hosts(self) -> list[str]:
        return [r.url.host for r in self.requests if r.url.path == "/robots.txt"]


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


@pytest.fixture(autouse=True)
def _internal_names(monkeypatch: pytest.MonkeyPatch) -> None:
    """Resolve loopback names to 127.0.0.1 and everything else to a public address."""

    def resolve(
        host: str, *args: object, **kwargs: object
    ) -> list[tuple[int, int, int, str, tuple[str, int]]]:
        addr = "127.0.0.1" if host in {"127.0.0.1", "localhost"} else "93.184.216.34"
        return [(2, 1, 6, "", (addr, 0))]

    monkeypatch.setattr("agents.fetch.strategies._hosts._getaddrinfo", resolve)


def _redirect(location: str) -> httpx.Response:
    return httpx.Response(301, headers={"location": location})


def test_qa_014_robots_at_cap_allows() -> None:
    filler = b"# " + b"x" * 100 + b"\n"
    body = ALLOW + filler * ((512 * 1024 - len(ALLOW)) // len(filler))
    body += b"#" * (512 * 1024 - len(body))
    assert len(body) == 512 * 1024
    assert isinstance(_build(Site(_ok, robots=body)).fetch("https://example.pl/a"), WebPage)


def test_qa_019_cross_host_redirect_waits_for_b_interval(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WEB_MIN_INTERVAL", "2.0")
    fake = Fake()

    def pages(request: httpx.Request) -> httpx.Response:
        return _redirect("https://b.pl/y") if request.url.host == "a.pl" else _ok(request)

    site = Site(pages, fake=fake)
    fetcher = _build(site, fake)
    fetcher.fetch("https://b.pl/first")
    t_first = next(t for h, p, t in site.times if h == "b.pl" and p == "/first")
    fake.now += 0.5
    fetcher.fetch("https://a.pl/x")
    t_y = next(t for h, p, t in site.times if h == "b.pl" and p == "/y")
    assert t_y - t_first >= 2.0


def test_qa_023_redirect_loop_refused() -> None:
    def pages(request: httpx.Request) -> httpx.Response:
        return _redirect("/b" if request.url.path == "/a" else "/a")

    site = Site(pages)
    with pytest.raises(RedirectNotAllowedError):
        _build(site).fetch("https://example.pl/a")
    assert len(site.page_requests()) <= 4


def test_qa_024_redirect_to_internal_ip_refused() -> None:
    site = Site(lambda request: _redirect("https://127.0.0.1/admin"))
    with pytest.raises(FetchError):
        _build(site, check_host=public_only).fetch("https://example.pl/a")
    assert all(r.url.host != "127.0.0.1" for r in site.requests)


def test_qa_028_body_at_size_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCH_MAX_BYTES", "1048576")
    head = b"<html><head><title>T</title></head><body><p>"
    tail = b"</p></body></html>"
    body = head + b"a" * (1048576 - len(head) - len(tail)) + tail
    assert len(body) == 1048576
    site = Site(lambda request: httpx.Response(200, headers=HTML, content=body))
    assert isinstance(_build(site).fetch("https://example.pl/a"), WebPage)


def test_qa_034_no_body_in_500_error_and_logs(caplog: pytest.LogCaptureFixture) -> None:
    site = Site(lambda request: httpx.Response(500, content=b"SECRET-BODY-123"))
    with caplog.at_level(logging.DEBUG), pytest.raises(FetchError) as info:
        _build(site).fetch("https://example.pl/a")
    assert "SECRET-BODY-123" not in str(info.value)
    assert "SECRET-BODY-123" not in caplog.text


def test_qa_035_no_body_in_logs_on_success(caplog: pytest.LogCaptureFixture) -> None:
    html = b"<html><head><title>T</title></head><body><p>SECRET-BODY-456</p></body></html>"
    site = Site(lambda request: httpx.Response(200, headers=HTML, content=html))
    with caplog.at_level(logging.DEBUG):
        result = _build(site).fetch("https://example.pl/a")
    assert isinstance(result, WebPage)
    assert "SECRET-BODY-456" not in caplog.text


def test_qa_037_localhost_refused() -> None:
    site = Site(_ok)
    with pytest.raises(FetchError):
        _build(site, check_host=public_only).fetch("https://localhost/a")
    assert site.requests == []


def test_qa_038_empty_url_refused() -> None:
    site = Site(_ok)
    with pytest.raises(DocumentRejectedError):
        _build(site).fetch("")
    assert site.requests == []


def test_qa_039_repeated_fetch_one_robots_request() -> None:
    site = Site(_ok)
    fetcher = _build(site)
    assert isinstance(fetcher.fetch("https://example.pl/a"), WebPage)
    assert isinstance(fetcher.fetch("https://example.pl/a"), WebPage)
    assert site.robots_hosts() == ["example.pl"]


def test_qa_015_robots_once_per_host() -> None:
    site = Site(_ok)
    fetcher = _build(site)
    for url in ("https://example.pl/a", "https://example.pl/b", "https://other.pl/a"):
        assert not isinstance(fetcher.fetch(url), WebSkip)
    assert sorted(site.robots_hosts()) == ["example.pl", "other.pl"]


def test_qa_001_fixture_page_title_text_url_fetched_at() -> None:
    nav = '<nav><a href="/">Menu</a></nav>'
    para = "<p>Tekst ustawy</p>"
    pad = "<!--" + "x" * (2048 - 200 + 75) + "-->"
    html = f"<html><head><title>Ustawa o PESEL</title></head><body>{nav}{para}{pad}</body></html>"
    body = html.encode()
    assert len(body) == 2048
    site = Site(lambda request: httpx.Response(200, headers=HTML, content=body), robots=404)
    page = _build(site).fetch("https://example.pl/a")
    assert isinstance(page, WebPage)
    assert page.title == "Ustawa o PESEL"
    assert "Tekst ustawy" in page.text
    assert "Menu" not in page.text
    assert page.url == "https://example.pl/a"
    assert page.fetched_at.tzinfo is not None
    assert page.fetched_at.utcoffset() == timedelta(0)


def test_qa_003_two_second_gap_same_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WEB_MIN_INTERVAL", "2.0")
    fake = Fake()
    site = Site(_ok, fake=fake)
    fetcher = _build(site, fake)
    fetcher.fetch("https://example.pl/a")
    fetcher.fetch("https://example.pl/b")
    times = {p: t for _, p, t in site.times}
    assert times["/b"] - times["/a"] >= 2.0


def test_qa_006_cp1250_title_and_text() -> None:
    html = "<html><head><title>Żółć</title></head><body><p>ąęłńóśźż</p></body></html>"
    headers = {"content-type": "text/html; charset=windows-1250"}
    body = html.encode("cp1250")
    site = Site(lambda request: httpx.Response(200, headers=headers, content=body))
    page = _build(site).fetch("https://example.pl/a")
    assert isinstance(page, WebPage)
    assert page.title == "Żółć"
    assert "ąęłńóśźż" in page.text


def test_qa_011_robots_503_unavailable() -> None:
    site = Site(_ok, robots=503)
    result = _build(site).fetch("https://example.pl/a")
    assert isinstance(result, WebSkip)
    assert result.reason == "robots_unavailable"
    assert site.page_requests() == []


def test_qa_022_fourth_redirect_never_requests_final() -> None:
    chain = {"/r1": "/r2", "/r2": "/r3", "/r3": "/r4", "/r4": "/final"}

    def pages(request: httpx.Request) -> httpx.Response:
        if request.url.path in chain:
            return _redirect(chain[request.url.path])
        return _ok(request)

    site = Site(pages)
    with pytest.raises(RedirectNotAllowedError):
        _build(site).fetch("https://example.pl/r1")
    assert "/final" not in [r.url.path for r in site.requests]


def test_qa_026_image_content_type_skipped() -> None:
    headers = {"content-type": "image/png"}
    site = Site(lambda request: httpx.Response(200, headers=headers, content=b"\x89PNG"))
    result = _build(site).fetch("https://example.pl/i.png")
    assert isinstance(result, WebSkip)
    assert result.reason == "unsupported_content_type"


def test_qa_027_body_over_size_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCH_MAX_BYTES", "1048576")
    body = b"<html><body><p>" + b"a" * (1048577 - 15) + b"</p></body></html>"
    body = body[:1048577]
    assert len(body) == 1048577
    site = Site(lambda request: httpx.Response(200, headers=HTML, content=body))
    with pytest.raises(ResponseTooLargeError):
        _build(site).fetch("https://example.pl/a")


def test_qa_033_deadline_caps_throttle_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCH_TOTAL_TIMEOUT", "100")
    monkeypatch.setenv("WEB_MIN_INTERVAL", "30")
    fake = Fake()
    fetcher = _build(Site(_ok, fake=fake), fake)
    fetcher.fetch("https://example.pl/a")
    monkeypatch.setenv("FETCH_TOTAL_TIMEOUT", "1")
    start = fake.now
    slept = list(fake.sleeps)
    with pytest.raises(FetchTransportError, match="total timeout"):
        fetcher.fetch("https://example.pl/b")
    assert fake.now - start <= 1.0
    assert fake.sleeps == slept


def test_ipv6_literal_host_robots_url_is_bracketed() -> None:
    site = Site(_ok)
    assert isinstance(_build(site).fetch("https://[2606:4700::1]/a"), WebPage)
    robots = [r for r in site.requests if r.url.path == "/robots.txt"]
    assert [r.url.host for r in robots] == ["2606:4700::1"]

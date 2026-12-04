"""Acceptance criteria of the web source fetcher, end to end on a mock transport."""

from pathlib import Path

import httpx
import pytest

from agents.fetch.web import WebFetcher, WebPage, WebSkip, build_web_fetcher
from agents.fetch.web.robots import RobotsPolicy
from agents.fetch.web.throttle import HostThrottles

FIXTURES = Path(__file__).resolve().parents[4] / "fixtures" / "web"
ALLOW = b"User-agent: *\nAllow: /\n"
DENY = b"User-agent: *\nDisallow: /\n"


class Site:
    """Serves robots.txt and one page body; records every request."""

    def __init__(self, body: bytes, content_type: str, robots: bytes = ALLOW) -> None:
        self.body = body
        self.content_type = content_type
        self.robots = robots
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, content=self.robots)
        return httpx.Response(200, headers={"content-type": self.content_type}, content=self.body)

    def paths(self) -> list[str]:
        return [r.url.path for r in self.requests]


def _page(fetcher: WebFetcher, url: str) -> WebPage:
    result = fetcher.fetch(url)
    assert isinstance(result, WebPage)
    return result


def test_fixture_parse_drops_nav_and_script() -> None:
    body = (
        b"<html><head><title>Ustawa</title><script>var tajne = 1;</script></head>"
        b"<body><nav>Menu glowne</nav><p>Tresc ustawy</p>"
        b"<script>alert('x')</script></body></html>"
    )
    site = Site(body, "text/html; charset=utf-8")
    page = _page(build_web_fetcher(httpx.MockTransport(site)), "https://a.pl/x")
    assert page.title == "Ustawa"
    assert "Tresc ustawy" in page.text
    assert "Menu glowne" not in page.text
    assert "tajne" not in page.text
    assert "alert" not in page.text


def test_utf8_fixture_title_and_text() -> None:
    site = Site((FIXTURES / "utf8.html").read_bytes(), "text/html; charset=utf-8")
    page = _page(build_web_fetcher(httpx.MockTransport(site)), "https://a.pl/x")
    assert page.title == "Ustawa"
    assert "ą ę ł ń ó ś ź ż" in page.text


def test_robots_disallow_skips_without_page_request() -> None:
    site = Site(b"<p>x</p>", "text/html", robots=DENY)
    result = build_web_fetcher(httpx.MockTransport(site)).fetch("https://a.pl/secret")
    assert isinstance(result, WebSkip)
    assert result.reason == "robots_disallowed"
    assert site.paths() == ["/robots.txt"]


def test_rate_gap_per_host(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WEB_MIN_INTERVAL", "1.0")
    now = [1000.0]
    seen: list[tuple[str, float]] = []

    def clock() -> float:
        return now[0]

    def sleep(seconds: float) -> None:
        now[0] += seconds

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, content=ALLOW)
        seen.append((request.url.host, now[0]))
        return httpx.Response(200, headers={"content-type": "text/html"}, content=b"<p>x</p>")

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    throttles = HostThrottles(clock=clock, sleep=sleep)
    fetcher = WebFetcher(
        RobotsPolicy(client, clock=clock, wait=throttles.wait),
        throttles,
        client,
        clock=clock,
    )
    for url in ("https://a.pl/1", "https://a.pl/2", "https://b.pl/1"):
        _page(fetcher, url)
    assert seen[1][1] - seen[0][1] >= 1.0
    # The second host waits only for its own robots request, not for the first host.
    assert seen[2][1] == seen[1][1] + 1.0


def test_polish_diacritics_cp1250() -> None:
    body = (FIXTURES / "cp1250.html").read_bytes()
    site = Site(body, "text/html; charset=windows-1250")
    page = _page(build_web_fetcher(httpx.MockTransport(site)), "https://a.pl/x")
    assert "ą ę ł ń ó ś ź ż" in page.text


def test_built_fetcher_uses_one_throttle_for_robots_and_pages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[int, str]] = []
    monkeypatch.setattr(
        HostThrottles, "wait", lambda self, host, deadline=None: calls.append((id(self), host))
    )
    site = Site(b"<p>x</p>", "text/html")
    fetcher = build_web_fetcher(httpx.MockTransport(site))
    _page(fetcher, "https://a.pl/1")
    assert [host for _, host in calls] == ["a.pl", "a.pl"]
    assert {ident for ident, _ in calls} == {id(fetcher._throttles)}

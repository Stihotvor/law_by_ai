"""RobotsPolicy: status mapping, size cap, per-host cache, redirects."""

from collections.abc import Callable

import httpx
import pytest

from agents.fetch.errors import SourceConfigError
from agents.fetch.web.robots import RobotsDecision, RobotsPolicy

Handler = Callable[[httpx.Request], httpx.Response]


def _policy(handler: Handler, check_host: Callable[[str], None] | None = None) -> RobotsPolicy:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return RobotsPolicy(client, check_host=check_host or (lambda host: None))


def _status(code: int) -> Handler:
    return lambda request: httpx.Response(code)


def test_missing_robots_allows() -> None:
    assert _policy(_status(404)).check("https://a.pl/x") is RobotsDecision.ALLOW


@pytest.mark.parametrize("status", [401, 403])
def test_access_denied_denies(status: int) -> None:
    assert _policy(_status(status)).check("https://a.pl/x") is RobotsDecision.DISALLOW


def _timeout(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("slow")


def _network(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("down")


@pytest.mark.parametrize(
    "handler",
    [
        _status(500),
        _timeout,
        _network,
        lambda request: httpx.Response(200, content=b"a" * 600 * 1024),
    ],
    ids=["http500", "timeout", "network", "big-body"],
)
def test_unreachable_file_is_unavailable(handler: Handler) -> None:
    assert _policy(handler).check("https://a.pl/x") is RobotsDecision.UNAVAILABLE


def test_disallow_rule() -> None:
    body = b"User-agent: *\nDisallow: /private\n"
    policy = _policy(lambda request: httpx.Response(200, content=body))
    assert policy.check("https://a.pl/private/a") is RobotsDecision.DISALLOW
    assert policy.check("https://a.pl/public") is RobotsDecision.ALLOW


def test_one_request_per_host() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(404)

    policy = _policy(handler)
    for path in ("/a", "/b", "/c"):
        policy.check(f"https://a.pl{path}")
    assert seen == ["https://a.pl/robots.txt"]


def test_cache_is_keyed_per_host() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        return httpx.Response(404)

    policy = _policy(handler)
    policy.check("https://a.pl/x")
    policy.check("https://b.pl/x")
    assert seen == ["a.pl", "b.pl"]


def test_unavailable_is_not_cached() -> None:
    answers = iter([500, 404])
    policy = _policy(lambda request: httpx.Response(next(answers)))
    assert policy.check("https://a.pl/x") is RobotsDecision.UNAVAILABLE
    assert policy.check("https://a.pl/x") is RobotsDecision.ALLOW


def _redirects(count: int) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        hop = int(request.url.params.get("n", "0"))
        if hop < count:
            return httpx.Response(302, headers={"Location": f"/robots.txt?n={hop + 1}"})
        return httpx.Response(404)

    return handler


def test_follows_three_redirects() -> None:
    assert _policy(_redirects(3)).check("https://a.pl/x") is RobotsDecision.ALLOW


def test_fourth_redirect_is_unavailable() -> None:
    assert _policy(_redirects(4)).check("https://a.pl/x") is RobotsDecision.UNAVAILABLE


def test_http_redirect_is_unavailable() -> None:
    policy = _policy(lambda r: httpx.Response(302, headers={"Location": "http://a.pl/robots.txt"}))
    assert policy.check("https://a.pl/x") is RobotsDecision.UNAVAILABLE


def test_each_hop_passes_address_check() -> None:
    checked: list[str] = []

    def check_host(host: str) -> None:
        checked.append(host)
        if host == "evil.pl":
            raise SourceConfigError("host is not public")

    policy = _policy(
        lambda r: httpx.Response(302, headers={"Location": "https://evil.pl/robots.txt"}),
        check_host,
    )
    assert policy.check("https://a.pl/x") is RobotsDecision.UNAVAILABLE
    assert checked == ["a.pl", "evil.pl"]


def test_two_threads_fetch_robots_once_per_host() -> None:
    import threading
    import time

    count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal count
        count += 1
        time.sleep(0.05)
        return httpx.Response(200, text="User-agent: *\nAllow: /\n")

    policy = _policy(handler)
    results: list[RobotsDecision] = []
    threads = [
        threading.Thread(target=lambda: results.append(policy.check("https://a.pl/x")))
        for _ in range(2)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert count == 1
    assert results == [RobotsDecision.ALLOW, RobotsDecision.ALLOW]

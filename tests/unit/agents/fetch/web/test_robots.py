"""RobotsPolicy: status mapping, size cap, per-host cache, redirects."""

from collections.abc import Callable, Iterator

import httpx
import pytest

from agents.fetch.errors import SourceConfigError
from agents.fetch.web.robots import RobotsDecision, RobotsPolicy

Handler = Callable[[httpx.Request], httpx.Response]


def _policy(handler: Handler, check_host: Callable[[str], None] | None = None) -> RobotsPolicy:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return RobotsPolicy(
        client, check_host=check_host or (lambda host: None), wait=lambda host, deadline: None
    )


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


def test_default_port_and_host_case_share_one_cache_entry() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(404)

    policy = _policy(handler)
    policy.check("https://a.pl/x")
    policy.check("https://A.pl:443/x")
    assert seen == ["https://a.pl/robots.txt"]


def test_robots_url_drops_userinfo() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(404)

    _policy(handler).check("https://user:pw@a.pl:8443/x")
    assert seen == ["https://a.pl:8443/robots.txt"]


def test_robots_request_timeout_is_capped_by_deadline() -> None:
    timeouts: list[float | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        timeouts.append(request.extensions["timeout"]["read"])
        return httpx.Response(404)

    clock = lambda: 10.0  # noqa: E731
    client = httpx.Client(transport=httpx.MockTransport(handler))
    policy = RobotsPolicy(
        client, check_host=lambda host: None, clock=clock, wait=lambda host, deadline: None
    )
    policy.check("https://a.pl/x", deadline=12.0)
    assert timeouts == [2.0]


def test_expired_deadline_raises_total_timeout() -> None:
    from agents.fetch.errors import FetchTransportError

    client = httpx.Client(transport=httpx.MockTransport(_status(404)))
    policy = RobotsPolicy(
        client, check_host=lambda host: None, clock=lambda: 10.0, wait=lambda host, deadline: None
    )
    with pytest.raises(FetchTransportError, match="total timeout"):
        policy.check("https://a.pl/x", deadline=9.0)


def _rules(body: str) -> RobotsPolicy:
    return _policy(lambda request: httpx.Response(200, content=body.encode()))


@pytest.mark.parametrize(
    ("body", "path", "expected"),
    [
        ("User-agent: *\nDisallow: /*.pdf$\n", "/doc/x.pdf", RobotsDecision.DISALLOW),
        ("User-agent: *\nDisallow: /*.pdf$\n", "/doc/x.pdf?a=1", RobotsDecision.ALLOW),
        ("User-agent: *\nDisallow: /*.pdf$\n", "/doc/x.pdfx", RobotsDecision.ALLOW),
        ("User-agent: *\nDisallow: /*?session=\n", "/p?session=1", RobotsDecision.DISALLOW),
        ("User-agent: *\nDisallow: /*?session=\n", "/p?other=1", RobotsDecision.ALLOW),
        ("User-agent: *\nAllow: /\nDisallow: /private\n", "/private/x", RobotsDecision.DISALLOW),
        ("User-agent: *\nAllow: /\nDisallow: /private\n", "/open", RobotsDecision.ALLOW),
        ("User-agent: *\nDisallow: /a\nAllow: /a/b\n", "/a/b/c", RobotsDecision.ALLOW),
        ("User-agent: *\nDisallow: /a\nAllow: /a\n", "/a", RobotsDecision.ALLOW),
        ("User-agent: *\nDisallow: /a*b*c$\n", "/axbxc", RobotsDecision.DISALLOW),
        ("User-agent: *\nDisallow: /a*b*c$\n", "/axbxcd", RobotsDecision.ALLOW),
        ("User-agent: *\nDisallow: /a*b*c\n", "/axc", RobotsDecision.ALLOW),
        ("User-agent: *\nDisallow: /a*b\n", "/a", RobotsDecision.ALLOW),
        ("User-agent: *\nDisallow: /a*b\n", "/azzb", RobotsDecision.DISALLOW),
        ("User-agent: *\nDisallow: /*b$\n", "/ab", RobotsDecision.DISALLOW),
        ("User-agent: *\nDisallow: /ab*b$\n", "/ab", RobotsDecision.ALLOW),
        ("User-agent: *\nDisallow:\n", "/x", RobotsDecision.ALLOW),
        ("User-agent: *\nDisallow: /$\n", "/", RobotsDecision.DISALLOW),
        ("User-agent: *\nDisallow: /$\n", "/x", RobotsDecision.ALLOW),
    ],
)
def test_rfc9309_matching(body: str, path: str, expected: RobotsDecision) -> None:
    assert _rules(body).check(f"https://a.pl{path}") is expected


def test_empty_path_is_the_root() -> None:
    assert _rules("User-agent: *\nDisallow: /$\n").check("https://a.pl") is RobotsDecision.DISALLOW


def test_own_group_beats_the_wildcard_group() -> None:
    body = "User-agent: *\nDisallow: /\n\nUser-agent: LawByAIBot\nDisallow: /x\n"
    policy = _rules(body)
    assert policy.check("https://a.pl/y") is RobotsDecision.ALLOW
    assert policy.check("https://a.pl/x") is RobotsDecision.DISALLOW


def test_agent_match_is_case_insensitive_and_groups_with_many_agents() -> None:
    body = "User-agent: Other\nUser-agent: LAWBYAIBOT\nDisallow: /x\n"
    assert _rules(body).check("https://a.pl/x") is RobotsDecision.DISALLOW


def test_groups_for_our_agent_are_merged() -> None:
    body = "User-agent: lawbyaibot\nDisallow: /a\nUser-agent: lawbyaibot\nDisallow: /b\n"
    policy = _rules(body)
    assert policy.check("https://a.pl/a") is RobotsDecision.DISALLOW
    assert policy.check("https://a.pl/b") is RobotsDecision.DISALLOW


def test_other_agent_only_and_stray_lines_allow() -> None:
    body = "Disallow: /x\nnonsense\nSitemap: https://a.pl/s.xml\nUser-agent: Other\nDisallow: /\n"
    assert _rules(body).check("https://a.pl/x") is RobotsDecision.ALLOW


def test_comments_and_spacing_are_ignored() -> None:
    body = "User-agent : * # all\nDisallow : /x # no\n"
    assert _rules(body).check("https://a.pl/x") is RobotsDecision.DISALLOW


def test_bom_does_not_hide_the_first_rule() -> None:
    body = b"\xef\xbb\xbfUser-agent: *\nDisallow: /x\n"
    policy = _policy(lambda request: httpx.Response(200, content=body))
    assert policy.check("https://a.pl/x") is RobotsDecision.DISALLOW


def test_slow_host_does_not_block_another_host() -> None:
    import threading

    release = threading.Event()
    started = threading.Event()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "a.pl":
            started.set()
            release.wait(5)
        return httpx.Response(404)

    policy = _policy(handler)
    slow = threading.Thread(target=lambda: policy.check("https://a.pl/x"))
    slow.start()
    assert started.wait(5)
    other_done = threading.Event()
    results: list[RobotsDecision] = []

    def other() -> None:
        results.append(policy.check("https://b.pl/x"))
        other_done.set()

    thread = threading.Thread(target=other)
    thread.start()
    finished_before_release = other_done.wait(2)  # a shared global lock would fail here
    release.set()
    slow.join()
    thread.join()
    assert finished_before_release
    assert results == [RobotsDecision.ALLOW]


def test_waits_on_the_host_throttle_before_every_robots_request() -> None:
    events: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        events.append(f"get {request.url.host}")
        return httpx.Response(500)

    def wait(host: str, deadline: float | None) -> None:
        events.append(f"wait {host} {deadline}")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    policy = RobotsPolicy(client, check_host=lambda host: None, wait=wait, clock=lambda: 1.0)
    policy.check("https://a.pl/x", deadline=9.0)
    policy.check("https://a.pl/x", deadline=9.0)
    assert events == ["wait a.pl 9.0", "get a.pl"] * 2


def test_throttle_timeout_is_a_total_timeout_not_unavailable() -> None:
    from agents.fetch.errors import FetchTransportError

    def wait(host: str, deadline: float | None) -> None:
        raise FetchTransportError("total timeout")

    client = httpx.Client(transport=httpx.MockTransport(_status(404)))
    policy = RobotsPolicy(client, check_host=lambda host: None, wait=wait)
    with pytest.raises(FetchTransportError, match="total timeout"):
        policy.check("https://a.pl/x")


def test_deadline_is_checked_on_every_body_chunk() -> None:
    from agents.fetch.errors import FetchTransportError

    now = [0.0]

    class Slow(httpx.SyncByteStream):
        def __iter__(self):  # type: ignore[no-untyped-def]
            yield b"User-agent: *\n"
            now[0] = 10.0
            yield b"Disallow: /x\n"

    client = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, stream=Slow()))
    )
    policy = RobotsPolicy(
        client, check_host=lambda host: None, clock=lambda: now[0], wait=lambda host, deadline: None
    )
    with pytest.raises(FetchTransportError, match="total timeout"):
        policy.check("https://a.pl/x", deadline=5.0)


@pytest.mark.parametrize(
    ("body", "path", "expected"),
    [
        ("Disallow: /private\n", "/%70rivate/x", RobotsDecision.DISALLOW),
        ("Disallow: /%70rivate\n", "/private/x", RobotsDecision.DISALLOW),
        ("Disallow: /%50rivate\n", "/Private", RobotsDecision.DISALLOW),
        ("Disallow: /a%2fb\n", "/a%2Fb", RobotsDecision.DISALLOW),
        ("Disallow: /a%2fb\n", "/a/b", RobotsDecision.ALLOW),
        ("Disallow: /a%2Fb\n", "/a%2fb", RobotsDecision.DISALLOW),
        ("Disallow: /x%zz\n", "/x%zz", RobotsDecision.DISALLOW),
        ("Disallow: /~u\n", "/%7eu", RobotsDecision.DISALLOW),
    ],
)
def test_unreserved_escapes_are_normalised(body: str, path: str, expected: RobotsDecision) -> None:
    assert _rules("User-agent: *\n" + body).check(f"https://a.pl{path}") is expected


def test_wait_is_a_required_argument() -> None:
    client = httpx.Client(transport=httpx.MockTransport(_status(404)))
    with pytest.raises(TypeError):
        RobotsPolicy(client)  # type: ignore[call-arg]


def test_deadline_is_checked_between_small_network_chunks() -> None:
    now = [0.0]
    sent = [0]

    class Trickle(httpx.SyncByteStream):
        def __iter__(self) -> Iterator[bytes]:
            for _ in range(100):
                sent[0] += 1
                now[0] += 1.0
                yield b"#" * 10

    from agents.fetch.errors import FetchTransportError

    client = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, stream=Trickle()))
    )
    policy = RobotsPolicy(
        client, check_host=lambda host: None, clock=lambda: now[0], wait=lambda h, d: None
    )
    with pytest.raises(FetchTransportError, match="total timeout"):
        policy.check("https://a.pl/x", deadline=5.0)
    assert sent[0] <= 6


def test_same_host_waiter_gives_up_at_the_deadline() -> None:
    import threading

    from agents.fetch.errors import FetchTransportError

    release = threading.Event()
    started = threading.Event()
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.host)
        started.set()
        release.wait(5)
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    policy = RobotsPolicy(
        client, check_host=lambda host: None, clock=lambda: 0.0, wait=lambda h, d: None
    )
    first = threading.Thread(target=lambda: policy.check("https://a.pl/x"))
    first.start()
    assert started.wait(5)
    try:
        with pytest.raises(FetchTransportError, match="total timeout"):
            policy.check("https://a.pl/y", deadline=0.05)
    finally:
        release.set()
        first.join()
    assert requests == ["a.pl"]


def test_robots_request_asks_for_identity_encoding() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["Accept-Encoding"])
        return httpx.Response(404)

    _policy(handler).check("https://a.pl/x")
    assert seen == ["identity"]


@pytest.mark.parametrize("encoding", ["gzip", "br", " GZIP "])
def test_encoded_robots_body_is_unavailable_and_never_read(encoding: str) -> None:
    import gzip

    read = [0]
    payload = gzip.compress(b"User-agent: *\nDisallow: /\n")

    class Trickle(httpx.SyncByteStream):
        def __iter__(self) -> Iterator[bytes]:
            for byte in payload:
                read[0] += 1
                yield bytes([byte])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"Content-Encoding": encoding}, stream=Trickle())

    assert _policy(handler).check("https://a.pl/x") is RobotsDecision.UNAVAILABLE
    assert read[0] == 0


def test_identity_encoding_is_accepted() -> None:
    headers = {"Content-Encoding": "identity"}
    policy = _policy(lambda r: httpx.Response(200, headers=headers, content=b"Disallow: /\n"))
    assert policy.check("https://a.pl/x") is RobotsDecision.ALLOW


def test_cached_path_still_checks_the_deadline() -> None:
    from agents.fetch.errors import FetchTransportError

    policy = RobotsPolicy(
        httpx.Client(transport=httpx.MockTransport(_status(404))),
        check_host=lambda host: None,
        clock=lambda: 5.0,
        wait=lambda h, d: None,
    )
    assert policy.check("https://a.pl/x") is RobotsDecision.ALLOW
    with pytest.raises(FetchTransportError, match="total timeout"):
        policy.check("https://a.pl/x", deadline=5.0)


def test_deadline_is_rechecked_after_taking_the_lock() -> None:
    from agents.fetch.errors import FetchTransportError

    times = iter([0.0, 0.0, 0.0, 5.0])
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    policy = RobotsPolicy(
        client,
        check_host=lambda host: None,
        clock=lambda: next(times, 5.0),
        wait=lambda h, d: None,
    )
    with pytest.raises(FetchTransportError, match="total timeout"):
        policy.check("https://a.pl/x", deadline=1.0)
    assert requests == []
    assert policy._locks[("https", "a.pl", 443)].acquire(blocking=False)


def _timed_policy(times: list[float]) -> tuple[RobotsPolicy, list[str]]:
    clock = iter(times)
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        return httpx.Response(404)

    policy = RobotsPolicy(
        httpx.Client(transport=httpx.MockTransport(handler)),
        check_host=lambda host: None,
        clock=lambda: next(clock, 99.0),
        wait=lambda h, d: None,
    )
    return policy, requests


def test_guard_wait_is_bounded_by_the_deadline() -> None:
    from agents.fetch.errors import FetchTransportError

    policy, requests = _timed_policy([0.0, 0.0])
    assert policy._guard.acquire()
    try:
        with pytest.raises(FetchTransportError) as info:
            policy.check("https://a.pl/x", deadline=0.05)
    finally:
        policy._guard.release()
    assert str(info.value) == "total timeout"
    assert requests == []


def test_expired_deadline_before_the_guard_raises() -> None:
    from agents.fetch.errors import FetchTransportError

    policy, requests = _timed_policy([0.0, 5.0])
    with pytest.raises(FetchTransportError, match="total timeout"):
        policy.check("https://a.pl/x", deadline=1.0)
    assert requests == []
    assert policy._guard.acquire(blocking=False)


def test_host_lock_timeout_uses_the_recomputed_remaining_time() -> None:
    timeouts: list[float] = []

    class Recording:
        def acquire(self, timeout: float = -1.0) -> bool:
            timeouts.append(timeout)
            return True

        def release(self) -> None:
            pass

    policy, requests = _timed_policy([0.0, 1.0, 4.0, 4.0, 4.0])
    policy._locks[("https", "a.pl", 443)] = Recording()  # type: ignore[assignment]
    assert policy.check("https://a.pl/x", deadline=10.0) is RobotsDecision.ALLOW
    assert timeouts == [6.0]
    assert requests == ["https://a.pl/robots.txt"]


def test_no_deadline_waits_without_limit_for_both_locks() -> None:
    timeouts: list[float] = []

    class Recording:
        def acquire(self, timeout: float = -1.0) -> bool:
            timeouts.append(timeout)
            return True

        def release(self) -> None:
            pass

    policy, _ = _timed_policy([])
    policy._guard = Recording()  # type: ignore[assignment]
    policy._locks[("https", "a.pl", 443)] = Recording()  # type: ignore[assignment]
    assert policy.check("https://a.pl/x") is RobotsDecision.ALLOW
    assert timeouts == [-1.0, -1.0]

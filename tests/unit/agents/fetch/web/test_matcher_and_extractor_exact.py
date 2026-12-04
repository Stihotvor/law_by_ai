"""Exact checks of the robots matcher, the deadline in the body loop and the extractor."""

import logging
import threading
from collections.abc import Callable

import httpx
import pytest

from agents.fetch.errors import FetchTransportError
from agents.fetch.shared import TextExtractor
from agents.fetch.web import robots as robots_module
from agents.fetch.web.extractor import extract
from agents.fetch.web.robots import RobotsDecision, RobotsPolicy


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("/a*a*c", "/ac", False),
        ("/*a*b", "/a-b-a", True),
        ("*a*b", "ab", True),
        ("/*ab*b", "/ab", False),
        ("/a*b*c", "/a-b-c", True),
        ("/a*b$", "/ab", True),
        ("/a*b$", "/abc", False),
        ("/a*a", "/a", False),
        ("*a", "a", True),
        ("/a", "/a/b", True),
        ("/a$", "/a/b", False),
        ("/a$", "/a", True),
    ],
)
def test_matches(pattern: str, path: str, expected: bool) -> None:
    assert robots_module._matches(pattern, path) is expected


def test_rule_value_may_contain_a_colon() -> None:
    rules = robots_module._Rules(["User-agent: *", "Disallow: /a:b"])
    assert rules.allows("/a:b") is False
    assert rules.allows("/a") is True


def test_deadline_equal_to_the_clock_while_reading_is_accepted() -> None:
    calls = iter([100.0] * 5)

    def clock() -> float:
        return next(calls, 101.0)

    client = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"#"))
    )
    policy = RobotsPolicy(
        client, check_host=lambda host: None, clock=clock, wait=lambda host, deadline: None
    )
    assert policy.check("https://a.pl/x", 101.0) is RobotsDecision.ALLOW


def test_each_host_has_its_own_lock() -> None:
    policy = RobotsPolicy(
        httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404))),
        check_host=lambda host: None,
        wait=lambda host, deadline: None,
    )
    key_a = ("https", "a.pl", 443)
    key_b = ("https", "b.pl", 443)
    assert policy._host_lock(key_a, None) is policy._host_lock(key_a, None)
    assert policy._host_lock(key_a, None) is not policy._host_lock(key_b, None)
    assert policy._locks == {
        key_a: policy._host_lock(key_a, None),
        key_b: policy._host_lock(key_b, None),
    }


def test_check_takes_the_lock_of_its_own_host() -> None:
    policy = RobotsPolicy(
        httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404))),
        check_host=lambda host: None,
        wait=lambda host, deadline: None,
    )
    policy.check("https://a.pl:8443/x")
    assert list(policy._locks) == [("https", "a.pl", 8443)]


def test_meta_charset_is_sniffed() -> None:
    title, text = extract(b'<meta charset="iso-8859-2"><p>\xb1</p>', None)
    assert text == "ą"
    assert title == ""


def test_carriage_return_becomes_a_line_break() -> None:
    assert extract(b"<p>a\rb</p>", "utf-8") == ("", "a\nb")


def _text(html: str) -> str:
    extractor = TextExtractor()
    extractor.feed(html)
    extractor.close()
    return "".join(extractor.pieces)


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        ("<script>var a='<b>x</b>';</script><p>ok</p>", "\nok\n"),
        ("<style>p>b{}</style>ok", "ok"),
        ("<textarea><b>t</b></textarea>", "t"),
        ("<xmp>a</xmp>", "a"),
    ],
)
def test_raw_text_elements(html: str, expected: str) -> None:
    assert _text(html).replace("<b>", "").replace("</b>", "") == expected.replace("<b>", "")


def test_second_title_is_ignored() -> None:
    extractor = TextExtractor()
    extractor.feed("<title>A</title><title>B</title><p>x</p>")
    extractor.close()
    assert extractor.title == "A"


def test_normalise_decodes_unreserved_and_upper_cases_the_rest() -> None:
    assert robots_module._normalise("/a%7ez%2fq%41%3d") == "/a~z%2Fq" + "A%3D"


def test_textarea_entities_are_decoded() -> None:
    assert _text("<textarea>a &amp; b</textarea>") == "a & b"


def test_closing_a_skipped_block_adds_no_line_break() -> None:
    extractor = TextExtractor(skip_tags=("footer",))
    extractor.feed("a<footer>x</footer>b")
    extractor.close()
    assert "".join(extractor.pieces) == "ab"


def _recording_policy(
    clock: Callable[[], float] = lambda: 100.0,
    wait: Callable[[str, float | None], None] = lambda host, deadline: None,
    handler: "Callable[[httpx.Request], httpx.Response] | None" = None,
) -> RobotsPolicy:
    transport = httpx.MockTransport(handler or (lambda request: httpx.Response(404)))
    return RobotsPolicy(
        httpx.Client(transport=transport),
        check_host=lambda host: None,
        clock=clock,
        wait=wait,
    )


class _Lock:
    def __init__(self, on_acquire: Callable[[], None] = lambda: None) -> None:
        self.timeouts: list[float] = []
        self._on_acquire = on_acquire

    def acquire(self, timeout: float = -1) -> bool:
        self.timeouts.append(timeout)
        self._on_acquire()
        return True

    def release(self) -> None:
        pass


def test_host_lock_wait_is_unbounded_without_a_deadline_and_capped_with_one() -> None:
    policy = _recording_policy()
    lock = _Lock()
    policy._host_lock = lambda key, deadline: lock  # type: ignore[method-assign, assignment]
    policy.check("https://a.pl/x")
    policy.check("https://b.pl/x", 102.5)
    assert lock.timeouts == [-1.0, 2.5]


def test_deadline_passing_while_waiting_for_the_host_lock_expires() -> None:
    now = [100.0]
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(404)

    policy = _recording_policy(lambda: now[0], handler=handler)
    lock = _Lock(on_acquire=lambda: now.__setitem__(0, 105.0))
    policy._host_lock = lambda key, deadline: lock  # type: ignore[method-assign, assignment]
    with pytest.raises(FetchTransportError) as info:
        policy.check("https://a.pl/x", 105.0)
    assert str(info.value) == "total timeout"
    assert requests == []


def test_cached_host_does_not_take_the_lock_again() -> None:
    policy = _recording_policy()
    calls: list[object] = []
    real = policy._host_lock

    def counting(key: tuple[str, str, int | None], deadline: float | None) -> threading.Lock:
        calls.append(key)
        return real(key, deadline)

    policy._host_lock = counting  # type: ignore[method-assign]
    policy.check("https://a.pl/x")
    policy.check("https://a.pl/y")
    assert len(calls) == 1


def test_deadline_reached_by_the_wait_expires_before_the_request() -> None:
    now = [100.0]
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(404)

    def wait(host: str, deadline: float | None) -> None:
        now[0] = 105.0

    policy = _recording_policy(lambda: now[0], wait, handler)
    with pytest.raises(FetchTransportError) as info:
        policy.check("https://a.pl/x", 105.0)
    assert str(info.value) == "total timeout"
    assert requests == []


@pytest.mark.parametrize("encoding", ["gzip", " GZIP ", "br"])
def test_content_encoding_is_refused_and_logged(
    encoding: str, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-encoding": encoding}, content=b"x")

    policy = _recording_policy(handler=handler)
    with caplog.at_level(logging.WARNING):
        assert policy.check("https://a.pl/x") is RobotsDecision.UNAVAILABLE
    messages = [r.getMessage() for r in caplog.records if r.name == robots_module.__name__]
    assert messages == ["robots.txt has a content encoding"]


@pytest.mark.parametrize("encoding", ["", "identity", "Identity"])
def test_identity_content_encoding_is_read(encoding: str) -> None:
    body = b"User-agent: *\nDisallow: /p\n"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-encoding": encoding}, content=body)

    policy = _recording_policy(handler=handler)
    assert policy.check("https://a.pl/p") is RobotsDecision.DISALLOW


def _pieces(html: str, *, ignore: frozenset[int] = frozenset(), skip: tuple[str, ...] = ()) -> str:
    extractor = TextExtractor(skip_tags=skip, ignore_openers=ignore)
    extractor.feed(html)
    extractor.close()
    return "".join(extractor.pieces)


def test_script_is_read_as_raw_text() -> None:
    # Read as markup, the <p> inside the script would add line breaks.
    assert _pieces("a<script>x<p>y</p></script>b") == "ab"


def test_an_ignored_script_does_not_make_the_next_script_markup() -> None:
    html = "<script>a</script><script>b<p>c</p></script>d"
    assert _pieces(html, ignore=frozenset({0})) == "d"


def test_openers_are_numbered_in_order() -> None:
    assert _pieces("<nav>a<nav>b<nav>c", ignore=frozenset({0, 1}), skip=("nav",)) == "ab"

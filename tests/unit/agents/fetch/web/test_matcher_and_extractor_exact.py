"""Exact checks of the robots matcher, the deadline in the body loop and the extractor."""

import threading

import httpx
import pytest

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
    calls = iter([100.0, 100.0])

    def clock() -> float:
        return next(calls, 101.0)

    client = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"#"))
    )
    policy = RobotsPolicy(
        client, check_host=lambda host: None, clock=clock, wait=lambda host, deadline: None
    )
    assert policy.check("https://a.pl/x", 101.0) is RobotsDecision.ALLOW


def test_hosts_do_not_block_each_other() -> None:
    started = threading.Event()
    release = threading.Event()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "a.pl":
            started.set()
            release.wait(5)
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    policy = RobotsPolicy(client, check_host=lambda host: None, wait=lambda host, deadline: None)
    slow = threading.Thread(target=policy.check, args=("https://a.pl/x",))
    slow.start()
    assert started.wait(5)
    results: list[RobotsDecision] = []
    other = threading.Thread(target=lambda: results.append(policy.check("https://b.pl/x")))
    other.start()
    other.join(2)
    finished = not other.is_alive()
    release.set()
    slow.join(5)
    other.join(5)
    assert finished
    assert results == [RobotsDecision.ALLOW]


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

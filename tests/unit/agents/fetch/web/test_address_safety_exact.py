"""Exact behaviour of the pinned transport and of the address rules of the web fetcher."""

import ssl
import time
from collections.abc import Callable
from typing import Any

import httpcore
import httpx
import pytest

from agents.fetch.errors import (
    DocumentRejectedError,
    RedirectNotAllowedError,
    SourceConfigError,
)
from agents.fetch.shared import TextExtractor
from agents.fetch.web import WebPage, build_web_fetcher
from agents.fetch.web import transport as transport_module
from agents.fetch.web.transport import PinnedBackend, pinned_transport
from agents.fetch.web.urls import canonical_web_url
from core.http_deadline import DeadlineStream, call_deadline

Args = list[tuple[Any, ...]]


@pytest.fixture
def connects(monkeypatch: pytest.MonkeyPatch) -> tuple[Args, httpcore.MockStream]:
    calls: Args = []
    stream = httpcore.MockStream([])

    def connect(self: object, *args: Any) -> httpcore.NetworkStream:
        calls.append(args)
        return stream

    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", connect)
    return calls, stream


def test_every_argument_reaches_the_socket(
    connects: tuple[Args, httpcore.MockStream], monkeypatch: pytest.MonkeyPatch
) -> None:
    hosts: list[str] = []
    monkeypatch.setattr(
        transport_module,
        "public_addresses",
        lambda host: hosts.append(host) or ["93.184.216.34"],
    )
    calls, inner = connects
    options = [(1, 2, 3)]
    stream = PinnedBackend().connect_tcp("example.pl", 443, 5.0, "192.0.2.1", options)
    assert hosts == ["example.pl"]
    assert calls == [("93.184.216.34", 443, 5.0, "192.0.2.1", options)]
    assert isinstance(stream, DeadlineStream)
    assert stream._stream is inner


def test_connect_timeout_ends_at_the_call_deadline(
    connects: tuple[Args, httpcore.MockStream], set_dns: Callable[..., None]
) -> None:
    set_dns("93.184.216.34")
    token = call_deadline.set(time.monotonic() + 100)
    try:
        PinnedBackend().connect_tcp("example.pl", 443, 500.0)
    finally:
        call_deadline.reset(token)
    assert 0 < connects[0][0][2] <= 100


def test_refusal_messages(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(SourceConfigError, match=r"^only port 443 is fetched$"):
        PinnedBackend().connect_tcp("example.pl", 80)
    monkeypatch.setattr(transport_module, "public_addresses", lambda _host: [])
    with pytest.raises(httpcore.ConnectError, match=r"^no address$"):
        PinnedBackend().connect_tcp("example.pl", 443)


def test_tls_context_checks_certificates_and_ignores_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []
    made = ssl.create_default_context()

    def create(**kwargs: Any) -> ssl.SSLContext:
        calls.append(kwargs)
        return made

    monkeypatch.setattr(httpx, "create_ssl_context", create)
    pool: Any = pinned_transport()._pool
    assert pool._ssl_context is made
    assert calls[-1] == {"trust_env": False}


def test_socket_deadline_is_set_only_during_the_fetch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FETCH_TOTAL_TIMEOUT", "30")
    left: list[float] = []

    def site(request: httpx.Request) -> httpx.Response:
        deadline = call_deadline.get()
        assert deadline is not None
        left.append(deadline - time.monotonic())
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        headers = {"content-type": "text/html", "content-encoding": ""}
        return httpx.Response(200, headers=headers, content=b"<p>t</p>")

    page = build_web_fetcher(httpx.MockTransport(site)).fetch("https://a.pl/a")
    assert isinstance(page, WebPage)
    assert all(0 < value <= 30 for value in left)
    assert call_deadline.get() is None


def test_rejection_messages() -> None:
    with pytest.raises(DocumentRejectedError, match=r"^URL is not accepted$"):
        build_web_fetcher().fetch("https://a.pl:444/x")

    def site(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(302, headers={"location": "https://a.pl:444/x"})

    message = r"^redirect to a URL that is not accepted$"
    with pytest.raises(RedirectNotAllowedError, match=message):
        build_web_fetcher(httpx.MockTransport(site)).fetch("https://a.pl/a")


def test_port_and_length_boundaries() -> None:
    longest = "https://a.pl/".ljust(1024, "a")
    assert canonical_web_url(longest) == longest
    assert canonical_web_url(longest + "a") is None
    assert canonical_web_url("https://a.pl:444/") is None


def test_open_skip_tags_are_counted() -> None:
    extractor = TextExtractor()
    counts = []
    for piece in ("<svg>", "<svg>", "<svg>", "</svg>", "</svg>", "</svg>"):
        extractor.feed(piece)
        counts.append(extractor._open_count["svg"])
    assert counts == [1, 2, 3, 2, 1, 0]


def test_closing_an_outer_tag_uncounts_the_inner_ones() -> None:
    extractor = TextExtractor()
    extractor.feed("<svg><template><template></svg>")
    assert extractor._open_count["template"] == 0
    assert extractor._open_count["svg"] == 0


def test_extractor_state() -> None:
    extractor = TextExtractor()
    assert extractor._gap is False
    assert extractor._no_cdata is False
    extractor.feed("<head><title> a </head>b")
    extractor.close()
    assert extractor.title == "a"
    assert extractor._title_state == 2
    assert extractor._gap is False
    extractor.feed("<p>")
    assert extractor._gap is False

"""Address rules of the web fetcher: URL form, pinned connection, redirects, encodings."""

import time
from collections.abc import Callable
from typing import Any

import httpcore
import httpx
import pytest

from agents.fetch.errors import (
    DocumentRejectedError,
    FetchTransportError,
    RedirectNotAllowedError,
    SourceConfigError,
)
from agents.fetch.web import WebSkip, build_web_fetcher
from agents.fetch.web.extractor import extract
from agents.fetch.web.transport import PinnedBackend
from agents.fetch.web.urls import canonical_web_url

HTML = {"content-type": "text/html"}


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("https://example.pl/a#part", "https://example.pl/a"),
        ("https://EXAMPLE.pl:443/a?b=1", "https://example.pl/a?b=1"),
        ("https://example.pl/zażółć", "https://example.pl/za%C5%BC%C3%B3%C5%82%C4%87"),
    ],
)
def test_url_is_canonical(given: str, expected: str) -> None:
    assert canonical_web_url(given) == expected


@pytest.mark.parametrize(
    "bad",
    [
        "http://example.pl/a",
        "ftp://example.pl/a",
        "example.pl/a",
        "https://",
        "https://user@example.pl/a",
        "https://user:pw@example.pl/a",
        "https://example.pl:8443/a",
        "https://example.pl:bad/a",
        "https://example.pl/" + "a" * 1100,
    ],
)
def test_url_is_refused(bad: str) -> None:
    assert canonical_web_url(bad) is None


class _Connects:
    """Record the addresses the pinned backend connects to; the first ones may fail."""

    def __init__(self, failures: int = 0) -> None:
        self.hosts: list[str] = []
        self.failures = failures

    def __call__(self, backend: object, host: str, port: int, *args: Any, **kwargs: Any) -> Any:
        self.hosts.append(host)
        if len(self.hosts) <= self.failures:
            raise httpcore.ConnectError("unreachable")
        return httpcore.MockStream([])


def _patch_connect(monkeypatch: pytest.MonkeyPatch, connects: _Connects) -> None:
    monkeypatch.setattr(
        httpcore.SyncBackend,
        "connect_tcp",
        lambda self, host, port, *a, **k: connects(self, host, port),
    )


def test_connects_to_the_checked_address(
    monkeypatch: pytest.MonkeyPatch, set_dns: Callable[..., None]
) -> None:
    set_dns("93.184.216.34")
    connects = _Connects()
    _patch_connect(monkeypatch, connects)
    PinnedBackend().connect_tcp("example.pl", 443)
    assert connects.hosts == ["93.184.216.34"]


def test_next_address_when_one_fails(
    monkeypatch: pytest.MonkeyPatch, set_dns: Callable[..., None]
) -> None:
    set_dns("2606:2800:220:1::1", "93.184.216.34")
    connects = _Connects(failures=1)
    _patch_connect(monkeypatch, connects)
    PinnedBackend().connect_tcp("example.pl", 443)
    assert connects.hosts == ["2606:2800:220:1::1", "93.184.216.34"]


@pytest.mark.parametrize(
    "addresses",
    [
        ("127.0.0.1",),
        ("10.0.0.5",),
        ("fec0::1",),
        ("224.0.0.1",),
        ("169.254.169.254",),
        ("::1",),
        ("93.184.216.34", "10.0.0.5"),
    ],
)
def test_private_address_never_connects(
    monkeypatch: pytest.MonkeyPatch, set_dns: Callable[..., None], addresses: tuple[str, ...]
) -> None:
    set_dns(*addresses)
    connects = _Connects()
    _patch_connect(monkeypatch, connects)
    with pytest.raises(SourceConfigError):
        PinnedBackend().connect_tcp("example.pl", 443)
    assert connects.hosts == []


def test_other_port_never_connects(monkeypatch: pytest.MonkeyPatch) -> None:
    connects = _Connects()
    _patch_connect(monkeypatch, connects)
    with pytest.raises(SourceConfigError):
        PinnedBackend().connect_tcp("example.pl", 6379)
    assert connects.hosts == []


def test_built_fetcher_uses_the_pinned_backend() -> None:
    pool = build_web_fetcher()._client._transport._pool  # type: ignore[attr-defined]
    assert isinstance(pool._network_backend, PinnedBackend)


@pytest.mark.parametrize(
    "location",
    ["https://a.pl:8443/x", "https://u:p@a.pl/x", "https://a.pl/" + "a" * 1100],
)
def test_redirect_to_a_refused_url(location: str, set_dns: Callable[..., None]) -> None:
    requests: list[str] = []

    def site(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(301, headers={"location": location})

    with pytest.raises(RedirectNotAllowedError):
        build_web_fetcher(httpx.MockTransport(site)).fetch("https://a.pl/a")
    assert requests == ["https://a.pl/robots.txt", "https://a.pl/a"]


def test_encoded_body_is_not_read() -> None:
    def site(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(200, headers={**HTML, "content-encoding": "gzip"}, stream=_Never())

    result = build_web_fetcher(httpx.MockTransport(site)).fetch("https://a.pl/a")
    assert result == WebSkip(reason="unsupported_encoding", url="https://a.pl/a")


class _Never(httpx.SyncByteStream):
    def __iter__(self):  # pragma: no cover - must not be read
        raise FetchTransportError("body was read")


def test_unmatched_end_tags_do_not_scan_the_open_stack() -> None:
    n = 200_000
    started = time.perf_counter()
    extract(b"<svg>" * n + b"</nav>" * n, None)
    assert time.perf_counter() - started < 20  # quadratic code takes many minutes


def test_redirect_fragment_is_dropped() -> None:
    def site(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        if request.url.path == "/a":
            return httpx.Response(301, headers={"location": "/b#" + "x" * 2000})
        return httpx.Response(200, headers=HTML, content=b"<p>t</p>")

    page = build_web_fetcher(httpx.MockTransport(site)).fetch("https://a.pl/a")
    assert page.url == "https://a.pl/b"


def test_last_error_when_no_address_connects(
    monkeypatch: pytest.MonkeyPatch, set_dns: Callable[..., None]
) -> None:
    set_dns("93.184.216.34")
    _patch_connect(monkeypatch, _Connects(failures=1))
    with pytest.raises(httpcore.ConnectError, match="unreachable"):
        PinnedBackend().connect_tcp("example.pl", 443)


def test_first_url_with_another_port_is_rejected() -> None:
    with pytest.raises(DocumentRejectedError):
        build_web_fetcher().fetch("https://a.pl:8443/x")

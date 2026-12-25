import os
import subprocess
import sys

import pytest

from agents.fetch.errors import FetchTransportError
from agents.fetch.formats.text import HtmlParser
from agents.fetch.shared import TextExtractor, Throttle, decode


class Fake:
    def __init__(self) -> None:
        self.now = 100.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _throttle(fake: Fake, interval: float) -> Throttle:
    return Throttle(lambda: interval, clock=fake.clock, sleep=fake.sleep)


def _text(html: str, **kwargs: object) -> str:
    extractor = TextExtractor(**kwargs)  # type: ignore[arg-type]
    extractor.feed(html)
    extractor.close()
    return "".join(extractor.pieces)


def test_throttle_sleeps_for_the_gap() -> None:
    fake = Fake()
    throttle = _throttle(fake, 1.0)
    throttle.wait()
    assert fake.sleeps == []
    throttle.wait()
    assert fake.sleeps == [1.0]


def test_deadline_shorter_than_gap_raises_without_sleeping() -> None:
    fake = Fake()
    throttle = _throttle(fake, 5.0)
    throttle.wait()
    with pytest.raises(FetchTransportError, match="total timeout"):
        throttle.wait(deadline=fake.now + 1.0)
    assert all(s <= 1.0 for s in fake.sleeps)
    assert fake.sleeps == []


def test_deadline_beyond_gap_sleeps_normally() -> None:
    fake = Fake()
    throttle = _throttle(fake, 1.0)
    throttle.wait()
    throttle.wait(deadline=fake.now + 10.0)
    assert fake.sleeps == [1.0]


def test_demo_html_parser_output_unchanged() -> None:
    html = (
        '<html><head><meta charset="cp1250"><title>T</title><style>x{}</style></head>'
        "<body><nav>menu</nav><p>Zażółć</p><script>1</script>"
        "<div>a   b</div></body></html>"
    ).encode("cp1250")
    assert HtmlParser().parse(html) == "Tmenu\nZażółć\na b"
    assert decode(b"caf\xc3\xa9", None, sniff_meta=False) == "café"


def test_extra_skip_tags_off_by_default() -> None:
    assert "menu" in _text("<nav>menu</nav><p>body</p>")


def test_extra_skip_tags_apply_on_request() -> None:
    text = _text("<nav>menu</nav><p>body</p>", skip_tags={"nav"})
    assert "menu" not in text
    assert "body" in text


def test_title_hook_holds_first_title() -> None:
    extractor = TextExtractor()
    extractor.feed("<title>First</title><p>x</p><title>Second</title>")
    assert extractor.title == "First"


@pytest.mark.parametrize("module", ["agents.fetch.shared", "agents.fetch.web.throttle"])
def test_module_imports_first_in_a_fresh_process(module: str) -> None:
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", f"import {module}"],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)},
    )
    assert result.returncode == 0, result.stderr


def test_one_patch_changes_the_limit_for_formats_and_web_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agents.fetch import text_limits
    from agents.fetch.formats.base import TextLimitError
    from agents.fetch.web.extractor import extract

    monkeypatch.setattr(text_limits, "MAX_TEXT_CHARS", 5)
    with pytest.raises(TextLimitError):
        HtmlParser().parse(b"<p>0123456789</p>")
    with pytest.raises(TextLimitError):
        extract(b"<p>0123456789</p>", None)


def test_deadline_equal_to_wake_up_time_still_sleeps() -> None:
    fake = Fake()
    throttle = _throttle(fake, 2.0)
    throttle.wait()
    fake.now += 1.0  # 1.0 s left of the gap; the sleep ends exactly at the deadline
    throttle.wait(deadline=fake.now + 1.0)
    assert fake.sleeps == [1.0]


def test_deadline_error_message_is_exact() -> None:
    fake = Fake()
    throttle = _throttle(fake, 5.0)
    throttle.wait()
    with pytest.raises(FetchTransportError) as info:
        throttle.wait(deadline=fake.now + 1.0)
    assert str(info.value) == "total timeout"


def test_deadline_bounds_the_wait_for_the_lock() -> None:
    fake = Fake()
    throttle = _throttle(fake, 1.0)
    assert throttle._lock.acquire()
    try:
        with pytest.raises(FetchTransportError) as info:
            throttle.wait(deadline=fake.now + 0.05)
    finally:
        throttle._lock.release()
    assert str(info.value) == "total timeout"


def test_lock_is_released_after_a_deadline_error() -> None:
    fake = Fake()
    throttle = _throttle(fake, 5.0)
    throttle.wait()
    with pytest.raises(FetchTransportError):
        throttle.wait(deadline=fake.now + 1.0)
    assert throttle._lock.acquire(blocking=False)
    throttle._lock.release()


def _title(html: str) -> str:
    extractor = TextExtractor()
    extractor.feed(html)
    extractor.close()
    return extractor.title


@pytest.mark.parametrize(
    "html",
    [
        "<title>T<p>body text",
        "<title>T<div>body",
        "<head><title>T</head><body>x",
        "<title>T<body>x",
    ],
)
def test_missing_title_close_does_not_swallow_the_page(html: str) -> None:
    assert _title(html) == "T"


def test_title_is_capped() -> None:
    assert len(_title("<title>" + "a" * 5000)) == 1024


def test_title_inside_svg_is_not_the_page_title() -> None:
    assert _title("<svg><title>icon</title></svg><p>x</p>") == ""
    assert _title("<svg><title>icon</title></svg><title>Real</title>") == "Real"


def test_skip_open_reports_an_unclosed_skip_tag() -> None:
    extractor = TextExtractor(skip_tags=("nav",))
    extractor.feed("<nav>menu<p>body")
    assert extractor.skip_open
    extractor = TextExtractor(skip_tags=("nav",))
    extractor.feed("<nav>menu</nav><p>body")
    assert not extractor.skip_open


class _RecordingLock:
    def __init__(self) -> None:
        self.timeouts: list[float] = []

    def acquire(self, timeout: float = -1) -> bool:
        self.timeouts.append(timeout)
        return True

    def release(self) -> None:
        pass


def test_lock_wait_is_capped_by_the_deadline() -> None:
    fake = Fake()
    throttle = _throttle(fake, 0.0)
    lock = _RecordingLock()
    throttle._lock = lock  # type: ignore[assignment]
    throttle.wait()
    throttle.wait(deadline=100.5)
    throttle.wait(deadline=99.0)
    assert lock.timeouts == [-1, 0.5, 0.0]


@pytest.mark.parametrize("interval", [0.0, -5.0])
def test_no_gap_means_no_sleep(interval: float) -> None:
    fake = Fake()
    throttle = _throttle(fake, interval)
    throttle.wait()
    throttle.wait()
    assert fake.sleeps == []


def test_gap_already_elapsed_does_not_sleep() -> None:
    fake = Fake()
    sleeps: list[float] = []
    throttle = Throttle(lambda: 1.0, clock=fake.clock, sleep=sleeps.append)
    throttle.wait()
    fake.now += 1.0
    throttle.wait()
    assert sleeps == []


def test_unclosed_reports_openers_and_ignore_openers_skips_only_those() -> None:
    html = "<nav>menu</nav><nav>open<p>body"
    first = TextExtractor(skip_tags=("nav",))
    first.feed(html)
    first.close()
    assert first.unclosed == frozenset({1})
    second = TextExtractor(skip_tags=("nav",), ignore_openers=first.unclosed)
    second.feed(html)
    second.close()
    assert "".join(second.pieces) == "open\nbody"
    assert not second.skip_open


def test_end_tag_closes_the_inner_unclosed_skip_tags_too() -> None:
    extractor = TextExtractor(skip_tags=("nav",))
    extractor.feed("<nav>a<template>b</nav>c")
    assert not extractor.skip_open
    assert "".join(extractor.pieces) == "c"

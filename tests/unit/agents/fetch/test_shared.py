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

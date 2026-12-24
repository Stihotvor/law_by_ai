"""Local Tesseract adapter: the programs are fake, real runs are in tests/integration."""

import subprocess
from collections.abc import Callable
from io import BytesIO
from types import SimpleNamespace
from typing import Any

import pytest
from pypdf import PdfWriter

from agents.fetch.ocr import tesseract as mod
from agents.fetch.ocr.errors import OcrConfigError, OcrInputError, OcrProviderError
from agents.fetch.ocr.tesseract import TesseractOcrProvider

from .conftest import MARKER

LIMIT = ["/usr/bin/prlimit", "--as=536870912", "--"]
READ = [*LIMIT, "/usr/bin/tesseract", "stdin", "stdout", "-l", "pol"]


def _render(page: int) -> list[str]:
    options = ["-gray", "-scale-to", "3508", "-f", str(page), "-l", str(page), "-"]
    return [*LIMIT, "/usr/bin/pdftoppm", *options]


def _pdf(pages: int) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(72, 72)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


class FakeRun:
    """Stands in for ``subprocess.run``: gives the queued results, records the calls."""

    def __init__(self) -> None:
        self.results: list[tuple[int, bytes] | Exception] = []
        self.calls: list[tuple[list[str], bytes]] = []
        self.options: list[dict[str, Any]] = []
        self.on_call: Callable[[], None] = lambda: None

    def __call__(self, argv: list[str], *, input: bytes, **options: Any) -> Any:
        self.calls.append((argv, input))
        self.options.append(options)
        self.on_call()
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return subprocess.CompletedProcess(argv, result[0], stdout=result[1], stderr=b"noise")


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch) -> FakeRun:
    fake = FakeRun()
    monkeypatch.setattr(mod.subprocess, "run", fake)
    # The module attribute only: pypdf calls shutil.which too.
    monkeypatch.setattr(mod, "shutil", SimpleNamespace(which=lambda name, path: f"/usr/bin/{name}"))
    monkeypatch.setattr(mod, "_now", lambda: 100.0)
    return fake


@pytest.fixture
def provider(run: FakeRun) -> TesseractOcrProvider:
    return TesseractOcrProvider(timeout=60.0, max_bytes=5000)


def test_identity(provider: TesseractOcrProvider) -> None:
    assert provider.name == "tesseract"
    assert provider.destination is None


@pytest.mark.parametrize("missing", ["prlimit", "tesseract", "pdftoppm"])
def test_missing_program_is_a_config_error(monkeypatch: pytest.MonkeyPatch, missing: str) -> None:
    seen: list[str] = []

    def which(name: str, path: str) -> str | None:
        seen.append(path)
        return None if name == missing else f"/usr/bin/{name}"

    monkeypatch.setattr(mod, "shutil", SimpleNamespace(which=which))
    with pytest.raises(OcrConfigError) as exc:
        TesseractOcrProvider(timeout=1.0, max_bytes=1)
    assert str(exc.value) == f"{missing} is not installed"
    assert set(seen) == {"/usr/bin:/bin"}


@pytest.mark.parametrize("media_type", ["image/png", "image/jpeg"])
def test_image(run: FakeRun, provider: TesseractOcrProvider, media_type: str) -> None:
    run.results = [(0, "  Zażółć gęślą\n\n".encode())]
    assert provider.ocr_image(b"img", media_type) == "Zażółć gęślą"
    assert run.calls == [(READ, b"img")]
    assert run.options == [
        {
            "capture_output": True,
            "timeout": 60.0,
            "env": {"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8", "OMP_THREAD_LIMIT": "1"},
            "check": False,
        }
    ]


def test_bad_utf8_is_replaced(run: FakeRun, provider: TesseractOcrProvider) -> None:
    run.results = [(0, b"a\xffb")]
    assert provider.ocr_image(b"img", "image/png") == "a\ufffdb"


def test_pdf_reads_page_by_page(run: FakeRun, provider: TesseractOcrProvider) -> None:
    run.results = [(0, b"P1"), (0, b"one\n"), (0, b"P2"), (0, b" \n"), (0, b"P3"), (0, b"three")]
    data = _pdf(3)
    assert provider.ocr_pdf(data) == "one\n\nthree"
    read = [*READ, "--dpi", "300"]
    assert run.calls == [
        (_render(1), data),
        (read, b"P1"),
        (_render(2), data),
        (read, b"P2"),
        (_render(3), data),
        (read, b"P3"),
    ]


def test_blank_scan_is_an_error(run: FakeRun, provider: TesseractOcrProvider) -> None:
    run.results = [(0, b" \n\x0c")]
    with pytest.raises(OcrProviderError) as exc:
        provider.ocr_image(b"img", "image/png")
    assert str(exc.value) == "OCR returned no text"


def test_corrupt_image(run: FakeRun, provider: TesseractOcrProvider) -> None:
    run.results = [(1, MARKER.encode())]
    with pytest.raises(OcrInputError) as exc:
        provider.ocr_image(MARKER.encode(), "image/png")
    assert str(exc.value) == "image cannot be read"


@pytest.mark.parametrize("result", [(1, b"half"), (0, b"")])
def test_page_that_does_not_render(
    run: FakeRun, provider: TesseractOcrProvider, result: tuple[int, bytes]
) -> None:
    run.results = [result]
    with pytest.raises(OcrInputError) as exc:
        provider.ocr_pdf(_pdf(1))
    assert str(exc.value) == "pdf page cannot be rendered"
    assert len(run.calls) == 1


def test_corrupt_pdf_starts_no_program(run: FakeRun, provider: TesseractOcrProvider) -> None:
    with pytest.raises(OcrInputError) as exc:
        provider.ocr_pdf(b"not a pdf")
    assert str(exc.value) == "pdf cannot be read"
    assert run.calls == []


def test_pdf_is_opened_in_lenient_mode(
    run: FakeRun, provider: TesseractOcrProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[object] = []

    class Reader:
        pages = ()

        def __init__(self, stream: BytesIO, *, strict: object) -> None:
            seen.extend([stream.read(), strict])

    monkeypatch.setattr(mod, "PdfReader", Reader)
    with pytest.raises(OcrProviderError, match=r"^OCR returned no text$"):
        provider.ocr_pdf(b"data")
    assert seen == [b"data", False]


def test_unsupported_media_type(run: FakeRun, provider: TesseractOcrProvider) -> None:
    with pytest.raises(OcrInputError) as exc:
        provider.ocr_image(b"x", "image/gif")
    assert str(exc.value) == "unsupported media type"
    assert run.calls == []


def test_input_size(run: FakeRun, provider: TesseractOcrProvider) -> None:
    for call in (provider.ocr_pdf, lambda data: provider.ocr_image(data, "image/png")):
        with pytest.raises(OcrInputError) as exc:
            call(b"")
        assert str(exc.value) == "empty input"
        with pytest.raises(OcrInputError) as exc:
            call(b"x" * 5001)
        assert str(exc.value) == "input too large"
    assert run.calls == []
    run.results = [(0, b"ok")]
    assert provider.ocr_image(b"x" * 5000, "image/png") == "ok"


def test_program_timeout_hides_the_partial_output(
    run: FakeRun, provider: TesseractOcrProvider
) -> None:
    run.results = [subprocess.TimeoutExpired("tesseract", 1, output=MARKER.encode())]
    with pytest.raises(OcrProviderError) as exc:
        provider.ocr_image(b"img", "image/png")
    assert str(exc.value) == "ocr timeout"
    assert exc.value.__cause__ is None
    assert exc.value.__suppress_context__ is True


def test_one_deadline_for_the_whole_pdf(
    run: FakeRun, provider: TesseractOcrProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [100.0]

    def tick() -> None:
        clock[0] += 20.0

    monkeypatch.setattr(mod, "_now", lambda: clock[0])
    run.on_call = tick
    run.results = [(0, b"P1"), (0, b"one"), (0, b"P2"), (0, b"two")]
    with pytest.raises(OcrProviderError) as exc:
        provider.ocr_pdf(_pdf(2))
    assert str(exc.value) == "ocr timeout"
    # The fourth call would start with exactly 0 s left, so it does not start.
    assert [options["timeout"] for options in run.options] == [60.0, 40.0, 20.0]


def test_program_that_does_not_start(run: FakeRun, provider: TesseractOcrProvider) -> None:
    run.results = [PermissionError(MARKER)]
    with pytest.raises(OcrProviderError) as exc:
        provider.ocr_image(b"img", "image/png")
    assert str(exc.value) == "ocr tool failed to start: PermissionError"


def test_program_starts_with_the_last_second(run: FakeRun) -> None:
    run.results = [(0, b"ok")]
    provider = TesseractOcrProvider(timeout=0.5, max_bytes=10)
    assert provider.ocr_image(b"img", "image/png") == "ok"
    assert run.options[0]["timeout"] == 0.5

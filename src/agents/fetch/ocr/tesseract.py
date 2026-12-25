"""Local Tesseract OCR adapter: nothing leaves this host.

No logging here: content must not leak. The input is untrusted, so each tool runs as
its own process, with an address-space limit and one deadline for the whole document.
"""

import shutil
import subprocess  # nosec B404
import time
from io import BytesIO

from pypdf import PdfReader

from agents.fetch.ocr.errors import OcrConfigError, OcrInputError, OcrProviderError

_now = time.monotonic
_IMAGE_TYPES = frozenset({"image/png", "image/jpeg"})
_LANGUAGE = "pol"
# Long side of a rendered PDF page in pixels: A4 at 300 dpi, the resolution Tesseract
# is trained for. A fixed size keeps a huge page from filling the memory.
_PAGE_PIXELS = 3508
_PAGE_DPI = 300
# Bytes of address space per tool. The worker container has 640 MiB for two tasks, so a
# decompression bomb must stop its own tool, not the worker.
_MEMORY_LIMIT = 512 * 1024 * 1024
# One OpenMP thread: more threads are slower on the single CPU of the worker.
_ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8", "OMP_THREAD_LIMIT": "1"}


def _tool(name: str) -> str:
    path = shutil.which(name, path=_ENV["PATH"])
    if path is None:
        raise OcrConfigError(f"{name} is not installed")
    return path


def _page_count(data: bytes) -> int:
    try:
        return len(PdfReader(BytesIO(data), strict=False).pages)
    except Exception as exc:
        raise OcrInputError("pdf cannot be read") from exc


class TesseractOcrProvider:
    name = "tesseract"
    destination = None

    def __init__(self, *, timeout: float, max_bytes: int) -> None:
        self._limit = [_tool("prlimit"), f"--as={_MEMORY_LIMIT}", "--"]
        self._tesseract = _tool("tesseract")
        self._pdftoppm = _tool("pdftoppm")
        self._timeout = timeout
        self._max_bytes = max_bytes

    def ocr_pdf(self, data: bytes) -> str:
        self._check(data)
        deadline = _now() + self._timeout
        texts: list[str] = []
        # One page at a time: a rendered page is about 9 MB.
        for page in range(1, _page_count(data) + 1):
            image = self._render(data, page, deadline)
            texts.append(self._read(image, deadline, "--dpi", str(_PAGE_DPI)))
        return self._join(texts)

    def ocr_image(self, data: bytes, media_type: str) -> str:
        if media_type not in _IMAGE_TYPES:
            raise OcrInputError("unsupported media type")
        self._check(data)
        return self._join([self._read(data, _now() + self._timeout)])

    def _check(self, data: bytes) -> None:
        if not data:
            raise OcrInputError("empty input")
        if len(data) > self._max_bytes:
            raise OcrInputError("input too large")

    @staticmethod
    def _join(texts: list[str]) -> str:
        found = [text for text in texts if text]
        if not found:
            raise OcrProviderError("OCR returned no text")
        return "\n\n".join(found)

    def _render(self, data: bytes, page: int, deadline: float) -> bytes:
        size = str(_PAGE_PIXELS)
        argv = [self._pdftoppm, "-gray", "-scale-to", size, "-f", str(page), "-l", str(page), "-"]
        image = self._run(argv, data, deadline, "pdf page cannot be rendered")
        if not image:
            raise OcrInputError("pdf page cannot be rendered")
        return image

    def _read(self, image: bytes, deadline: float, *options: str) -> str:
        argv = [self._tesseract, "stdin", "stdout", "-l", _LANGUAGE, *options]
        output = self._run(argv, image, deadline, "image cannot be read")
        return output.decode("utf-8", errors="replace").strip()

    def _run(self, argv: list[str], data: bytes, deadline: float, failure: str) -> bytes:
        remaining = deadline - _now()
        if remaining <= 0:
            raise OcrProviderError("ocr timeout")
        try:
            # Fixed programs and options, no shell; the document goes in on stdin only.
            result = subprocess.run(  # noqa: S603  # nosec B603
                [*self._limit, *argv],
                input=data,
                capture_output=True,
                timeout=remaining,
                env=_ENV,
                check=False,
            )
        except subprocess.TimeoutExpired:
            # "from None": the exception holds the partial output.
            raise OcrProviderError("ocr timeout") from None
        except OSError as exc:
            raise OcrProviderError(f"ocr tool failed to start: {type(exc).__name__}") from exc
        if result.returncode != 0:
            raise OcrInputError(failure)
        return result.stdout

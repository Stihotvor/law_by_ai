"""Plain text and HTML parsers.

Undecodable legacy text falls back to cp1250 (Polish); because cp1250 accepts
almost any bytes, binary data is rejected by the NUL check instead.
The size cap counts characters before whitespace normalisation.
"""

import re
from typing import ClassVar

from agents.fetch.formats._acts import ActTextExtractor
from agents.fetch.formats.base import FORMATS
from agents.fetch.shared import check_size, clean_text, decode, normalise

_BLANKS_RE = re.compile(r"\n{3,}")
_HSPACE_RE = re.compile(r"[^\S\n]+")


def _read_page(text: str, *, hide_footnotes: bool) -> ActTextExtractor:
    extractor = ActTextExtractor(hide_footnotes=hide_footnotes)
    extractor.feed(text)
    extractor.close()
    return extractor


def finish_ocr_text(text: str) -> str:
    """Cap and clean text from the OCR provider (untrusted) like any parser output."""
    check_size(len(text))
    text = clean_text(text.replace("\x00", "")).replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(_HSPACE_RE.sub(" ", line).rstrip() for line in text.split("\n"))
    return _BLANKS_RE.sub("\n\n", text).strip()


@FORMATS.register("text")
class PlainTextParser:
    suffixes: ClassVar[tuple[str, ...]] = (".txt",)
    mime_types: ClassVar[tuple[str, ...]] = ("text/plain",)

    def parse(self, data: bytes, *, charset: str | None = None) -> str:
        text = decode(data, charset, sniff_meta=False)
        check_size(len(text))
        return text.replace("\r\n", "\n").replace("\r", "\n")


@FORMATS.register("html")
class HtmlParser:
    suffixes: ClassVar[tuple[str, ...]] = (".html", ".htm")
    mime_types: ClassVar[tuple[str, ...]] = ("text/html", "application/xhtml+xml")

    def parse(self, data: bytes, *, charset: str | None = None) -> str:
        text = decode(data, charset, sniff_meta=True)
        # Footnote copies are left out only when the page lists the footnotes.
        extractor = _read_page(text, hide_footnotes="gloss-section" in text)
        if extractor.hidden_open:
            extractor = _read_page(text, hide_footnotes=False)
        return normalise("".join(extractor.pieces).replace("\r", "\n"))

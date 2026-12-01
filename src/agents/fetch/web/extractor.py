"""Extract a title and clean text from a fetched web page."""

import re

from agents.fetch.shared import TextExtractor, decode, normalise

_SKIP = ("nav", "header", "footer", "aside")
_SPACE_RE = re.compile(r"\s+")


def _parse(text: str, skip_tags: tuple[str, ...]) -> TextExtractor:
    extractor = TextExtractor(skip_tags=skip_tags)
    extractor.feed(text)
    extractor.close()
    return extractor


def extract(data: bytes, charset: str | None) -> tuple[str, str]:
    """Return ``(title, text)``; the title is ``""`` when the page has none."""
    text = decode(data, charset, sniff_meta=True)
    extractor = _parse(text, _SKIP)
    if extractor.skip_open:
        # An unclosed <nav> or similar would hide the rest of the page: keep the text.
        extractor = _parse(text, ())
    title = _SPACE_RE.sub(" ", extractor.title).strip()
    return title, normalise("".join(extractor.pieces).replace("\r", "\n"))

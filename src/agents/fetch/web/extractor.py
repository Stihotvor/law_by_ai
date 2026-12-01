"""Extract a title and clean text from a fetched web page."""

import re

from agents.fetch.shared import TextExtractor, decode, normalise

_SKIP = ("nav", "header", "footer", "aside")
_SPACE_RE = re.compile(r"\s+")


def extract(data: bytes, charset: str | None) -> tuple[str, str]:
    """Return ``(title, text)``; the title is ``""`` when the page has none."""
    extractor = TextExtractor(skip_tags=_SKIP)
    extractor.feed(decode(data, charset, sniff_meta=True))
    extractor.close()
    title = _SPACE_RE.sub(" ", extractor.title).strip()
    return title, normalise("".join(extractor.pieces).replace("\r", "\n"))

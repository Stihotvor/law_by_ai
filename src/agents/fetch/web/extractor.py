"""Extract a title and clean text from a fetched web page."""

import re

from agents.fetch.shared import TextExtractor, decode, normalise

_SKIP = ("nav", "header", "footer", "aside")
_SPACE_RE = re.compile(r"\s+")


def _parse(text: str, skip_tags: tuple[str, ...], default_skip: bool) -> TextExtractor:
    extractor = TextExtractor(skip_tags=skip_tags, default_skip=default_skip)
    extractor.feed(text)
    extractor.close()
    return extractor


def _extract_text(text: str) -> TextExtractor:
    """Parse with all skip tags; an unclosed one would hide the rest of the page.

    Then retry with the default skip tags only and finally with none, so the
    text after an unclosed ``<nav>`` or ``<template>`` is kept.
    """
    extractor = _parse(text, _SKIP, True)
    if extractor.skip_open:
        extractor = _parse(text, (), True)
    if extractor.skip_open:
        extractor = _parse(text, (), False)
    return extractor


def extract(data: bytes, charset: str | None) -> tuple[str, str]:
    """Return ``(title, text)``; the title is ``""`` when the page has none."""
    extractor = _extract_text(decode(data, charset, sniff_meta=True))
    title = _SPACE_RE.sub(" ", extractor.title).strip()
    return title, normalise("".join(extractor.pieces).replace("\r", "\n"))

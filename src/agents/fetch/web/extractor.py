"""Extract a title and clean text from a fetched web page."""

import re

from agents.fetch.shared import TextExtractor, decode, normalise

_SKIP = ("nav", "header", "footer", "aside")
_SPACE_RE = re.compile(r"\s+")


def _parse(text: str, ignore: frozenset[int]) -> TextExtractor:
    extractor = TextExtractor(skip_tags=_SKIP, ignore_openers=ignore)
    extractor.feed(text)
    extractor.close()
    return extractor


def _extract_text(text: str) -> TextExtractor:
    """Parse once; if a skip tag was never closed, parse again ignoring only those openers.

    Closed ``<nav>``, ``<header>`` and the like stay skipped, while the text after an
    unclosed ``<nav>`` or ``<template>`` is kept.
    """
    extractor = _parse(text, frozenset())
    if extractor.skip_open:
        extractor = _parse(text, extractor.unclosed)
    return extractor


def extract(data: bytes, charset: str | None) -> tuple[str, str]:
    """Return ``(title, text)``; the title is ``""`` when the page has none."""
    extractor = _extract_text(decode(data, charset, sniff_meta=True))
    title = _SPACE_RE.sub(" ", extractor.title).strip()
    return title, normalise("".join(extractor.pieces).replace("\r", "\n"))

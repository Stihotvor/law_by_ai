"""Extract a title and clean text from a fetched web page."""

import re

from agents.fetch.shared import TextExtractor, decode, normalise

_SKIP = ("nav", "header", "footer", "aside")
_PASSES = 4
_SPACE_RE = re.compile(r"\s+")


def _parse(text: str, ignore: frozenset[int]) -> TextExtractor:
    extractor = TextExtractor(skip_tags=_SKIP, ignore_openers=ignore)
    extractor.feed(text)
    extractor.close()
    return extractor


def _extract_text(text: str) -> TextExtractor:
    """Parse; while a skip tag is unclosed, parse again ignoring only those openers.

    Closed ``<nav>``, ``<header>`` and the like stay skipped, while the text after an
    unclosed ``<nav>`` or ``<template>`` is kept. An unclosed ``<script>`` or
    ``<style>`` hides only the text up to the next tag. The number of passes is
    bounded, so a page of many unclosed tags costs a few parses at most.
    """
    ignore: frozenset[int] = frozenset()
    extractor = _parse(text, ignore)
    for _ in range(_PASSES - 1):
        if not extractor.skip_open:
            break
        ignore |= extractor.unclosed
        extractor = _parse(text, ignore)
    return extractor


def extract(data: bytes, charset: str | None) -> tuple[str, str]:
    """Return ``(title, text)``; the title is ``""`` when the page has none."""
    extractor = _extract_text(decode(data, charset, sniff_meta=True))
    title = _SPACE_RE.sub(" ", extractor.title).strip()
    return title, normalise("".join(extractor.pieces).replace("\r", "\n"))

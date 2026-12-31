"""Helpers shared by the fetch sources and the format parsers.

``Throttle`` spaces outbound requests, ``decode`` turns bytes into clean text
and ``TextExtractor`` turns HTML into text. Undecodable legacy text falls back
to cp1250 (Polish); because cp1250 accepts almost any bytes, binary data is
rejected by the NUL check instead.
"""

import codecs
import re
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable
from html.parser import HTMLParser
from typing import Any

from agents.fetch.errors import FetchTransportError
from agents.fetch.text_limits import BinaryContentError, check_size

_MAX_INTERVAL = 60.0
_META_RE = re.compile(rb'<meta\b[^>]*?charset\s*=\s*["\']?([A-Za-z0-9._:-]+)', re.I)
_SNIFF_BYTES = 2048
_BLOCK_TAGS = frozenset(
    {
        *("p", "div", "br", "li", "ul", "ol", "tr", "table", "section", "article"),
        *("header", "footer", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "hr"),
    }
)
_SKIP_TAGS = frozenset({"script", "style", "noscript", "template", "svg"})
_RAW_TEXT_TAGS = frozenset({"script", "style"})
_TITLE_MAX = 1024
_HSPACE_RE = re.compile(r"[^\S\n]+")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


class Throttle:
    """Sleep so that at least ``min_interval()`` seconds pass between calls.

    The first ``wait`` never sleeps. The interval callable is read on every
    call, so a settings change takes effect at once.
    """

    def __init__(
        self,
        min_interval: Callable[[], float],
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._min_interval = min_interval
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._last: float | None = None

    def wait(self, deadline: float | None = None) -> None:
        """Sleep out the gap; ``deadline`` is an absolute time on the throttle clock.

        Raises ``FetchTransportError("total timeout")`` before sleeping when the
        sleep would end after ``deadline``.
        """
        if not self._acquire(deadline):
            raise FetchTransportError("total timeout")
        try:
            self._space(deadline)
        finally:
            self._lock.release()

    def _acquire(self, deadline: float | None) -> bool:
        if deadline is None:
            return self._lock.acquire()
        return self._lock.acquire(timeout=max(0.0, deadline - self._clock()))

    def _space(self, deadline: float | None) -> None:
        if self._last is not None:
            gap = min(_MAX_INTERVAL, max(0.0, self._min_interval()))
            remaining = self._last + gap - self._clock()
            if remaining > 0:
                if deadline is not None and self._clock() + remaining > deadline:
                    raise FetchTransportError("total timeout")
                self._sleep(remaining)
        self._last = self._clock()


def clean_text(text: str) -> str:
    if "\x00" in text:
        raise BinaryContentError("data contains NUL characters")
    return _CONTROL_RE.sub(" ", text)


def _try_decode(data: bytes, charset: str | None) -> str | None:
    if charset is None:
        return None
    try:
        codecs.lookup(charset)
        return data.decode(charset)
    except (LookupError, UnicodeDecodeError):
        return None


def _bom_charset(data: bytes) -> str | None:
    if data.startswith(codecs.BOM_UTF8):
        return "utf-8-sig"
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16"
    return None


def _meta_charset(data: bytes) -> str | None:
    match = _META_RE.search(data[:_SNIFF_BYTES])
    return match.group(1).decode("ascii") if match else None


def decode(data: bytes, charset: str | None, sniff_meta: bool) -> str:
    return clean_text(_decode_raw(data, charset, sniff_meta))


def _decode_raw(data: bytes, charset: str | None, sniff_meta: bool) -> str:
    candidates = [_bom_charset(data), charset]
    if sniff_meta:
        candidates.append(_meta_charset(data))
    candidates.append("utf-8")
    for candidate in candidates:
        text = _try_decode(data, candidate)
        if text is not None:
            return text
    return data.decode("cp1250", errors="replace")


class TextExtractor(HTMLParser):
    """Collect visible text into ``pieces``; ``title`` holds the first ``<title>`` text.

    A title ends at ``</title>``, at the first block start tag, at ``<body>`` or at
    ``</head>``, and is cut to 1 KiB of characters, so a missing ``</title>`` cannot
    swallow the page. A ``<title>`` inside a skipped subtree (svg) is ignored.
    ``skip_open`` is true when a skipped tag was never closed; ``unclosed`` holds the
    occurrence numbers of those openers, which a later pass may pass as
    ``ignore_openers`` to treat them as plain tags while closed ones stay skipped.
    An ignored ``<script>`` or ``<style>`` is not read as raw text up to the end of
    the page: only the text up to the next tag is hidden.
    """

    def __init__(
        self,
        skip_tags: Iterable[str] = (),
        *,
        ignore_openers: frozenset[int] = frozenset(),
    ) -> None:
        super().__init__(convert_charrefs=True)
        self.pieces: list[str] = []
        self.title = ""
        self._skip: frozenset[str] = _SKIP_TAGS | frozenset(skip_tags)
        self._ignore = ignore_openers
        self._opened = 0  # skip start tags seen so far
        self._open: list[tuple[str, int]] = []  # unclosed skip openers
        self._open_count: Counter[str] = Counter()  # spares a scan for an unmatched end tag
        self._no_cdata = False  # an ignored script/style must not start raw-text mode
        self._gap = False  # hide text up to the next tag
        self._size = 0
        self._title_state = 0  # 0 not seen, 1 inside, 2 done

    def set_cdata_mode(self, elem: str, *args: Any, **kwargs: Any) -> None:
        # Newer Pythons read <title> as raw text up to </title>; a missing end tag
        # would then turn the whole page into title text. Parse it as markup instead.
        name = elem.lower()
        if self._no_cdata and name in _RAW_TEXT_TAGS:
            self._no_cdata = False
        elif name != "title":
            super().set_cdata_mode(elem, *args, **kwargs)  # type: ignore[misc]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._gap = False
        if tag == "title" and self._title_state == 0 and not self._open:
            self._title_state = 1
        elif tag in _BLOCK_TAGS or tag == "body":
            self._end_title()
        if tag in self._skip:
            index = self._opened
            self._opened += 1
            if index not in self._ignore:
                self._open.append((tag, index))
                self._open_count[tag] += 1
                return
            if tag in _RAW_TEXT_TAGS:
                self._no_cdata = self._gap = True
        if tag in _BLOCK_TAGS:
            self._newline()

    def _newline(self) -> None:
        if self.pieces and self.pieces[-1] == "\n":
            return
        self._size += 1
        check_size(self._size)
        self.pieces.append("\n")

    def _end_title(self) -> None:
        if self._title_state == 1:
            self._title_state = 2
            self.title = self.title.strip()

    @property
    def skip_open(self) -> bool:
        return bool(self._open)

    @property
    def unclosed(self) -> frozenset[int]:
        return frozenset(index for _, index in self._open)

    def _close(self, tag: str) -> bool:
        """Close the innermost open ``tag`` and what it still contains."""
        if not self._open_count[tag]:
            return False
        while True:  # the count says that the tag is in the stack
            name = self._open.pop()[0]
            self._open_count[name] -= 1
            if name == tag:
                return True

    def handle_endtag(self, tag: str) -> None:
        self._gap = False
        if tag in ("title", "head"):
            self._end_title()
        if tag in self._skip and self._close(tag):
            return
        if tag in _BLOCK_TAGS:
            self._newline()

    def handle_data(self, data: str) -> None:
        if self._title_state == 1:
            self.title = (self.title + data)[:_TITLE_MAX]
        if not self._open and not self._gap:
            self._size += len(data)
            check_size(self._size)
            self.pieces.append(data)


def normalise(text: str) -> str:
    """Collapse horizontal whitespace and drop blank lines."""
    lines = (_HSPACE_RE.sub(" ", line).strip() for line in text.split("\n"))
    return "\n".join(line for line in lines if line)

"""Text size limit and the errors shared by the format parsers and the web fetcher.

Kept outside the ``formats`` package so ``shared`` can use it without loading
the parsers (which import ``shared``).
"""

from agents.fetch.errors import FetchError

MAX_TEXT_CHARS = 5_000_000


class FormatError(FetchError):
    """Base class for format errors."""


class BinaryContentError(FormatError):
    """The data decodes to text containing NUL, so it is binary."""


class TextLimitError(FormatError):
    """A text or structural limit (size, pages, entries, ratio, depth) was exceeded."""


def check_size(size: int) -> None:
    if size > MAX_TEXT_CHARS:
        raise TextLimitError(f"text exceeds {MAX_TEXT_CHARS} characters")

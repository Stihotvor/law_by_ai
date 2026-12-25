"""Hashes of a document text.

Pure: no I/O, no settings. ``content_hash`` shows if a fetched text changed: two texts
get one hash when they differ only in whitespace (spaces, line breaks, blank lines) or in
the Unicode form of a letter. ``text_digest`` names one exact text.
"""

import hashlib
import re
from unicodedata import normalize

_WORD = re.compile(r"\S+")


def content_hash(text: str) -> str:
    """Return the SHA-256 (64 hex digits) of the words of *text* in NFC, one space apart.

    The words go to the hash one at a time, so a text of 5,000,000 characters is not copied.
    """
    digest = hashlib.sha256()
    for word in _WORD.finditer(text):
        digest.update(normalize("NFC", word.group()).encode("utf-8", "surrogatepass"))
        digest.update(b" ")
    return digest.hexdigest()


def text_digest(text: str) -> str:
    """Return the SHA-256 (64 hex digits) of the exact *text*, layout included.

    The database function ``approve_document`` computes the same value from the stored text.
    """
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()

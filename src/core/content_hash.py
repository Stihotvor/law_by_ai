"""Hash of a document text, used to see if a fetched text changed.

Pure: no I/O, no settings. Two texts get one hash when they differ only in
whitespace (spaces, line breaks, blank lines) or in the Unicode form of a letter.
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

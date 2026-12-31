"""Normalize a source URL so that equal URLs get one form.

Pure: no I/O, no settings. Used by the rejection check at write and lookup.
Invalid input (no scheme, no host, or a ``ValueError`` from ``urlsplit`` or
``.port``) comes back trimmed and otherwise unchanged. The function never
raises. The output is never longer than the trimmed input.
"""

import re
from urllib.parse import SplitResult, urlsplit

# Longest source URL in characters. It must match the column legal_document.source_url.
MAX_SOURCE_URL_CHARS = 1024
WEB_SOURCE = "web"  # legal_document.source of a fetched web page
UPLOAD_SOURCE = "upload"  # legal_document.source of an uploaded file
# The only form an uploaded file has for an address: the SHA-256 of its bytes. No link.
_UPLOAD_URL = re.compile(r"upload://file/[0-9a-f]{64}")
UPLOAD_NOTE = "Source: uploaded file (no public link)"
_DEFAULT_PORTS: dict[str, int] = {"http": 80, "https": 443}
_TRACKING_KEYS: frozenset[str] = frozenset({"fbclid", "gclid", "mc_cid", "mc_eid"})
_PERCENT_TRIPLET = re.compile(r"%[0-9a-fA-F]{2}")
# ASCII-only lower-casing: str.lower() can lengthen text ("İ" becomes two characters).
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def _upper_percent(text: str) -> str:
    return _PERCENT_TRIPLET.sub(lambda m: m.group(0).upper(), text)


def _is_tracking(segment: str) -> bool:
    key = segment.partition("=")[0]
    return key.startswith("utm_") or key in _TRACKING_KEYS


def _normalize_query(query: str) -> str:
    segments = [s for s in _upper_percent(query).split("&") if not _is_tracking(s)]
    return "&".join(sorted(segments)) if query else ""


def _normalize_netloc(parts: SplitResult, port: int | None) -> str:
    userinfo, at, hostport = parts.netloc.rpartition("@")
    hostport = hostport.translate(_ASCII_LOWER)
    if port is not None and port == _DEFAULT_PORTS.get(parts.scheme):
        hostport = hostport.rpartition(":")[0]
    return userinfo + at + hostport


def _strip_trailing(path: str) -> str:
    """Drop trailing slashes and whitespace in one linear pass (no regex, no backtracking)."""
    end = len(path)
    while end > 0 and (path[end - 1] == "/" or path[end - 1].isspace()):
        end -= 1
    return path[:end]


def _normalize_valid(parts: SplitResult, port: int | None) -> str:
    query = _normalize_query(parts.query)
    # Whitespace before a retained query is part of the path; with no query it is trailing.
    path = parts.path.rstrip("/") if query else _strip_trailing(parts.path)
    scheme = parts.scheme.translate(_ASCII_LOWER)
    result = f"{scheme}://{_normalize_netloc(parts, port)}{_upper_percent(path)}"
    return f"{result}?{query}" if query else result


def _normalize_once(url: str) -> str:
    """One pass: the normalized form of ``url``, or the trimmed input if invalid."""
    trimmed = url.strip()
    try:
        parts = urlsplit(trimmed)
        port = parts.port
        host = parts.hostname
    except ValueError:
        return trimmed
    if not parts.scheme or not host:
        return trimmed
    return _normalize_valid(parts, port)


def upload_url(digest: str) -> str:
    """The source URL of an uploaded file with the SHA-256 *digest*."""
    return f"upload://file/{digest}"


def is_upload_url(url: str) -> bool:
    return _UPLOAD_URL.fullmatch(url) is not None


def normalize_source_url(url: str) -> str:
    """Return the normalized form of ``url``, or the trimmed input if invalid."""
    cur = url.strip()
    # Dropping a slash, fragment or tracking key can expose more to drop. Each pass never
    # lengthens the string and a changing pass shortens it, so len(cur) + 1 passes always converge.
    for _ in range(len(cur) + 1):
        nxt = _normalize_once(cur)
        if nxt == cur:
            break
        cur = nxt
    return cur

"""The one form of a web address that the fetcher accepts."""

import httpx

from core.source_url import MAX_SOURCE_URL_CHARS


def canonical_web_url(url: str) -> str | None:
    """Return the ASCII form of *url* without its fragment, or ``None`` when it is refused.

    Accepted: ``https`` on port 443, a host, no user name or password, and at most
    ``MAX_SOURCE_URL_CHARS`` characters. This is a check of the text only; the address
    of the host is checked at connect time (``transport.PinnedBackend``).
    """
    try:
        parsed = httpx.URL(url)
        refused = (
            parsed.scheme != "https"
            or not parsed.host
            or bool(parsed.userinfo)
            or parsed.port not in (None, 443)
        )
        if refused:
            return None
        canonical = str(parsed.copy_with(fragment=None))
    except (httpx.InvalidURL, UnicodeError):
        return None
    return canonical if len(canonical) <= MAX_SOURCE_URL_CHARS else None

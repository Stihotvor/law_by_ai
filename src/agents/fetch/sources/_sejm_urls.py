"""Known public URL forms of a Polish act, mapped to its ELI id (``DU/2024/1``).

Pure text rules: no request is sent, and the URL itself is never fetched. The caller
builds the canonical URL from the id. Accepted forms:

- ``api.sejm.gov.pl/eli/acts/DU/2024/1``, also with ``/text.html`` or ``/text.pdf``
- ``eli.gov.pl/api/acts/DU/2024/1``, with the same endings
- ``eli.gov.pl/eli/DU/2024/1``, also with ``/ogl`` and a language and format after it
- ``isap.sejm.gov.pl/isap.nsf/DocDetails.xsp?id=WDU20240000001``

URLs of a consolidated text (``/tj``, ``/uj``) are refused: the source fetches the
published text, so the admin would get another text than the one in the URL.
"""

import re
from urllib.parse import SplitResult, parse_qs, urlsplit

from agents.fetch.errors import InvalidReferenceError

# Longest URL we look at: known forms are far shorter, and it keeps the regexes cheap.
_MAX_URL = 500
_DEFAULT_PORTS = {"http": 80, "https": 443}
_ACT = r"(?P<publisher>[A-Z]{2,10})/(?P<year>[0-9]{4})/(?P<position>[0-9]{1,6})"
_ACT_FILE = rf"{_ACT}(?:/text\.(?:html|pdf))?/?"
_PATHS = {
    "api.sejm.gov.pl": re.compile(rf"/eli/acts/{_ACT_FILE}"),
    "eli.gov.pl": re.compile(
        rf"/(?:api/acts/{_ACT_FILE}|eli/{_ACT.replace('?P<', '?P<e_')}"
        r"(?:/ogl(?:/[a-z]{3}(?:/(?:html|pdf))?)?)?/?)"
    ),
}
_ISAP_HOST = "isap.sejm.gov.pl"
_ISAP_PATH = "/isap.nsf/DocDetails.xsp"
# W + publisher + year + 3-digit issue number (000 since 2012) + 4-digit position.
_ISAP_ID = re.compile(r"W(?P<publisher>DU|MP)(?P<year>[0-9]{4})[0-9]{3}(?P<position>[0-9]{4})")


def _split(url: str) -> SplitResult:
    if len(url) > _MAX_URL or "\\" in url or not url.isascii() or not url.isprintable():
        raise InvalidReferenceError("unsafe URL")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise InvalidReferenceError("unsafe URL") from None
    if parts.scheme not in _DEFAULT_PORTS or "@" in parts.netloc:
        raise InvalidReferenceError("unsafe URL")
    if port not in (None, _DEFAULT_PORTS[parts.scheme]):
        raise InvalidReferenceError("unsafe URL")
    return parts


def _match(parts: SplitResult) -> dict[str, str]:
    """Return publisher, year and position; empty when no known form matches."""
    if parts.hostname == _ISAP_HOST and parts.path == _ISAP_PATH:
        ids = parse_qs(parts.query).get("id", [])
        found = _ISAP_ID.fullmatch(ids[0]) if len(ids) == 1 else None
    else:
        pattern = _PATHS.get(parts.hostname or "")
        found = pattern.fullmatch(parts.path) if pattern else None
    groups = found.groupdict() if found else {}
    return {key.removeprefix("e_"): value for key, value in groups.items() if value is not None}


def act_id_from_url(url: str) -> str:
    """Return the ELI id of a known act URL; raise InvalidReferenceError for any other URL.

    Leading zeros of the position are dropped, so all forms of one act give one id.
    """
    act = _match(_split(url))
    position = int(act.get("position", "0"))
    if position == 0:
        raise InvalidReferenceError("URL is not a known act address")
    return f"{act['publisher']}/{act['year']}/{position}"

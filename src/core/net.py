"""Network helpers shared by clients that send an API key."""

import ipaddress
from urllib.parse import SplitResult, urlsplit

import httpx

_ALLOWLIST = "MODEL_HOST_ALLOWLIST"


def is_loopback(host: str) -> bool:
    """True for ``localhost``, any 127.0.0.0/8 address and ``::1``."""
    if host == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv4Address):
        return address in ipaddress.IPv4Network("127.0.0.0/8")
    return address == ipaddress.IPv6Address("::1")


def require_https_for_key(url: str, api_key: str) -> None:
    """Refuse a non-empty key over plain http to a non-loopback host.

    The message never holds the URL.
    """
    parts = urlsplit(url)
    if api_key and parts.scheme == "http" and not is_loopback(parts.hostname or ""):
        raise ValueError("API key needs https for a non-loopback host")


def is_http_base_url(base_url: str) -> bool:
    """Require http(s), a hostname, a valid port, no credentials, query or fragment."""
    if "?" in base_url or "#" in base_url:
        return False
    try:
        parts = urlsplit(base_url)
    except ValueError:
        return False
    return (
        _has_valid_port(parts)
        and bool(parts.hostname)
        and parts.scheme in ("http", "https")
        and "@" not in parts.netloc
        and not parts.query
        and not parts.fragment
    )


def _has_valid_port(parts: SplitResult) -> bool:
    """True when the URL has no port or a numeric port in 0..65535."""
    try:
        _ = parts.port
    except ValueError:
        return False
    return True


def require_allowed_host(url: str, allowlist: str) -> None:
    """Refuse a URL whose host is not in ``allowlist`` (``MODEL_HOST_ALLOWLIST``).

    An empty ``allowlist`` allows every host. A list with a bad entry allows none.
    The host is read with ``httpx``, which also sends the request, so the checked host
    is the connected one. The message never holds the URL.
    """
    if not allowlist:
        return
    allowed = {_listed_host(entry.strip()) for entry in allowlist.split(",") if entry.strip()}
    if not allowed:
        raise ValueError(f"{_ALLOWLIST} has no host")
    if _url_host(url) not in allowed:
        raise ValueError(f"the host of the base URL is not in {_ALLOWLIST}")


def _listed_host(entry: str) -> str:
    """Return one list entry in the form of ``_url_host``; it must be a bare host."""
    bare = entry[1:-1] if entry.startswith("[") and entry.endswith("]") else entry
    try:
        return ipaddress.ip_address(bare).compressed
    except ValueError:
        pass
    if bare != entry or any(char in ":/@?#*%[]\\" or char.isspace() for char in entry):
        raise ValueError(f"{_ALLOWLIST} has an entry that is not a host name or IP address")
    return _url_host(f"http://{entry}")


def _url_host(url: str) -> str:
    """Return the host that ``httpx`` connects to: lower case, ASCII, short IP form."""
    try:
        host = httpx.URL(url).raw_host.decode("ascii").lower()
    except (httpx.InvalidURL, UnicodeError):
        host = ""
    if not host:
        # The httpx message can hold the host, so it is not chained or echoed.
        raise ValueError(f"{_ALLOWLIST}: a host cannot be read")
    try:
        return ipaddress.ip_address(host).compressed
    except ValueError:
        return host

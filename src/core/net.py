"""Network helpers shared by clients that send an API key."""

import ipaddress
from urllib.parse import SplitResult, urlsplit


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

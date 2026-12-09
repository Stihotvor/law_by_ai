"""Network helpers shared by clients that send an API key."""

import ipaddress
from urllib.parse import urlsplit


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

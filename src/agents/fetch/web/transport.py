"""httpx transport that connects only to a public address that it has just checked.

The host check before a request resolves the name once and the connection resolves it
again, so a DNS answer can change in between. A user types these URLs, so the check is
repeated here, at connect time, and the socket goes to the checked address. TLS still
checks the certificate against the host name. Every socket operation also ends at
``call_deadline``.
"""

from typing import Any

import httpcore
import httpx

from agents.fetch.errors import SourceConfigError
from agents.fetch.strategies._hosts import HTTPS_PORT, public_addresses
from core.http_deadline import DeadlineStream, clip


class PinnedBackend(httpcore.SyncBackend):
    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> httpcore.NetworkStream:
        if port != HTTPS_PORT:
            raise SourceConfigError("only port 443 is fetched")
        error: Exception = httpcore.ConnectError("no address")
        for address in public_addresses(host):
            try:
                stream = super().connect_tcp(
                    address, port, clip(timeout), local_address, socket_options
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                error = exc
                continue
            return DeadlineStream(stream)
        raise error


def pinned_transport() -> httpx.HTTPTransport:
    transport = httpx.HTTPTransport(trust_env=False)
    # httpx takes no network backend argument, so the pool is rebuilt with one.
    transport._pool = httpcore.ConnectionPool(  # pyright: ignore[reportPrivateUsage]
        ssl_context=httpx.create_ssl_context(trust_env=False),
        network_backend=PinnedBackend(),
    )
    return transport

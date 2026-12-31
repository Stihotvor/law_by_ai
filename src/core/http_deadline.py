"""httpx transport with one hard deadline per call, shared by the LLM and embedding clients.

httpx applies its timeout to each socket operation, so a server that sends one byte at a
time is not stopped. Here every socket operation gets only the time left before the
deadline of the call. No logging: a request can hold a key or document text.
"""

import ssl
import time
from contextvars import ContextVar

import httpcore
import httpx

# httpx applies its timeout per phase (connect, write, pool, each read).
HTTPX_PHASES = 4
_WRITE_SLICE = 4096
# Deadline of the call in progress in this thread, read by every socket operation.
call_deadline: ContextVar[float | None] = ContextVar("http_deadline", default=None)


def clip(timeout: float | None) -> float | None:
    """Shrink a socket timeout to the time left before the call deadline."""
    deadline = call_deadline.get()
    if deadline is None:
        return timeout
    left = deadline - time.monotonic()
    if left <= 0:
        raise httpcore.ReadTimeout("deadline passed")
    return left if timeout is None else min(timeout, left)


class DeadlineStream(httpcore.NetworkStream):
    """Socket stream whose reads and writes end at the call deadline.

    httpx applies its timeout to each socket read, so a server that sends the
    headers one byte at a time is not stopped. Here each read gets only the time left.
    """

    def __init__(self, stream: httpcore.NetworkStream) -> None:
        self._stream = stream

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        return self._stream.read(max_bytes, clip(timeout))

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        # httpcore reuses one timeout for every partial send, so a peer that reads
        # slowly could hold a large body past the deadline. Small slices re-clip often.
        for start in range(0, len(buffer), _WRITE_SLICE):
            self._stream.write(buffer[start : start + _WRITE_SLICE], clip(timeout))

    def close(self) -> None:
        self._stream.close()

    def start_tls(
        self, ssl_context: object, server_hostname: str | None = None, timeout: float | None = None
    ) -> httpcore.NetworkStream:
        stream = self._stream.start_tls(ssl_context, server_hostname, clip(timeout))  # type: ignore[arg-type]
        return DeadlineStream(stream)

    def get_extra_info(self, info: str) -> object:
        return self._stream.get_extra_info(info)


class _DeadlineBackend(httpcore.SyncBackend):
    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: object = None,
    ) -> httpcore.NetworkStream:
        stream = super().connect_tcp(host, port, clip(timeout), local_address, socket_options)  # type: ignore[arg-type]
        return DeadlineStream(stream)


def _ssl_context(ca_bundle: str) -> ssl.SSLContext:
    """Return the default context, plus the authorities in ``ca_bundle`` when it is set.

    Certificate and host name checks stay on. Raises ``ValueError`` for a file that cannot
    be read or holds no certificate. The message does not name the path.
    """
    context = httpx.create_ssl_context(trust_env=False)
    if not ca_bundle:
        return context
    error = "MODEL_CA_BUNDLE is not a readable PEM file with a certificate"
    try:
        # A file with only a revocation list loads without an error, so count in an
        # empty context: the default store may already hold the same certificate.
        only_bundle = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        only_bundle.load_verify_locations(cafile=ca_bundle)
        if not only_bundle.cert_store_stats()["x509"]:
            raise ValueError(error)
        context.load_verify_locations(cafile=ca_bundle)
    except OSError:  # includes ssl.SSLError
        raise ValueError(error) from None
    return context


def deadline_transport(ca_bundle: str = "") -> httpx.HTTPTransport:
    """Return a transport with the call deadline; ``ca_bundle`` adds trusted authorities."""
    context = _ssl_context(ca_bundle)
    transport = httpx.HTTPTransport(trust_env=False)
    # httpx takes no network backend argument, so the pool is rebuilt with one.
    transport._pool = httpcore.ConnectionPool(  # pyright: ignore[reportPrivateUsage]
        ssl_context=context,
        network_backend=_DeadlineBackend(),
    )
    return transport

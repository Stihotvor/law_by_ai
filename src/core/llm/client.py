"""OpenAI-compatible chat client. No logging here: key and content must not leak.

Errors are raised outside ``except`` blocks so they carry no cause or context
that could hold the request URL, the key or the messages.
"""

import json
import time
from types import TracebackType
from typing import Self, cast

import httpx

from config.settings import Settings
from core.http_deadline import HTTPX_PHASES
from core.http_deadline import call_deadline as _deadline
from core.http_deadline import deadline_transport as _deadline_transport
from core.llm.config import resolve
from core.llm.errors import LLMConfigError, LLMError, LLMTimeoutError

__all__ = ["LLMClient"]

_MAX_RESPONSE_BYTES = 1024 * 1024
_now = time.monotonic


def _check_deadline(deadline: float) -> None:
    if _now() > deadline:
        raise LLMTimeoutError("LLM request timed out")


def _read_capped(response: httpx.Response, deadline: float) -> bytes:
    chunks: list[bytes] = []
    total = 0
    stream = response.iter_bytes()
    while True:
        _check_deadline(deadline)
        chunk = next(stream, None)
        if chunk is None:
            return b"".join(chunks)
        total += len(chunk)
        if total > _MAX_RESPONSE_BYTES:
            raise LLMError("LLM response too large", status_code=response.status_code)
        chunks.append(chunk)
        _check_deadline(deadline)


def _check_status(response: httpx.Response) -> None:
    status = response.status_code
    if not 200 <= status < 300:
        raise LLMError(f"LLM HTTP {status}", status_code=status)


def _check_encoding(response: httpx.Response) -> None:
    encoding = response.headers.get("content-encoding")
    if encoding is not None and encoding.strip().lower() != "identity":
        raise LLMError("LLM response is compressed", status_code=response.status_code)


def _shape_error() -> LLMError:
    return LLMError("unexpected LLM response shape", status_code=200)


def _loads(raw: bytes) -> object:
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):
        return None


def _parse_content(raw: bytes) -> str:
    """Return ``choices[0].message.content`` or raise ``LLMError`` on any other shape."""
    data = _loads(raw)
    if not isinstance(data, dict):
        raise _shape_error()
    choices = cast("dict[str, object]", data).get("choices")
    if not isinstance(choices, list) or not choices:
        raise _shape_error()
    first = cast("list[object]", choices)[0]
    if not isinstance(first, dict):
        raise _shape_error()
    message = cast("dict[str, object]", first).get("message")
    if not isinstance(message, dict):
        raise _shape_error()
    content = cast("dict[str, object]", message).get("content")
    if not isinstance(content, str):
        raise _shape_error()
    return content


class LLMClient:
    """Sends chat requests for one agent to an OpenAI-compatible server.

    One ``httpx.Client`` is made on first use and reused, so calls share connections.
    Call ``close()`` or use the client as a context manager to free it.
    """

    def __init__(self, settings: Settings, *, transport: httpx.BaseTransport | None = None) -> None:
        self._settings = settings
        self._transport = transport
        self._client: httpx.Client | None = None

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        """Close the pooled connections. The next call opens a new client.

        An injected ``transport`` is closed too, so pass one that can be reused.
        """
        client, self._client = self._client, None
        if client is not None:
            client.close()

    def _http(self) -> httpx.Client:
        if self._client is None:
            transport = self._transport
            if transport is None:
                try:
                    transport = _deadline_transport(self._settings.model_ca_bundle)
                except ValueError as exc:
                    raise LLMConfigError(str(exc)) from None
            self._client = httpx.Client(
                follow_redirects=False, trust_env=False, transport=transport
            )
        return self._client

    def chat(self, agent_name: str, messages: list[dict[str, str]]) -> str:
        """Return ``choices[0].message.content`` for ``messages``.

        A raised error has no traceback below this frame, and this frame drops its
        arguments first: a logger that prints frame locals cannot show the key,
        the base URL or the messages.
        """
        try:
            return self._chat(agent_name, messages)
        except Exception as exc:
            failure = exc.with_traceback(None)
        # An unmapped error may chain to an error whose frames hold the secrets.
        failure.__cause__ = None
        failure.__context__ = None
        failure.__suppress_context__ = True
        del agent_name, messages
        raise failure

    def _chat(self, agent_name: str, messages: list[dict[str, str]]) -> str:
        if not messages:
            raise ValueError("messages must not be empty")
        config = resolve(self._settings, agent_name)
        headers = {"Accept-Encoding": "identity"}
        if config.api_key:
            headers["Authorization"] = f"Bearer {config.api_key}"
        url = f"{config.base_url.rstrip('/')}/chat/completions"
        body = {"model": config.model, "messages": messages}
        failure: LLMError | None = None
        raw = b""
        try:
            raw = self._post(url, body, headers, config.timeout)
        except httpx.TimeoutException:
            failure = LLMTimeoutError("LLM request timed out")
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            failure = LLMError(f"LLM request failed: {type(exc).__name__}")
        if failure is not None:
            raise failure
        return _parse_content(raw)

    def _post(self, url: str, body: object, headers: dict[str, str], timeout: float) -> bytes:
        # The real transport clips every socket operation to the deadline. A custom
        # transport has no such hook and must enforce its own deadline: the phase share
        # and the checks between body reads do not stop a header trickle.
        deadline = _now() + timeout
        token = _deadline.set(deadline)
        try:
            with self._http().stream(
                "POST",
                url,
                json=body,
                headers=headers,
                timeout=httpx.Timeout(timeout / HTTPX_PHASES),
            ) as response:
                _check_status(response)
                _check_encoding(response)
                return _read_capped(response, deadline)
        finally:
            _deadline.reset(token)

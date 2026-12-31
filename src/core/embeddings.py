"""Embedding client for one OpenAI-compatible server (direct integration, ADR-0014).

The model comes from ``EMBEDDING_MODEL``. Its vectors must have ``QDRANT_VECTOR_SIZE``
numbers: that one setting is the dimension for the client and for the vector store, so
the two cannot disagree. A model with another dimension gives an ``EmbeddingError``.

Some models need a different text before a query and before a document. So there are two
calls, ``embed_query`` and ``embed_documents``, and no call that leaves the choice open.

No logging here: texts and the key must not leak. An error holds no text, key or URL.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from types import TracebackType
from typing import Self, cast

import httpx

from config.settings import Settings, get_settings
from core.http_deadline import HTTPX_PHASES, call_deadline, deadline_transport
from core.net import is_http_base_url, require_allowed_host, require_https_for_key
from core.search.errors import SearchSourceError

__all__ = ["EmbeddingClient", "EmbeddingConfigError", "EmbeddingError", "EmbeddingTimeoutError"]

_KEY_CHARS = 12  # of the hash of a vector space; enough to tell a few models apart
# Response bytes allowed for one number (JSON text of a double, a comma and white space).
_BYTES_PER_NUMBER = 32
# Response bytes allowed for the rest of the reply (field names, usage).
_BYTES_BASE = 64 * 1024


class EmbeddingError(SearchSourceError):
    """An embedding call failed; ``status_code`` holds the HTTP status if known."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class EmbeddingTimeoutError(EmbeddingError):
    """An embedding call did not end inside ``EMBEDDING_TIMEOUT``."""


class EmbeddingConfigError(ValueError):
    """The ``EMBEDDING_*`` settings are missing or invalid."""


def _shape_error() -> EmbeddingError:
    return EmbeddingError("unexpected embedding response shape", 200)


def _loads(raw: bytes) -> object:
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):
        return None


def _vector(value: object, dimension: int) -> list[float]:
    if not isinstance(value, list):
        raise _shape_error()
    numbers = cast("list[object]", value)
    if len(numbers) != dimension:
        raise EmbeddingError(
            f"the embedding model returned {len(numbers)} numbers, "
            f"but QDRANT_VECTOR_SIZE is {dimension}",
            200,
        )
    vector: list[float] = []
    for number in numbers:
        if isinstance(number, bool) or not isinstance(number, int | float):
            raise _shape_error()
        # abs() < inf is false for NaN and infinity, and is exact for a huge int.
        if not abs(number) <= sys.float_info.max:
            raise _shape_error()
        vector.append(float(number))
    return vector


def _parse(raw: bytes, count: int, dimension: int) -> list[list[float]]:
    """Return the vectors in input order; the server may send them in another order."""
    data = _loads(raw)
    items = cast("dict[str, object]", data).get("data") if isinstance(data, dict) else None
    if not isinstance(items, list) or len(cast("list[object]", items)) != count:
        raise _shape_error()
    found: dict[int, list[float]] = {}
    for item in cast("list[object]", items):
        if not isinstance(item, dict):
            raise _shape_error()
        fields = cast("dict[str, object]", item)
        index = fields.get("index")
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < count:
            raise _shape_error()
        found[index] = _vector(fields.get("embedding"), dimension)
    if len(found) != count:
        raise _shape_error()
    return [found[i] for i in range(count)]


@dataclass(frozen=True)
class VectorSpace:
    """What makes the vectors of documents comparable: model, vector size, document prefix.

    Vectors of two spaces must never be compared.
    """

    model: str
    size: int
    document_prefix: str

    @classmethod
    def of(cls, settings: Settings) -> VectorSpace:
        """Return the space that *settings* name."""
        return cls(
            settings.embedding_model,
            settings.qdrant_vector_size,
            settings.embedding_document_prefix,
        )

    @property
    def key(self) -> str:
        """Short hash of the model and the prefix, for names in the vector store."""
        text = f"{self.model}\0{self.document_prefix}"
        return hashlib.sha256(text.encode()).hexdigest()[:_KEY_CHARS]


def checked_endpoint(cfg: Settings, model: str) -> tuple[str, str]:
    """Return the base URL and key of the embedding server, or raise ``EmbeddingConfigError``."""
    base_url, key = cfg.embedding_base_url, cfg.embedding_api_key
    if not is_http_base_url(base_url):
        raise EmbeddingConfigError("EMBEDDING_BASE_URL is missing or invalid")
    try:
        require_allowed_host(base_url, cfg.model_host_allowlist)
    except ValueError as exc:
        raise EmbeddingConfigError(f"EMBEDDING_BASE_URL: {exc}") from None
    if not model:
        raise EmbeddingConfigError("EMBEDDING_MODEL is empty")
    if not (key.isascii() and (key.isprintable() or not key)):
        raise EmbeddingConfigError("EMBEDDING_API_KEY is invalid")
    try:
        require_https_for_key(base_url, key)
    except ValueError:
        raise EmbeddingConfigError(
            "EMBEDDING_API_KEY needs https for a non-loopback host"
        ) from None
    return base_url, key


class EmbeddingClient:
    """Turns texts into vectors. Reuses one ``httpx.Client``; close it after use."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        timeout: float | None = None,
        space: VectorSpace | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        """Read and check the settings; no network call.

        *timeout* replaces ``EMBEDDING_TIMEOUT``, for a caller that a person waits for.
        *space* replaces the model, the vector size and the document prefix of the settings.
        A custom *transport* must enforce its own deadline.
        """
        cfg = settings or get_settings()
        space = space or VectorSpace.of(cfg)
        base_url, key = checked_endpoint(cfg, space.model)
        self._url = f"{base_url.rstrip('/')}/embeddings"
        self._model = space.model
        self._query_prefix = cfg.embedding_query_prefix
        self._document_prefix = space.document_prefix
        self._dimension = space.size
        self._batch = cfg.embedding_batch_size
        self._timeout = cfg.embedding_timeout if timeout is None else timeout
        self._headers = {"Accept-Encoding": "identity"}
        if key:
            self._headers["Authorization"] = f"Bearer {key}"
        if transport is None:
            try:
                transport = deadline_transport(cfg.model_ca_bundle)
            except ValueError as exc:
                raise EmbeddingConfigError(str(exc)) from None
        self._http = httpx.Client(follow_redirects=False, trust_env=False, transport=transport)

    @property
    def dimension(self) -> int:
        """Numbers in one vector."""
        return self._dimension

    @property
    def batch_size(self) -> int:
        """Largest number of texts in one request."""
        return self._batch

    def close(self) -> None:
        """Close the connections."""
        self._http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def embed_query(self, query: str) -> list[float]:
        """Return the vector of a search query; the errors are those of ``embed_documents``."""
        (vector,) = self._embed([query], [self._query_prefix])
        return vector

    def embed_documents(
        self, texts: Sequence[str], titles: Sequence[str] | None = None
    ) -> list[list[float]]:
        """Return one vector for each document text, in the same order.

        A title takes the place of ``none`` in a ``title: none`` prefix, the form of the
        default model. A blank title, or a prefix of another form, leaves the prefix as it is.

        One request holds at most ``EMBEDDING_BATCH_SIZE`` texts, and each request has its
        own deadline. An empty list makes no call. A blank text raises ``ValueError``.
        Raises ``EmbeddingTimeoutError`` or ``EmbeddingError``. There is no retry here.
        """
        titles = titles if titles is not None else [""] * len(texts)
        return self._embed(texts, [self._titled(title) for title in titles])

    def _titled(self, title: str) -> str:
        title = " ".join(title.replace("|", " ").split())
        if not title:
            return self._document_prefix
        return self._document_prefix.replace("title: none", f"title: {title}", 1)

    def _embed(self, texts: Sequence[str], prefixes: Sequence[str]) -> list[list[float]]:
        if any(not text.strip() for text in texts):
            raise ValueError("a text to embed must not be blank")
        inputs = [prefix + text for prefix, text in zip(prefixes, texts, strict=True)]
        vectors: list[list[float]] = []
        for first in range(0, len(inputs), self._batch):
            vectors.extend(self._embed_batch(inputs[first : first + self._batch]))
        return vectors

    def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        failure: EmbeddingError | None = None
        raw = b""
        try:
            raw = self._post({"model": self._model, "input": texts}, len(texts))
        except httpx.TimeoutException:
            failure = EmbeddingTimeoutError("embedding request timed out")
        except httpx.HTTPError as exc:
            failure = EmbeddingError(f"embedding request failed: {type(exc).__name__}")
        # Raised here, so the error has no cause that could hold the URL or the texts.
        if failure is not None:
            raise failure
        return _parse(raw, len(texts), self._dimension)

    def _post(self, body: object, count: int) -> bytes:
        deadline = time.monotonic() + self._timeout
        token = call_deadline.set(deadline)
        try:
            with self._http.stream(
                "POST",
                self._url,
                json=body,
                headers=self._headers,
                timeout=httpx.Timeout(self._timeout / HTTPX_PHASES),
            ) as response:
                status = response.status_code
                if not 200 <= status < 300:
                    raise EmbeddingError(f"embedding HTTP {status}", status)
                if response.headers.get("content-encoding", "identity").lower() != "identity":
                    # A small compressed reply could unpack to any size.
                    raise EmbeddingError("embedding response is compressed", status)
                limit = _BYTES_BASE + count * self._dimension * _BYTES_PER_NUMBER
                return _read(response, limit, deadline)
        finally:
            call_deadline.reset(token)


def _read(response: httpx.Response, limit: int, deadline: float) -> bytes:
    """Read the body; stop at *limit* bytes or at the deadline."""
    body = bytearray()
    for chunk in response.iter_bytes():
        body += chunk
        if len(body) > limit:
            raise EmbeddingError("embedding response too large", response.status_code)
        if time.monotonic() > deadline:
            raise EmbeddingTimeoutError("embedding request timed out")
    return bytes(body)

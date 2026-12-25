"""Qdrant vector store adapter (one shared collection, tenant filter on reads)."""

from __future__ import annotations

import math
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Final

import httpx
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    HnswConfigDiff,
    MatchAny,
    PayloadSchemaType,
    PointStruct,
    VectorParams,
)

from config.settings import Settings, get_settings
from core.net import require_https_for_key
from core.security.principal import PrincipalRequiredError
from core.security.tenant import (
    SHARED,
    SHARED_VALUE,
    Shared,
    get_current_tenant,
    validate_tenant_id,
)

__all__ = [
    "SHARED",
    "SHARED_VALUE",
    "QdrantStore",
    "Shared",
    "VectorHit",
    "VectorPoint",
    "VectorStoreError",
]

_NAMESPACE: Final = uuid.UUID("6f0b6c1e-2d5a-4c1b-9a8e-3e7d2b9c4a51")
_FACET_KEYS: Final = ("area", "jurisdiction", "type", "status")
_INDEXED_KEYS: Final = ("tenant", *_FACET_KEYS)
_RESERVED_KEYS: Final = ("tenant", "chunk_id")
_MAX_LIMIT: Final = 100
_MISMATCH: Final = (
    "qdrant ensure_collection failed: the collection has another vector size or distance than "
    "QDRANT_VECTOR_SIZE {size} and cosine. It was not changed. See docs/operations.md"
)
_ERRORS: Final = (UnexpectedResponse, ResponseHandlingException, httpx.HTTPError)

FacetValue = str | Sequence[str]


class VectorStoreError(RuntimeError):
    """A safe vector store failure (no URL, no key, no payload)."""

    def __init__(self, operation: str, message: str | None = None) -> None:
        super().__init__(message or f"qdrant {operation} failed")
        self.operation = operation


@dataclass(frozen=True)
class VectorPoint:
    """One chunk vector with its payload."""

    chunk_id: str
    vector: Sequence[float]
    payload: Mapping[str, str | int | float | bool]


@dataclass(frozen=True)
class VectorHit:
    """One search result."""

    chunk_id: str
    score: float
    payload: Mapping[str, Any]


def _wrap(operation: str, exc: Exception) -> VectorStoreError:
    return VectorStoreError(operation, f"qdrant {operation} failed: {type(exc).__name__}")


def _resolve_read_tenant(tenant_id: str | None) -> str | None:
    tenant = tenant_id if tenant_id is not None else get_current_tenant()
    if tenant is None:
        return None
    if tenant == SHARED_VALUE:
        raise ValueError("tenant_id must match [A-Za-z0-9_-]{1,64}")
    return validate_tenant_id(tenant)


def _facet_values(key: str, value: object) -> list[str]:
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, Sequence) and value:
        values = list(value)
    else:
        raise ValueError(f"facet {key} needs a non-empty str or list of str")
    if not all(isinstance(v, str) and v for v in values):
        raise ValueError(f"facet {key} needs a non-empty str or list of str")
    return values


def _filter(tenant: str | None, facets: Mapping[str, FacetValue] | None) -> Filter:
    tenants = [tenant, SHARED_VALUE] if tenant is not None else [SHARED_VALUE]
    must = [FieldCondition(key="tenant", match=MatchAny(any=tenants))]
    for key, value in (facets or {}).items():
        if key not in _FACET_KEYS:
            raise ValueError(f"unknown facet key: {key}")
        must.append(FieldCondition(key=key, match=MatchAny(any=_facet_values(key, value))))
    return Filter(must=must)  # type: ignore[arg-type]


def _check_payload(payload: Mapping[str, Any]) -> None:
    if any(k in payload for k in _RESERVED_KEYS):
        raise ValueError("payload must not hold tenant or chunk_id")
    for key in _FACET_KEYS:
        if key in payload and not (isinstance(payload[key], str) and payload[key]):
            raise ValueError(f"payload {key} must be a non-empty str")


class QdrantStore:
    """Sync adapter over one Qdrant collection."""

    def __init__(self, settings: Settings | None = None) -> None:
        try:
            cfg = settings or get_settings()
            self._collection: str = cfg.qdrant_collection
            self._size: int = cfg.qdrant_vector_size
            private = cfg.qdrant_allow_http_key
            if not private:
                require_https_for_key(cfg.qdrant_url, cfg.qdrant_api_key)
            self._client = QdrantClient(
                url=cfg.qdrant_url,
                api_key=cfg.qdrant_api_key or None,
                timeout=math.ceil(cfg.qdrant_timeout),
                # A plain-http key must not reach an environment proxy. The version
                # check ignores trust_env, so it is off too.
                trust_env=not private,
                check_compatibility=not private,
            )
        except Exception:
            raise VectorStoreError("configure", "qdrant configure failed") from None

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> QdrantStore:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    # -- validation ---------------------------------------------------------

    def _check_vector(self, vector: Sequence[float]) -> list[float]:
        values = list(vector)
        if len(values) != self._size:
            raise ValueError(f"vector length must be {self._size}")
        if not all(isinstance(v, int | float) and math.isfinite(v) for v in values):
            raise ValueError("vector values must be finite numbers")
        return [float(v) for v in values]

    # -- collection ---------------------------------------------------------

    def ensure_collection(self) -> None:
        try:
            self._create_or_verify()
            for key in _INDEXED_KEYS:
                self._client.create_payload_index(
                    self._collection, field_name=key, field_schema=PayloadSchemaType.KEYWORD
                )
        except _ERRORS as exc:
            raise _wrap("ensure_collection", exc) from None

    def _create_or_verify(self) -> None:
        try:
            self._client.create_collection(
                self._collection,
                vectors_config=VectorParams(
                    size=self._size, distance=Distance.COSINE, on_disk=True
                ),
                on_disk_payload=True,
                hnsw_config=HnswConfigDiff(m=16),
            )
        except UnexpectedResponse as exc:
            if exc.status_code != 409:
                raise
            self._verify_params()

    def _verify_params(self) -> None:
        params = self._client.get_collection(self._collection).config.params.vectors
        if (
            not isinstance(params, VectorParams)
            or params.size != self._size
            or params.distance != Distance.COSINE
        ):
            raise VectorStoreError("ensure_collection", _MISMATCH.format(size=self._size))

    # -- writes -------------------------------------------------------------

    def upsert(
        self, points: Sequence[VectorPoint], *, tenant_id: str | Shared | None = None
    ) -> int:
        if not points:
            return 0
        tenant = self._resolve_write_tenant(tenant_id)
        structs = [self._struct(p, tenant) for p in points]
        try:
            self._client.upsert(self._collection, points=structs, wait=True)
        except _ERRORS as exc:
            raise _wrap("upsert", exc) from None
        return len(structs)

    @staticmethod
    def _resolve_write_tenant(tenant_id: str | Shared | None) -> str:
        if isinstance(tenant_id, Shared):
            return SHARED_VALUE
        tenant = tenant_id if tenant_id is not None else get_current_tenant()
        if tenant is None:
            raise PrincipalRequiredError("a tenant is required to write")
        if tenant == SHARED_VALUE:
            raise ValueError("tenant_id must match [A-Za-z0-9_-]{1,64}")
        return validate_tenant_id(tenant)

    def _struct(self, point: VectorPoint, tenant: str) -> PointStruct:
        if not (isinstance(point.chunk_id, str) and point.chunk_id):
            raise ValueError("chunk_id must be a non-empty str")
        _check_payload(point.payload)
        vector = self._check_vector(point.vector)
        payload = {**point.payload, "tenant": tenant, "chunk_id": point.chunk_id}
        point_id = str(uuid.uuid5(_NAMESPACE, f"{tenant}:{point.chunk_id}"))
        return PointStruct(id=point_id, vector=vector, payload=payload)

    # -- reads --------------------------------------------------------------

    def search(
        self,
        vector: Sequence[float],
        *,
        limit: int = 10,
        facets: Mapping[str, FacetValue] | None = None,
        tenant_id: str | None = None,
    ) -> list[VectorHit]:
        values = self._check_vector(vector)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= _MAX_LIMIT:
            raise ValueError(f"limit must be 1 to {_MAX_LIMIT}")
        flt = _filter(_resolve_read_tenant(tenant_id), facets)
        try:
            response = self._client.query_points(
                self._collection,
                query=values,
                query_filter=flt,
                limit=limit,
                with_payload=True,
            )
        except _ERRORS as exc:
            raise _wrap("search", exc) from None
        return [self._hit(p) for p in response.points]

    @staticmethod
    def _hit(point: Any) -> VectorHit:
        payload = dict(point.payload or {})
        chunk_id = str(payload.get("chunk_id", ""))
        clean = {k: v for k, v in payload.items() if k not in _RESERVED_KEYS}
        return VectorHit(chunk_id=chunk_id, score=float(point.score), payload=clean)

    def count(
        self,
        *,
        facets: Mapping[str, FacetValue] | None = None,
        tenant_id: str | None = None,
    ) -> int:
        flt = _filter(_resolve_read_tenant(tenant_id), facets)
        try:
            result = self._client.count(self._collection, count_filter=flt, exact=True)
        except _ERRORS as exc:
            raise _wrap("count", exc) from None
        return int(result.count)

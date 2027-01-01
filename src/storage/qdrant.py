"""Qdrant vector store adapter (one shared collection, tenant filter on reads).

``QDRANT_COLLECTION`` is an alias. It points to a collection for one embedding model and one
vector size. The name of its vector holds the model, so Qdrant refuses a call with vectors of
another model, also when both have the same size.
"""

from __future__ import annotations

import math
import uuid
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Final

import httpx
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse
from qdrant_client.models import (
    CreateAlias,
    CreateAliasOperation,
    DeleteAlias,
    DeleteAliasOperation,
    Distance,
    FieldCondition,
    Filter,
    HnswConfigDiff,
    MatchAny,
    MatchValue,
    PayloadSchemaType,
    PointStruct,
    Range,
    RecommendInput,
    RecommendQuery,
    RecommendStrategy,
    VectorParams,
)

from config.settings import Settings, get_settings
from core.embeddings import VectorSpace
from core.net import require_https_for_key
from core.search.errors import SearchSourceError
from core.search.hybrid import VectorMatch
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
_DOCUMENT_KEY: Final = "document_id"
_POSITION_KEY: Final = "position"
_INDEXED_KEYS: Final = ("tenant", *_FACET_KEYS, _DOCUMENT_KEY)
# Hash of the indexed text, on every point of a document whose points are complete.
_HASH_KEY: Final = "content_hash"
_RESERVED_KEYS: Final = ("tenant", "chunk_id")
_MAX_LIMIT: Final = 100
# Points of one document that stand for it in "similar documents". Point ids are hashes,
# so the first ones by id are a spread sample of a long law, not only its start.
_SAMPLE_POINTS: Final = 256
_MISMATCH: Final = (
    "qdrant ensure_collection failed: the collection is for another embedding model, document "
    "prefix or vector size than the settings. It was not changed. See docs/operations.md"
)
_ERRORS: Final = (UnexpectedResponse, ResponseHandlingException, httpx.HTTPError)

FacetValue = str | Sequence[str]


class VectorStoreError(SearchSourceError):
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


def _document_filter(document_id: str, from_position: int = 0) -> Filter:
    """Points of one document, any tenant; a document id is unique across tenants."""
    if not (isinstance(document_id, str) and document_id):
        raise ValueError("document_id must be a non-empty str")
    must = [FieldCondition(key=_DOCUMENT_KEY, match=MatchAny(any=[document_id]))]
    if from_position > 0:
        must.append(FieldCondition(key=_POSITION_KEY, range=Range(gte=from_position)))
    return Filter(must=must)  # type: ignore[arg-type]


def _check_payload(payload: Mapping[str, Any]) -> None:
    if any(k in payload for k in _RESERVED_KEYS):
        raise ValueError("payload must not hold tenant or chunk_id")
    for key in _FACET_KEYS:
        if key in payload and not (isinstance(payload[key], str) and payload[key]):
            raise ValueError(f"payload {key} must be a non-empty str")


class QdrantStore:
    """Sync adapter over one Qdrant collection."""

    def __init__(
        self, settings: Settings | None = None, *, rebuild_for: VectorSpace | None = None
    ) -> None:
        """Use the collection behind the alias.

        With *rebuild_for*, use the collection of that model instead, live or not, until
        :meth:`make_live` moves the alias to it.
        """
        try:
            cfg = settings or get_settings()
            space = rebuild_for or VectorSpace.of(cfg)
            self._alias: str = cfg.qdrant_collection
            self._own: str = f"{self._alias}--{space.key}-{space.size}"
            self._collection: str = self._alias if rebuild_for is None else self._own
            self._vector_name: str = f"model-{space.key}"
            self._size: int = space.size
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
        """Make the collection, its indexes and the alias, unless they exist.

        Raises ``VectorStoreError`` when the alias points to a collection for another
        model or size; a rebuild must move it.
        """
        try:
            if self._client.collection_exists(self._collection):
                self._verify_params()
            else:
                self._create_or_verify()
            for key in _INDEXED_KEYS:
                self._client.create_payload_index(
                    self._collection, field_name=key, field_schema=PayloadSchemaType.KEYWORD
                )
        except _ERRORS as exc:
            raise _wrap("ensure_collection", exc) from None

    def _create_or_verify(self) -> None:
        """Make the own collection; a parallel call can win, and both set the same alias."""
        params = VectorParams(size=self._size, distance=Distance.COSINE, on_disk=True)
        try:
            self._client.create_collection(
                self._own,
                vectors_config={self._vector_name: params},
                on_disk_payload=True,
                hnsw_config=HnswConfigDiff(m=16),
            )
        except UnexpectedResponse as exc:
            if exc.status_code != 409:
                raise
        if self._collection == self._alias:
            self._client.update_collection_aliases([self._alias_operation()])
        self._verify_params()

    def _alias_operation(self) -> CreateAliasOperation:
        return CreateAliasOperation(
            create_alias=CreateAlias(collection_name=self._own, alias_name=self._alias)
        )

    def is_live(self) -> bool:
        """Return True when the alias points to the collection of this model and size."""
        return self._live_collection() == self._own

    def _live_collection(self) -> str | None:
        try:
            aliases = self._client.get_aliases().aliases
        except _ERRORS as exc:
            raise _wrap("get_aliases", exc) from None
        return next((a.collection_name for a in aliases if a.alias_name == self._alias), None)

    def make_live(self) -> str | None:
        """Point the alias to the collection of this model; return the collection before it.

        Qdrant does both alias steps as one, so a reader sees the old or the new collection.
        An older version made a real collection with the name of the alias. It is deleted
        first, because Qdrant allows only one of the two. A read in that short moment fails.
        """
        before = self._live_collection()
        if before == self._own:
            return before
        try:
            if before is None and self._client.collection_exists(self._alias):
                self._client.delete_collection(self._alias)
            steps: list[Any] = [self._alias_operation()]
            if before is not None:
                gone = DeleteAliasOperation(delete_alias=DeleteAlias(alias_name=self._alias))
                steps.insert(0, gone)
            self._client.update_collection_aliases(steps)
        except _ERRORS as exc:
            raise _wrap("make_live", exc) from None
        return before

    def _verify_params(self) -> None:
        vectors = self._client.get_collection(self._collection).config.params.vectors
        params = vectors.get(self._vector_name) if isinstance(vectors, dict) else None
        if params is None or params.size != self._size or params.distance != Distance.COSINE:
            raise VectorStoreError("ensure_collection", _MISMATCH)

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
        return PointStruct(id=point_id, vector={self._vector_name: vector}, payload=payload)

    # -- one document (worker only) ------------------------------------------
    #
    # These calls check no tenant: the caller is the document processor, which works for
    # every tenant. A user request must never reach them with an id it chose.

    def delete_document(self, document_id: str, *, from_position: int = 0) -> None:
        """Delete the points of one document, or only those at *from_position* and later.

        The points need ``document_id`` and ``position`` in their payload. No match is no
        error, so a repeated call is safe.
        """
        flt = _document_filter(document_id, from_position)
        try:
            self._client.delete(self._collection, points_selector=flt, wait=True)
        except _ERRORS as exc:
            raise _wrap("delete_document", exc) from None

    def set_document_facets(self, document_id: str, facets: Mapping[str, str | None]) -> None:
        """Set the facet keys of every point of one document; ``None`` removes a key.

        Other payload keys stay. A document with no points is no error.
        """
        flt = _document_filter(document_id)
        if unknown := [key for key in facets if key not in _FACET_KEYS]:
            raise ValueError(f"unknown facet key: {unknown[0]}")
        present = {key: value for key, value in facets.items() if value is not None}
        _check_payload(present)
        absent = [key for key, value in facets.items() if value is None]
        try:
            if present:
                self._client.set_payload(self._collection, payload=present, points=flt, wait=True)
            if absent:
                self._client.delete_payload(self._collection, keys=absent, points=flt, wait=True)
        except _ERRORS as exc:
            raise _wrap("set_document_facets", exc) from None

    def set_document_hash(self, document_id: str, content_hash: str) -> None:
        """Mark the points of one document as complete for the text with *content_hash*.

        A write of a point removes its mark, so call this after the last one.
        """
        flt = _document_filter(document_id)
        payload = {_HASH_KEY: content_hash}
        try:
            self._client.set_payload(self._collection, payload=payload, points=flt, wait=True)
        except _ERRORS as exc:
            raise _wrap("set_document_hash", exc) from None

    def has_document(self, document_id: str, content_hash: str) -> bool:
        """Return True when the points are complete for the text with *content_hash*.

        The first point is written first, so its mark is gone as soon as a new write starts.
        """
        flt = Filter(
            must=[
                FieldCondition(key=_DOCUMENT_KEY, match=MatchValue(value=document_id)),
                FieldCondition(key=_POSITION_KEY, match=MatchValue(value=0)),
                FieldCondition(key=_HASH_KEY, match=MatchValue(value=content_hash)),
            ]
        )
        try:
            found = self._client.count(self._collection, count_filter=flt, exact=True)
        except _ERRORS as exc:
            raise _wrap("has_document", exc) from None
        return found.count > 0

    def document_id_pages(self, size: int) -> Iterator[list[str]]:
        """Yield the ids of all documents that have points, at most *size* in one list.

        It reads the first point of each document (``position`` 0).
        """
        first = Filter(must=[FieldCondition(key=_POSITION_KEY, match=MatchValue(value=0))])
        offset = None
        while True:
            try:
                records, offset = self._client.scroll(
                    self._collection,
                    scroll_filter=first,
                    limit=size,
                    offset=offset,
                    with_payload=[_DOCUMENT_KEY],
                )
            except _ERRORS as exc:
                raise _wrap("document_id_pages", exc) from None
            yield [str((record.payload or {})[_DOCUMENT_KEY]) for record in records]
            if offset is None:
                return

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
                using=self._vector_name,
                query_filter=flt,
                limit=limit,
                with_payload=True,
            )
        except _ERRORS as exc:
            raise _wrap("search", exc) from None
        return [self._hit(p) for p in response.points]

    def nearest(
        self, vector: Sequence[float], *, limit: int, facets: Mapping[str, str]
    ) -> list[VectorMatch]:
        """Return the nearest chunks of documents, best first (port of the hybrid search).

        The rules of :meth:`search` hold; the tenant comes from the tenant context.
        """
        return [
            VectorMatch(str(hit.payload[_DOCUMENT_KEY]), int(hit.payload[_POSITION_KEY]), hit.score)
            for hit in self.search(vector, limit=limit, facets=facets)
        ]

    def similar(
        self, document_id: str, *, limit: int, facets: Mapping[str, str]
    ) -> list[VectorMatch]:
        """Return the documents near one document, best first, one chunk of each.

        The tenant comes from the tenant context and limits both the source document and
        the results. Qdrant averages the vectors of the source points. A document with no
        readable points gives an empty list.
        """
        if not (isinstance(document_id, str) and document_id):
            raise ValueError("document_id must be a non-empty str")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= _MAX_LIMIT:
            raise ValueError(f"limit must be 1 to {_MAX_LIMIT}")
        tenant = _resolve_read_tenant(None)
        own = FieldCondition(key=_DOCUMENT_KEY, match=MatchValue(value=document_id))
        source = _filter(tenant, None)
        source.must = [*source.must, own]  # type: ignore[misc]
        others = _filter(tenant, facets)
        others.must_not = [own]
        try:
            records, _ = self._client.scroll(
                self._collection,
                scroll_filter=source,
                limit=_SAMPLE_POINTS,
                with_payload=False,
            )
            if not records:
                return []
            average = RecommendQuery(
                recommend=RecommendInput(
                    positive=[record.id for record in records],
                    strategy=RecommendStrategy.AVERAGE_VECTOR,
                )
            )
            response = self._client.query_points_groups(
                self._collection,
                group_by=_DOCUMENT_KEY,
                query=average,
                using=self._vector_name,
                query_filter=others,
                limit=limit,
                group_size=1,
                with_payload=True,
            )
        except _ERRORS as exc:
            raise _wrap("similar", exc) from None
        return [
            VectorMatch(
                str((hit.payload or {})[_DOCUMENT_KEY]),
                int((hit.payload or {})[_POSITION_KEY]),
                float(hit.score),
            )
            for group in response.groups
            for hit in group.hits
        ]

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

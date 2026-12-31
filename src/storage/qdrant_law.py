"""Vectors of the wordings of shared public law (ADR-0020). No tenant.

The collection name holds the embedding model, the vector size and the form of the embedded
text, so a change of one of them starts an empty collection, which the weekly job fills.
The text stays in PostgreSQL.
"""

from __future__ import annotations

import math
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import TracebackType
from typing import Final

from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import UnexpectedResponse
from qdrant_client.models import Distance, PointStruct, VectorParams

from config.settings import Settings, get_settings
from core.embeddings import VectorSpace
from core.law_versions.search import WordingMatch
from core.net import require_https_for_key
from storage.qdrant import _ERRORS, VectorStoreError

__all__ = ["LawPoint", "QdrantLawStore"]

# Form of the embedded text: raise it when index_wordings embeds something else.
_TEXT_FORM: Final = 2
_NAMESPACE: Final = uuid.UUID("2b7e3f0a-9d41-4c8e-a6f5-1c0d8e4b7a92")


@dataclass(frozen=True)
class LawPoint:
    """One piece of a wording. ``piece`` counts from 0."""

    law_key: str
    article: str
    content_hash: str
    piece: int
    vector: Sequence[float]
    title: str = ""  # embedded with the text


def _point_id(law_key: str, article: str, content_hash: str, piece: int) -> str:
    return str(uuid.uuid5(_NAMESPACE, f"{law_key}\0{article}\0{content_hash}\0{piece}"))


class QdrantLawStore:
    def __init__(self, settings: Settings | None = None) -> None:
        try:
            cfg = settings or get_settings()
            space = VectorSpace.of(cfg)
            self._collection = f"{cfg.qdrant_collection}_law--{space.key}-{space.size}-{_TEXT_FORM}"
            self._size = space.size
            private = cfg.qdrant_allow_http_key
            if not private:
                require_https_for_key(cfg.qdrant_url, cfg.qdrant_api_key)
            self._client = QdrantClient(
                url=cfg.qdrant_url,
                api_key=cfg.qdrant_api_key or None,
                timeout=math.ceil(cfg.qdrant_timeout),
                trust_env=not private,
                check_compatibility=not private,
            )
        except Exception:
            raise VectorStoreError("configure", "qdrant configure failed") from None

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> QdrantLawStore:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def ensure_collection(self) -> None:
        params = VectorParams(size=self._size, distance=Distance.COSINE, on_disk=True)
        try:
            if not self._client.collection_exists(self._collection):
                self._client.create_collection(
                    self._collection, vectors_config=params, on_disk_payload=True
                )
        except UnexpectedResponse as exc:
            if exc.status_code != 409:  # another process made it first
                raise VectorStoreError("ensure_collection") from None
        except _ERRORS:
            raise VectorStoreError("ensure_collection") from None

    def missing(self, titles: Mapping[tuple[str, str, str], str]) -> set[tuple[str, str, str]]:
        """The wordings of *titles* that have no piece 0 embedded with their title.

        A key is ``(law_key, article, content_hash)``. Without a collection all are missing.
        """
        ids = {_point_id(*wording, 0): wording for wording in titles}
        try:
            found = self._client.retrieve(self._collection, ids=list(ids), with_payload=True)
        except _ERRORS as exc:
            if isinstance(exc, UnexpectedResponse) and exc.status_code == 404:
                return set(titles)
            raise VectorStoreError("retrieve") from None
        return set(titles) - {
            ids[str(record.id)]
            for record in found
            if (record.payload or {}).get("title") == titles[ids[str(record.id)]]
        }

    def upsert(self, points: Sequence[LawPoint]) -> None:
        structs = [
            PointStruct(
                id=_point_id(p.law_key, p.article, p.content_hash, p.piece),
                vector=list(p.vector),
                payload={
                    "law_key": p.law_key,
                    "article": p.article,
                    "content_hash": p.content_hash,
                    "title": p.title,
                },
            )
            for p in points
        ]
        try:
            self._client.upsert(self._collection, points=structs, wait=True)
        except _ERRORS:
            raise VectorStoreError("upsert") from None

    def nearest(self, vector: Sequence[float], *, limit: int) -> list[WordingMatch]:
        try:
            response = self._client.query_points(
                self._collection, query=list(vector), limit=limit, with_payload=True
            )
        except _ERRORS:
            raise VectorStoreError("search") from None
        return [
            WordingMatch(
                str(p.payload["law_key"]),
                str(p.payload["article"]),
                str(p.payload["content_hash"]),
                float(p.score),
            )
            for p in response.points
            if p.payload
        ]

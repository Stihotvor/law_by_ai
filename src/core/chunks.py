"""Values the document processor works with: a document, its chunks and its state. No I/O."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any


@dataclass(frozen=True)
class IndexableDocument:
    """A stored document with its text. ``tenant_id`` is ``None`` for a shared document."""

    document: Mapping[str, Any]
    tenant_id: str | None
    content_hash: str
    is_processed: bool


@dataclass(frozen=True)
class DocumentState:
    """The values of a document that its vectors copy, for filters."""

    status: str
    area: str | None = None
    jurisdiction: str | None = None
    doc_type: str | None = None

    def facets(self) -> dict[str, str | None]:
        """Return the payload keys of the vector store with their values."""
        return {
            "status": self.status,
            "area": self.area,
            "jurisdiction": self.jurisdiction,
            "type": self.doc_type,
        }


@dataclass(frozen=True)
class DocumentChunk:
    """Characters ``start`` to ``end`` of one document; ``text == content[start:end]``.

    ``position`` counts from 0 in text order. The facet fields are ``None`` when the
    document does not have the value.
    """

    document_id: str
    position: int
    start: int
    end: int
    text: str
    source_url: str
    area: str | None = None
    jurisdiction: str | None = None
    doc_type: str | None = None
    doc_date: date | None = None

    @property
    def chunk_id(self) -> str:
        """Id of the chunk in the vector store; the same document and position give the same id."""
        return f"{self.document_id}:{self.position}"

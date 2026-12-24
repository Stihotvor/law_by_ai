"""One chunk of a document: a slice of its text with the metadata that search needs. No I/O."""

from dataclasses import dataclass
from datetime import date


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

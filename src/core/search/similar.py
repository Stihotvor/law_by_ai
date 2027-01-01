"""Approved documents near one document, by the vectors that the search holds.

PostgreSQL has the last word, as in the hybrid search: each document is read again with the
rules of the reader, so an old vector cannot show a rejected document or a document of
another tenant. No text is embedded, so no model server is needed.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Protocol

from core.documents import DocumentFilters
from core.search.hybrid import FoundDocument, VectorMatch
from data.models import DocumentStatus

MAX_SIMILAR = 5  # documents that a page lists
# Asked of the vector store: PostgreSQL can drop some, for example one that is in review again.
_CANDIDATES = 20


class SimilarIndex(Protocol):
    """The vector store (``QdrantStore``). The tenant comes from the tenant context."""

    def similar(
        self, document_id: str, *, limit: int, facets: Mapping[str, str]
    ) -> list[VectorMatch]:
        """Return near documents, best first; raise ``SearchSourceError`` on failure."""
        ...


class ApprovedReader(Protocol):
    """The one read of ``DocumentReader`` that this list needs."""

    def documents(
        self, document_ids: Sequence[str], filters: DocumentFilters
    ) -> dict[str, FoundDocument]:
        """Return the documents of *document_ids* that are readable and pass *filters*."""
        ...


def similar_documents(
    document_id: str, vectors: SimilarIndex, reader: ApprovedReader
) -> tuple[FoundDocument, ...]:
    """Return at most ``MAX_SIMILAR`` approved documents, nearest first.

    The caller must have read the document *document_id* for this tenant before. There is no
    similarity limit: none is measured for document-to-document scores. Raises
    ``SearchSourceError`` when a source cannot answer.
    """
    approved = DocumentStatus.APPROVED.value
    found = vectors.similar(document_id, limit=_CANDIDATES, facets={"status": approved})
    ids = [match.document_id for match in found if match.document_id != document_id]
    if not ids:
        return ()
    documents = reader.documents(ids, DocumentFilters(status=approved))
    return tuple(documents[i] for i in ids if i in documents)[:MAX_SIMILAR]

"""KnowledgeGraphAgent: writes laws, articles and links, and reads dependencies.

The agent holds the legal rules (keys, which types link what). ``MemgraphStore``
holds the tenant rule: a write needs a tenant or ``SHARED``, a read returns own and
shared data only. The agent never widens it. It makes no LLM call.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from core.law_keys import article_key, check_law_key, law_of
from storage.memgraph import (
    Direction,
    Edge,
    MemgraphStore,
    Node,
    Relationship,
    Shared,
    Subgraph,
)

__all__ = ["LINK_TYPES", "KnowledgeGraphAgent"]

# Types that link two laws or articles. PART_OF is structure: only add_law writes it.
LINK_TYPES = (Relationship.CITES, Relationship.AMENDS, Relationship.REPEALS)


class KnowledgeGraphAgent:
    """Dependencies between laws and articles, on one ``MemgraphStore``."""

    def __init__(self, graph: MemgraphStore) -> None:
        self._graph = graph

    def add_law(
        self,
        key: str,
        articles: Iterable[str] = (),
        *,
        document_id: str,
        tenant_id: str | Shared | None = None,
    ) -> None:
        """Add a law, its article nodes and their ``PART_OF`` edges in one transaction.

        *key* is an ELI id (``DU/1964/93``), an article is a number (``5``, ``5a``).
        """
        law = check_law_key(key)
        keys = list(dict.fromkeys(article_key(law, article) for article in articles))
        self._graph.write_batch(
            [Node(law, "law"), *(Node(k, "article") for k in keys)],
            [Edge(k, Relationship.PART_OF, law) for k in keys],
            document_id=document_id,
            tenant_id=tenant_id,
        )

    def add_links(
        self,
        links: Sequence[Edge],
        *,
        document_id: str,
        tenant_id: str | Shared | None = None,
    ) -> list[Edge]:
        """Add ``CITES``, ``AMENDS`` and ``REPEALS`` edges; return the unresolved ones.

        A link is unresolved when an endpoint is not in the graph or belongs to
        another tenant.
        """
        for link in links:
            if link.relationship not in LINK_TYPES:
                raise ValueError("a link must be CITES, AMENDS or REPEALS")
            law_of(link.source_key)
            law_of(link.target_key)
        return self._graph.write_batch([], links, document_id=document_id, tenant_id=tenant_id)

    def dependencies(
        self,
        key: str,
        relationships: Iterable[str] = LINK_TYPES,
        *,
        depth: int = 1,
        limit: int = 100,
        kind: str | None = None,
        tenant_id: str | None = None,
    ) -> Subgraph:
        """What the law or article *key* cites, amends or repeals."""
        law_of(key)
        return self._graph.related(
            key,
            relationships,
            direction=Direction.OUT,
            depth=depth,
            limit=limit,
            kind=kind,
            tenant_id=tenant_id,
        )

    def dependents(
        self,
        key: str,
        relationships: Iterable[str] = LINK_TYPES,
        *,
        depth: int = 1,
        limit: int = 100,
        kind: str | None = None,
        tenant_id: str | None = None,
    ) -> Subgraph:
        """What cites, amends or repeals *key*; ``kind="law"`` returns laws only."""
        law_of(key)
        return self._graph.related(
            key,
            relationships,
            direction=Direction.IN,
            depth=depth,
            limit=limit,
            kind=kind,
            tenant_id=tenant_id,
        )

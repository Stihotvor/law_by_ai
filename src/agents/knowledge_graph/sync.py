"""Bring the graph in line with PostgreSQL, one document at a time.

``GraphSync.sync`` looks only at the present state of PostgreSQL, so it is safe to run
again and in any order. It handles an approved, a changed, a rejected and a deleted
document in the same way: it publishes again each law that the document stands for, or
stood for, and then removes what is left of the document.
"""

from __future__ import annotations

from typing import Protocol

from agents.knowledge_graph.extraction import extract_links
from core.document_links import DocumentLink, LawDocument
from core.law_keys import article_key, is_law_key, law_of
from storage.memgraph import (
    SHARED,
    SHARED_VALUE,
    Edge,
    LawGraph,
    MemgraphStore,
    Node,
    Relationship,
)

__all__ = ["GraphSync", "LawSource"]


class LawSource(Protocol):
    """What the sync reads from, and writes to, PostgreSQL."""

    def read_law(self, document_id: str) -> LawDocument | None:
        """The approved law, or ``None``."""
        ...

    def current_law(self, tenant_id: str | None, law_key: str) -> LawDocument | None:
        """The document that stands for the law in this tenant, or ``None``."""
        ...

    def replace_links(self, document_id: str, links: list[DocumentLink]) -> bool:
        """Store the links of a document; ``False`` when it is gone."""
        ...

    def clear_other_links(self, law: LawDocument) -> None:
        """Delete the links of the older copies of *law*."""
        ...

    def links_into(
        self, tenant_id: str | None, law_key: str
    ) -> list[tuple[str | None, str, DocumentLink]]:
        """Links that can end at this law: tenant and id of their document, and the link."""
        ...


class GraphSync:
    """Publishes laws from PostgreSQL to the graph and removes them."""

    def __init__(self, source: LawSource, graph: MemgraphStore) -> None:
        self._source = source
        self._graph = graph

    def sync(self, document_id: str) -> None:
        """Make the graph show the present state of one document."""
        laws = {
            (None if tenant == SHARED_VALUE else tenant, law_of(key))
            for tenant, key in self._graph.keys_of_document(document_id)
            if is_law_key(key.partition("#")[0])
        }
        document = self._source.read_law(document_id)
        if document is None:
            self._source.replace_links(document_id, [])
        else:
            laws.add((document.tenant_id, document.law_key))
        for tenant, key in sorted(laws, key=lambda law: (law[0] or "", law[1])):
            self._publish(tenant, key)
        if document is None or not self._is_current(document):
            self._graph.remove_document(document_id)

    def _is_current(self, document: LawDocument) -> bool:
        current = self._source.current_law(document.tenant_id, document.law_key)
        return current is not None and current.id == document.id

    def _publish(self, tenant: str | None, law_key: str) -> None:
        """Replace one law, and every link into it, in one graph transaction."""
        law = self._source.current_law(tenant, law_key)
        graph: LawGraph | None = None
        if law is not None:
            found = extract_links(law_key, law.content)
            self._source.clear_other_links(law)
            if self._source.replace_links(law.id, found.rows()):
                articles = [article_key(law_key, number) for number in found.articles]
                graph = LawGraph(
                    document_id=law.id,
                    nodes=(Node(law_key, "law"), *(Node(key, "article") for key in articles)),
                    edges=(
                        *(Edge(key, Relationship.PART_OF, law_key) for key in articles),
                        *(link.edge for link in found.links),
                    ),
                )
        incoming = [
            (SHARED if owner is None else owner, document_id, edge)
            for owner, document_id, link in self._source.links_into(tenant, law_key)
            if (edge := _edge(link)) is not None
        ]
        self._graph.replace_law(law_key, graph, incoming, tenant_id=tenant or SHARED)


def _edge(link: DocumentLink) -> Edge | None:
    if link.target_key is None:
        return None
    return Edge(link.source_key, Relationship(link.relationship), link.target_key)

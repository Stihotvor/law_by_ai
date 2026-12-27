"""GraphSync: what it asks PostgreSQL and what it hands to the graph."""

from __future__ import annotations

from typing import Any

import pytest

from agents.knowledge_graph.sync import GraphSync
from core.document_links import DocumentLink, IncomingLink, LawDocument
from storage.memgraph import SHARED, SHARED_VALUE, Edge, LawGraph, MemgraphStore, Node, Relationship

KEY = "DU/2024/2"
OLD_KEY = "DU/2024/1"
TEXT = "Art. 1. Zob. Dz. U. z 2020 r. poz. 5."
CITES = Relationship.CITES


class FakeGraph(MemgraphStore):
    def __init__(self, keys: list[tuple[str, str]] | None = None) -> None:
        self.keys = keys or []
        self.replaced: list[tuple[str, LawGraph | None, list[Any], Any]] = []
        self.removed: list[str] = []

    def keys_of_document(self, document_id: str) -> list[tuple[str, str]]:
        return self.keys

    def replace_law(self, law_key: str, law: Any, incoming: Any, *, tenant_id: Any) -> None:
        self.replaced.append((law_key, law, list(incoming), tenant_id))

    def remove_document(self, document_id: str) -> None:
        self.removed.append(document_id)


class FakeSource:
    def __init__(self, *laws: LawDocument, gone: bool = False) -> None:
        self.laws = laws  # the first one with a key is the current one
        self.gone = gone
        self.links: dict[str, list[DocumentLink]] = {}
        self.cleared: list[str] = []
        self.incoming: list[IncomingLink] = []

    def read_law(self, document_id: str) -> LawDocument | None:
        return next((law for law in self.laws if law.id == document_id), None)

    def current_law(self, tenant_id: str | None, law_key: str) -> LawDocument | None:
        return next(
            (law for law in self.laws if (law.tenant_id, law.law_key) == (tenant_id, law_key)), None
        )

    def replace_links(self, law: LawDocument, links: list[DocumentLink]) -> bool:
        self.links[law.id] = links
        return not self.gone

    def clear_other_links(self, law: LawDocument) -> None:
        self.cleared.append(law.id)

    def links_into(self, tenant_id: str | None, law_key: str) -> list[IncomingLink]:
        return self.incoming


def _law(document_id: str, tenant: str | None = None, key: str = KEY) -> LawDocument:
    return LawDocument(document_id, tenant, key, "https://example.invalid", TEXT)


def test_approved_law_is_published_with_the_links_into_it() -> None:
    source, graph = FakeSource(_law("d")), FakeGraph()
    source.incoming = [
        IncomingLink(None, "x", "DU/2024/9", "CITES", KEY),
        IncomingLink("A", "y", "DU/2024/8", "AMENDS", f"{KEY}#art-1"),
    ]
    GraphSync(source, graph).sync("d")
    article = f"{KEY}#art-1"
    assert graph.replaced == [
        (
            KEY,
            LawGraph(
                "d",
                (Node(KEY, "law"), Node(article, "article")),
                (
                    Edge(article, Relationship.PART_OF, KEY),
                    Edge(KEY, CITES, "DU/2020/5"),
                    Edge(article, CITES, "DU/2020/5"),
                ),
            ),
            [
                (SHARED, "x", Edge("DU/2024/9", CITES, KEY)),
            ],
            SHARED,
        )
    ]
    assert [link.target_key for link in source.links["d"]] == ["DU/2020/5"] * 2
    assert source.cleared == ["d"]
    assert graph.removed == []


def test_missing_document_is_removed_and_its_laws_are_published_again() -> None:
    keys = [("A", KEY), ("A", f"{KEY}#art-1"), (SHARED_VALUE, OLD_KEY), ("A", "no-law")]
    source, graph = FakeSource(_law("other", "A")), FakeGraph(keys)
    GraphSync(source, graph).sync("d")
    published = [(key, law and law.document_id, tenant) for key, law, _, tenant in graph.replaced]
    # A tenant copy adds nothing to the graph; the law with no copy left goes away.
    assert published == [(OLD_KEY, None, SHARED), (KEY, None, "A")]
    assert "d" not in source.links
    assert graph.removed == ["d"]


def test_older_copy_leaves_nothing_of_its_own() -> None:
    source, graph = FakeSource(_law("new"), _law("old")), FakeGraph()
    GraphSync(source, graph).sync("old")
    assert [law.document_id for _, law, _, _ in graph.replaced if law] == ["new"]
    assert graph.removed == ["old"]


def test_document_that_vanishes_during_the_sync_is_not_published() -> None:
    source, graph = FakeSource(_law("d"), gone=True), FakeGraph()
    GraphSync(source, graph).sync("d")
    assert [law for _, law, _, _ in graph.replaced] == [None]


def test_graph_error_reaches_the_caller() -> None:
    class Down(FakeGraph):
        def replace_law(self, *_: Any, **__: Any) -> None:
            raise RuntimeError("down")

    with pytest.raises(RuntimeError):
        GraphSync(FakeSource(_law("d")), Down()).sync("d")


def test_a_tenant_law_keeps_its_links_and_stays_out_of_the_graph() -> None:
    source, graph = FakeSource(_law("d", "A")), FakeGraph()
    source.incoming = [IncomingLink("A", "y", "DU/2024/8", "AMENDS", KEY)]
    GraphSync(source, graph).sync("d")
    assert graph.replaced == [(KEY, None, [], "A")]
    assert source.links["d"]
    assert graph.removed == []

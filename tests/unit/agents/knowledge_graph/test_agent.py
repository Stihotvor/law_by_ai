"""KnowledgeGraphAgent: legal rules, and what it hands to the graph store."""

from __future__ import annotations

from typing import Any

import pytest

from agents.knowledge_graph import LINK_TYPES, KnowledgeGraphAgent
from storage.memgraph import SHARED, Direction, Edge, MemgraphStore, Node, Relationship, Subgraph

LAW = "DU/2020/1"
OTHER = "DU/1964/93"
EMPTY = Subgraph(None, (), (), False)


class FakeGraph(MemgraphStore):
    """Records calls; the real store is covered by its own unit and integration tests."""

    def __init__(self) -> None:
        self.batches: list[tuple[list[Node], list[Edge], dict[str, Any]]] = []
        self.reads: list[tuple[str, tuple[str, ...], dict[str, Any]]] = []

    def write_batch(self, nodes: Any, edges: Any, **options: Any) -> list[Edge]:
        self.batches.append((list(nodes), list(edges), options))
        return list(edges)[:1]

    def related(self, key: str, relationships: Any, **options: Any) -> Subgraph:
        self.reads.append((key, tuple(relationships), options))
        return EMPTY


@pytest.fixture
def graph() -> FakeGraph:
    return FakeGraph()


def test_add_law_writes_the_law_its_articles_and_part_of(graph: FakeGraph) -> None:
    KnowledgeGraphAgent(graph).add_law(LAW, ["1", "2a", "1"], document_id="d", tenant_id=SHARED)
    one, two = f"{LAW}#art-1", f"{LAW}#art-2a"
    assert graph.batches == [
        (
            [Node(LAW, "law"), Node(one, "article"), Node(two, "article")],
            [Edge(one, Relationship.PART_OF, LAW), Edge(two, Relationship.PART_OF, LAW)],
            {"document_id": "d", "tenant_id": SHARED},
        )
    ]


def test_add_links_returns_what_the_store_did_not_write(graph: FakeGraph) -> None:
    links = [
        Edge(LAW, Relationship.CITES, OTHER),
        Edge(f"{LAW}#art-1", Relationship.AMENDS, f"{OTHER}#art-5"),
    ]
    missing = KnowledgeGraphAgent(graph).add_links(links, document_id="d", tenant_id="A")
    assert missing == links[:1]
    assert graph.batches == [([], links, {"document_id": "d", "tenant_id": "A"})]


@pytest.mark.parametrize(
    "link",
    [
        Edge(LAW, Relationship.PART_OF, OTHER),
        Edge("doc-1", Relationship.CITES, OTHER),
        Edge(LAW, Relationship.CITES, "doc-2"),
    ],
)
def test_bad_link_writes_nothing(graph: FakeGraph, link: Edge) -> None:
    with pytest.raises(ValueError, match=r"link|ELI id"):
        KnowledgeGraphAgent(graph).add_links([link], document_id="d", tenant_id="A")
    assert graph.batches == []


def test_bad_law_or_article_writes_nothing(graph: FakeGraph) -> None:
    agent = KnowledgeGraphAgent(graph)
    with pytest.raises(ValueError, match="ELI id"):
        agent.add_law("Kodeks cywilny", document_id="d", tenant_id="A")
    with pytest.raises(ValueError, match="article"):
        agent.add_law(LAW, ["first"], document_id="d", tenant_id="A")
    assert graph.batches == []


def test_reads_pass_the_direction_and_the_limits(graph: FakeGraph) -> None:
    agent = KnowledgeGraphAgent(graph)
    options: dict[str, Any] = {"depth": 2, "limit": 5, "kind": "law", "tenant_id": "A"}
    assert agent.dependencies(LAW, **options) is EMPTY
    assert agent.dependents(LAW, ["CITES"], **options) is EMPTY
    assert graph.reads == [
        (LAW, LINK_TYPES, {"direction": Direction.OUT, **options}),
        (LAW, ("CITES",), {"direction": Direction.IN, **options}),
    ]


def test_reads_refuse_a_key_that_is_no_law(graph: FakeGraph) -> None:
    agent = KnowledgeGraphAgent(graph)
    with pytest.raises(ValueError, match="ELI id"):
        agent.dependencies("doc-1")
    with pytest.raises(ValueError, match="ELI id"):
        agent.dependents("doc-1")
    assert graph.reads == []

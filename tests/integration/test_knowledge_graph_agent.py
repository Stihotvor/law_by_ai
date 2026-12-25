"""Integration tests for KnowledgeGraphAgent against a real Memgraph.

The database is shared by all tests and xdist workers, so every test uses its own
year in the law keys.
"""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from itertools import pairwise

import pytest

from agents.knowledge_graph import KnowledgeGraphAgent
from config.settings import Settings
from storage.memgraph import SHARED, Edge, GraphStoreError, MemgraphStore, Relationship, Subgraph

pytestmark = pytest.mark.integration

CITES = Relationship.CITES
AMENDS = Relationship.AMENDS


@pytest.fixture
def agent() -> Iterator[KnowledgeGraphAgent]:
    with MemgraphStore(Settings()) as store:
        try:
            store.ensure_schema()
        except GraphStoreError:
            store.ensure_schema()  # Two workers can create the schema at once.
        yield KnowledgeGraphAgent(store)


@pytest.fixture
def law() -> str:
    """Prefix of law keys that no other test uses."""
    letters = "".join(secrets.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(10))
    return f"{letters}/2020/"


def _keys(found: Subgraph) -> list[str]:
    return [node.key for node in found.nodes]


def test_two_laws_with_articles_and_who_cites(agent: KnowledgeGraphAgent, law: str) -> None:
    a, b, c = f"{law}1", f"{law}2", f"{law}3"
    agent.add_law(a, ["1", "2"], document_id="doc-a", tenant_id=SHARED)
    agent.add_law(b, ["7"], document_id="doc-b", tenant_id=SHARED)
    agent.add_law(c, document_id="doc-c", tenant_id=SHARED)
    links = [
        Edge(a, CITES, b),
        Edge(f"{a}#art-1", CITES, f"{b}#art-7"),
        Edge(f"{a}#art-2", CITES, b),
        Edge(c, AMENDS, b),
        Edge(c, CITES, f"{law}99"),
    ]
    assert agent.add_links(links, document_id="doc-a", tenant_id=SHARED) == links[4:]

    found = agent.dependents(b, ["CITES"], kind="law")
    assert _keys(found) == [a]
    assert found.start is not None
    assert (found.start.key, found.start.document_id, found.start.depth) == (b, "doc-b", 0)
    assert found.edges == (Edge(a, CITES, b),)
    assert not found.truncated

    assert _keys(agent.dependents(b)) == [a, f"{a}#art-2", c]
    assert {e.relationship for e in agent.dependents(b).edges} == {CITES, AMENDS}
    assert _keys(agent.dependencies(f"{a}#art-1")) == [f"{b}#art-7"]
    assert _keys(agent.dependents(a, ["PART_OF"], kind="article")) == [
        f"{a}#art-1",
        f"{a}#art-2",
    ]


def test_depth_and_limit(agent: KnowledgeGraphAgent, law: str) -> None:
    laws = [f"{law}{n}" for n in range(1, 6)]
    for key in laws:
        agent.add_law(key, document_id="d", tenant_id="A")
    chain = [Edge(s, CITES, t) for s, t in pairwise(laws)]
    assert agent.add_links(chain, document_id="d", tenant_id="A") == []

    near = agent.dependencies(laws[0], tenant_id="A")
    far = agent.dependencies(laws[0], depth=3, tenant_id="A")
    cut = agent.dependencies(laws[0], depth=5, limit=2, tenant_id="A")
    assert _keys(near) == laws[1:2]
    assert [(n.key, n.depth) for n in far.nodes] == [(laws[1], 1), (laws[2], 2), (laws[3], 3)]
    assert far.edges == tuple(chain[:3])
    assert not far.truncated
    assert _keys(cut) == laws[1:3]
    assert cut.truncated


def test_writes_are_safe_to_repeat(agent: KnowledgeGraphAgent, law: str) -> None:
    a, b = f"{law}1", f"{law}2"
    for _ in range(2):
        agent.add_law(a, ["1"], document_id="d", tenant_id="A")
        agent.add_law(b, document_id="d", tenant_id="A")
        assert agent.add_links([Edge(a, CITES, b)], document_id="d", tenant_id="A") == []
    found = agent.dependencies(a, ["CITES"], tenant_id="A")
    assert (_keys(found), len(found.edges)) == ([b], 1)


@pytest.mark.security
def test_tenants_do_not_see_each_other(agent: KnowledgeGraphAgent, law: str) -> None:
    shared, own_a, own_b = f"{law}1", f"{law}2", f"{law}3"
    agent.add_law(shared, document_id="s", tenant_id=SHARED)
    agent.add_law(own_a, document_id="a", tenant_id="A")
    agent.add_law(own_b, document_id="b", tenant_id="B")
    to_shared = [Edge(own_a, CITES, shared)]
    assert agent.add_links(to_shared, document_id="a", tenant_id="A") == []
    # A foreign node behaves as a missing node, for a tenant and for shared data.
    leak = [Edge(own_b, CITES, own_a)]
    assert agent.add_links(leak, document_id="b", tenant_id="B") == leak
    leak = [Edge(shared, CITES, own_a)]
    assert agent.add_links(leak, document_id="s", tenant_id=SHARED) == leak

    assert _keys(agent.dependents(shared, tenant_id="A")) == [own_a]
    for tenant in ("B", None):
        found = agent.dependents(shared, tenant_id=tenant)
        assert (found.nodes, found.edges, found.truncated) == ((), (), False)
    hidden = agent.dependencies(own_a, tenant_id="B")
    assert hidden == Subgraph(None, (), (), False)

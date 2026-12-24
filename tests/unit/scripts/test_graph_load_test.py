"""The synthetic graph of ``scripts/graph_load_test.py``: right size, valid, repeatable."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from core.law_keys import law_of

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "graph_load_test.py"
spec = importlib.util.spec_from_file_location("graph_load_test", SCRIPT)
assert spec is not None
assert spec.loader is not None
load_test = importlib.util.module_from_spec(spec)
spec.loader.exec_module(load_test)


def test_nodes_and_links_have_the_asked_size_and_fit_together() -> None:
    nodes = list(load_test.nodes(50))
    rows = load_test.links(50, 1000)
    keys = {key for key, _, _ in nodes}
    assert len(keys) == len(nodes) == 500
    links = [(source, target) for part in rows.values() for source, target, _ in part]
    assert len(links) == len(set(links)) == 1000
    assert {key for link in links for key in link} <= keys
    assert all(law_of(source) != law_of(target) for source, target in links)
    assert rows == load_test.links(50, 1000)

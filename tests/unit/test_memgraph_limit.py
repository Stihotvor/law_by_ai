"""The Memgraph memory limits of the Compose stack (ADR-0019, amendment)."""

import re
from pathlib import Path

import yaml

COMPOSE = Path(__file__).resolve().parents[2] / "docker" / "docker-compose.yml"
# Room between the server limit and the container limit, so that the server refuses
# a query before the kernel kills the process.
HEADROOM_MIB = 124


def test_server_memory_limit_is_below_the_container_limit() -> None:
    service = yaml.safe_load(COMPOSE.read_text())["services"]["memgraph"]
    container = re.fullmatch(r"(\d+)g", service["mem_limit"])
    assert container is not None
    [server] = [a.split("=")[1] for a in service["command"] if a.startswith("--memory-limit=")]

    assert int(server) <= int(container[1]) * 1024 - HEADROOM_MIB
    assert service["memswap_limit"] == service["mem_limit"]

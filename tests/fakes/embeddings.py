"""A deterministic OpenAI-compatible embedding server for tests. It is no real model.

A text becomes a bag of word stems (the first ``STEM`` letters, lower case). Each stem adds
1 to one slot of the vector, chosen by a hash. So texts that share words are close, texts
that share none are (nearly) orthogonal, and the same text always gives the same vector.

The prefixes of EmbeddingGemma 2 do not change the vector: for a real model they are an
instruction, not content. ``FakeEmbeddings.texts`` holds the texts as they came.

``python tests/fakes/embeddings.py`` serves it for the browser tests; ``PORT`` and
``DIMENSION`` come from the environment.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

STEM = 5  # letters of a word that count, so "wniosek" and "wniosku" meet
PREFIXES = ("task: search result | query: ", "title: none | text: ")
_WORD = re.compile(r"\w+")


def fake_vector(text: str, dimension: int) -> list[float]:
    """Return the unit vector of *text*."""
    for prefix in PREFIXES:
        text = text.removeprefix(prefix)
    slots = [0.0] * dimension
    for word in _WORD.findall(text.lower()):
        digest = hashlib.sha256(word[:STEM].encode()).digest()
        slots[int.from_bytes(digest[:4], "big") % dimension] += 1.0
    norm = math.sqrt(sum(v * v for v in slots))
    if norm == 0.0:
        return [1.0] + [0.0] * (dimension - 1)
    return [v / norm for v in slots]


@dataclass
class FakeEmbeddings:
    """State of a running server. Set ``status`` to make every call fail."""

    dimension: int
    base_url: str = ""
    status: int = 200
    batches: list[int] = field(default_factory=list)
    texts: list[str] = field(default_factory=list)


def _handler(state: FakeEmbeddings) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self._send(200, {"status": "ok"})

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path != "/v1/embeddings":
                self._send(404, {})
                return
            texts = body["input"]
            state.batches.append(len(texts))
            state.texts.extend(texts)
            data = [
                {"index": i, "embedding": fake_vector(text, state.dimension)}
                for i, text in enumerate(texts)
            ]
            self._send(state.status, {"object": "list", "model": body["model"], "data": data})

        def _send(self, status: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    return Handler


@contextmanager
def embedding_server(dimension: int) -> Iterator[FakeEmbeddings]:
    """Run the server on a free loopback port until the block ends."""
    state = FakeEmbeddings(dimension)
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(state))
    state.base_url = f"http://127.0.0.1:{server.server_address[1]}/v1"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


if __name__ == "__main__":
    # All interfaces: the browser stack reaches it over the internal Compose network.
    address = ("0.0.0.0", int(os.environ.get("PORT", "8080")))  # noqa: S104
    dimension = int(os.environ.get("DIMENSION", "768"))
    ThreadingHTTPServer(address, _handler(FakeEmbeddings(dimension))).serve_forever()

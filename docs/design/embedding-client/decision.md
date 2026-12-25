# Decision: embedding-client

## Overview

`EmbeddingClient` in `src/core/embeddings.py` turns texts into vectors with one
OpenAI-compatible server (`POST <base>/embeddings`). It is a direct integration (ADR-0014).
No evaluation has chosen a model, so the client works with any model. The model name and
the dimension come from the settings.

## Contract

| Call | Inputs | Output | Errors |
|---|---|---|---|
| `EmbeddingClient(settings=None, transport=None)` | `EMBEDDING_*`, `QDRANT_VECTOR_SIZE` | client, no network call | `EmbeddingConfigError`, `ValueError` for a bad number |
| `embed(texts)` | texts that are not blank | one vector per text, input order; `[]` for no texts | `ValueError` (blank), `EmbeddingTimeoutError`, `EmbeddingError` (with `status_code`) |
| `dimension`, `batch_size` | none | `int` | none |
| `close()`, context manager | none | none | none |

Checked against the callers' needs: `QdrantStore` refuses a vector whose length is not
`QDRANT_VECTOR_SIZE` or whose values are not finite. The client refuses both first.

## Rules

- One setting for the dimension. A separate `EMBEDDING_DIMENSION` could differ from the
  size of the collection. A model with another dimension gives an error with both numbers.
- One request holds at most `EMBEDDING_BATCH_SIZE` texts (default 32, 1 to 512) and has one
  hard deadline, `EMBEDDING_TIMEOUT` (default 60 s).
- The client does not retry. The Celery task retries.
- A key needs `https`, except for a loopback host. Errors hold no text, key or URL.
- The reply is capped by its expected size. A compressed reply is refused.
- The deadline transport of the LLM client moved to `src/core/http_deadline.py`, and the
  URL check moved to `src/core/net.py`. Both clients use them. The LLM behaviour is the same.

## Tests

`tests/fakes/embeddings.py` is a deterministic OpenAI-compatible server. It is no model:
it hashes word stems. No real model was called. The peak memory of the client with 100
texts and 1024 numbers each is printed by the last test (3.8 MiB, with the fake server in
the same process).

## Open

- The model and its dimension wait for the embedding evaluation. The defaults do not fit
  each other: `nomic-embed-text` returns 768 numbers and `QDRANT_VECTOR_SIZE` is 1024. The
  error names this. Set both values.
- Some models need a prefix for queries and for documents. Add it when the evaluation picks
  such a model.

# Decision: embedding-client

## Overview

`EmbeddingClient` in `src/core/embeddings.py` turns texts into vectors with one
OpenAI-compatible server (`POST <base>/embeddings`). It is a direct integration (ADR-0014).
The client works with any model. The model name, the dimension and the prefixes come from the
settings. The default is EmbeddingGemma 2, the choice of the owner. No evaluation has measured it.

## Contract

| Call | Inputs | Output | Errors |
|---|---|---|---|
| `EmbeddingClient(settings=None, transport=None)` | `EMBEDDING_*`, `QDRANT_VECTOR_SIZE` | client, no network call | `EmbeddingConfigError`, `ValueError` for a bad number |
| `embed_query(query)` | a text that is not blank | one vector | as `embed_documents` |
| `embed_documents(texts)` | texts that are not blank | one vector per text, input order; `[]` for no texts | `ValueError` (blank), `EmbeddingTimeoutError`, `EmbeddingError` (with `status_code`) |
| `dimension`, `batch_size` | none | `int` | none |
| `close()`, context manager | none | none | none |

Checked against the callers' needs: `QdrantStore` refuses a vector whose length is not
`QDRANT_VECTOR_SIZE` or whose values are not finite. The client refuses both first.

## Rules

- **Two calls, no neutral one.** The model needs one prefix before a query and another before
  a document. A wrong prefix gives worse hits and no error, so the caller must say what the text is.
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

- The search quality of the default model for Polish, English and Ukrainian is not measured.
- The model could not be downloaded in the development environment. Only the fake server was used.

# Memory budget

ADR-0011 sets the budget: the whole stack, with the small local model, runs in at most 6 GB of memory.

## Result (2027-01-01)

With the real embedding model and the six laws of `docker/.env.example`, the highest total of one phase was **2.0 GB**, without a language model. The small local model was **not measured**. Room left for it in the 6 GB:

- **About 3.6 GB** if indexing and searching happen at the same time. The two phases were measured separately; the highest value of each service over both adds up to 2.4 GB.
- **About 1.2 GB** if every container reaches its limit (3.98 GB together) beside the embedding server (0.8 GB).

| Service | Indexing the laws, MiB | Law searches, MiB | Compose limit, MiB | Measured as |
| --- | --- | --- | --- | --- |
| celery-worker | 867 | 509 | 896 | PSS |
| embedding server | 707 | 771 | none | PSS |
| app | 53 (idle) | 385 | 512 | PSS |
| s3 | 72 | 80 | 496 | container |
| memgraph | 51 | 51 | 1024 | container |
| postgres | 44 | 48 | 256 | container |
| alloy | 42 | 42 | 192 | container |
| qdrant | 25 | 25 | 384 | container |
| redis | 7 | 6 | 32 | container |
| **Total** | **1868 (1.96 GB)** | **1916 (2.01 GB)** | | |

Other runs of the same phases gave 1.84 GB (indexing) and 1.90 to 2.03 GB (searches). The highest app value was 407 MiB.

The indexing column is the first build, in which two of the six laws did not get their index (see below).

**The worker came close to its limit** of 896 MiB in that build. This is a different measure (PSS on the host, not container memory) and was not tested in the container. The second run, which built no law again and indexed the two missing ones, peaked at 731 MiB.

## Search time

"Law on a date", the 126 questions of `data/eval/law_search.json` (Polish, English, Ukrainian), measured before the legal term glossary was added to the word search.

| What was timed | Load | p50 | p95 | Highest |
| --- | --- | --- | --- | --- |
| One search: query embedding, Qdrant, PostgreSQL | none | 0.20 s | 0.28 s | 0.38 s |
| The same, 1 finished run of 3 (the others stopped on a query over 5 s) | 3 browser users | 0.68 s | 1.12 s | 1.33 s |
| The page, from the click to the result, 2 complete runs of 3 (one search of the third showed nothing within 60 s) | 3 browser users | 1.38 to 1.47 s | 1.74 to 1.98 s | 2.32 s |

The percentile is the nearest rank. This is not the search that ADR-0011 sets a p95 below 3 s for (hybrid search over documents on a reference corpus), and not its hardware, so it neither passes nor fails that target.

**Some query embeddings took longer than the limit of 5 seconds** (`SEARCH_EMBEDDING_TIMEOUT`) under load. The search then goes on with the words only, and shows an error when the words find nothing.

- Of three timed runs of one search under load, one finished. The two others stopped on such a query.
- Of three page runs, one had one search that showed no result within 60 seconds. This is likely the same cause, but it was not confirmed.

## How this was measured

- **CPU:** Intel Xeon at 2.10 GHz, 4 threads, 15 GiB of memory, no swap, a cloud machine. This is **not the reference CPU** (Intel Core i7-7700HQ).
- **Containers:** PostgreSQL, Redis, S3, Qdrant, Memgraph and Alloy ran from the Compose file with their limits.
- **Host:** the app image cannot be built on this machine. The app, the worker (the options of the Compose file) and the embedding server ran on the host. The app and the worker were each held to one CPU core with `taskset`, but had no memory limit.
- **Embedding model:** EmbeddingGemma 2, 8-bit (`onnx-community/embeddinggemma-2-ONNX`, `model_quantized`), in a small ONNX Runtime server with 4 threads that embeds one text at a time. Another server, such as LM Studio or Ollama, can use more memory.
- **Numbers:** a container value is what `docker stats` shows. A PSS value counts each process and its children, with shared pages divided among their users. It includes mapped files, which `docker stats` can leave out. So the total mixes two close measures. A short peak between two samples is missed.
- **Load:** first the worker built and indexed the laws. Then three browser users asked questions on the page while the question set also ran. Written answers were off. The graph was empty and no documents were saved, so Memgraph and the document search are not loaded.

## Indexing the laws

The first build and index of the six laws took 36 minutes (the unit tests ran beside it for the first few). The family code and the act on foreigners got no index: an embedding request passed the default `EMBEDDING_TIMEOUT` of 60 seconds. A second run with `EMBEDDING_TIMEOUT=300` indexed them in 23 minutes. On a computer like this one, set the longer time before the first load.

## What this means

- The limits of the containers add up to 3.98 GB, but the models run outside them.
- The worker can use much more than in the browser tests of CI: two documents of 5,000,000 characters at once peaked at 798 MiB. See [Check health and resources](operations.md#check-health-and-resources).
- Telemetry costs about 0.2 GB: the `alloy` service and more memory in the app and the worker.

## Not measured

- **The small local language model.** It counts inside the budget. Until it is measured, the budget is not shown to be met.
- **The search over documents**, with a corpus of real size, and a rerank model.
- **The reference CPU, and a graph of real size.** Memgraph keeps its data in memory, so it grows with the corpus.

## Measure again

Start the stack, then give the script a command that puts load on it:

```bash
python scripts/measure_budget.py --project law-by-ai -- COMMAND
```

Without a command it samples for `--seconds`.

### With the models, on the reference computer

The models run on the host, for example in LM Studio or Ollama, so `docker stats` does not see them.

1. Connect the models: `LLM_BASE_URL` and `LLM_MODEL` for the small local model, and [the embedding server](operations.md#connect-the-embedding-server). Start the stack.
2. Find the process id of each model server. Give each one to the script, with `--seconds 300`:

    ```bash
    python scripts/measure_budget.py --seconds 300 --process llm=1234 --process embedding=5678
    ```

    The script counts the process and its children (Linux only). In that time import a document, search, and ask questions in the app. On Windows and macOS run the script without `--process`, read the memory of the models in the Task Manager or the Activity Monitor, and add it to the total. A model on a graphics card also uses the memory of the card: note it separately.
3. The total must be at most 6 GB.
4. For the time of a law search, with the six laws loaded and indexed, run this on the host. The Compose file publishes no port of PostgreSQL or Qdrant: publish both in a local override file, and set `POSTGRES_HOST` and `QDRANT_URL` to the host.

    ```bash
    PYTHONPATH=src uv run python scripts/eval_law_search.py --times
    ```

5. Write the result, the names of the models and the CPU into this page.

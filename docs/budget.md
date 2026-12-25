# Memory budget

ADR-0011 sets the budget: the whole stack, with the small local model, runs in at most 6 GB of memory.

## Result (2026-12-25)

The services of `docker/docker-compose.yml` peaked at **1.22 GB**. That is 4.78 GB below the limit.

| Service | Idle, MiB | Peak, MiB | Peak without telemetry, MiB | Limit, MiB |
|---|---|---|---|---|
| celery-worker | 432 | 552 | 477 | 896 |
| app | 56 | 326 | 291 | 512 |
| postgres | 46 | 70 | 59 | 256 |
| memgraph | 62 | 62 | 54 | 1024 |
| alloy | 43 | 60 | not started | 192 |
| s3 | 56 | 60 | 45 | 496 |
| qdrant | 24 | 29 | 20 | 384 |
| redis | 9 | 10 | 5 | 32 |
| **Total** | **728** | **1167** | **952** | **3792** |

- **CPU:** Intel Xeon at 2.10 GHz, 4 threads, a cloud machine. This is not the reference CPU (Intel Core i7-7700HQ).
- **Load:** the 35 browser tests, seven test files at once. The test data is small. The worker of these tests runs without the scheduler (`--beat`), which is one process more in the real stack.
- **Worker:** these numbers are from before its limit rose from 640 to 896 MiB and before it restarted large processes.
- **How:** `docker stats` once a second. The total is the sum of the highest samples. A short peak between two samples is missed, so it is an estimate and no proof.

## What this means

- The limits of the services add up to 3.98 GB, so the services cannot go above that. At least **2.02 GB** is left for the models.
- The worker can use much more than in these tests: two documents of 5,000,000 characters at once peaked at 798 MiB. See [Check health and resources](operations.md#check-health-and-resources).
- Telemetry costs about 0.2 GB: the `alloy` service and more memory in the app and the worker.

## Not measured

- **The small local model and the embedding model are not measured yet.** They run outside this Compose file and count inside the budget. The tests used a stand-in for the embeddings (34 MiB, not in the table).
- **Search latency (p95).** It needs a real embedding model and a reference corpus.
- **The reference CPU, and a graph and an index of real size.** Memgraph and Qdrant keep their data in memory, so they grow with the corpus.

## Measure again

Start the stack, then give the script a command that puts load on it:

```bash
python scripts/measure_budget.py --project law-by-ai -- COMMAND
```

Without a command it samples for `--seconds`.

### With the models, on the reference computer

The models run on the host, for example in LM Studio or Ollama, so `docker stats` does not see them.

1. Connect the models: `LLM_BASE_URL` and `LLM_MODEL` for the small local model, and [the embedding server](operations.md#connect-the-embedding-server). Start the stack.
2. Start the script with `--seconds 300`. In that time import a document, search, and ask questions in the app.
3. At the same time watch the memory of the model processes and note the highest value. On Linux:

    ```bash
    watch -n 1 'ps -eo rss,comm --sort=-rss | head'
    ```

    `rss` is in KiB. On Windows and macOS read it in the Task Manager or the Activity Monitor. A model on a graphics card also uses the memory of the card: note it separately.
4. Add the highest value of the models to the total of the script. The sum must be at most 6 GB.
5. Write the result, the names of the models and the CPU into this page.

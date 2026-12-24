# Load test: memgraph-limit

Date: 2026-12-24. Image: the pinned `memgraph/memgraph:3.15.0` of
`docker/docker-compose.yml`, one CPU, the same hardening. Host: 4 cores, 16 GB,
Linux with cgroup v1, `vm.max_map_count=524288`.

## Result

- **Limit:** container `mem_limit: 1g`, server `--memory-limit=900`.
- **Planned graph** (50,000 laws): 550,000 nodes, 1.7 million relationships,
  measured peak 764 MiB by the server's own count, 739 MiB for the container.
- **Ceiling:** 60,000 laws passed (peak 890 MiB of 900). 75,000 laws did not.
- **Whole stack:** the `mem_limit` of the long-running services adds up to
  2,960 MiB (postgres, redis, s3, qdrant, memgraph, app, celery-worker). This
  leaves about 3.2 GB of 6 GB. The local model, the embedding and rerank models
  and Alloy are not in that sum and were not measured (the memory budget task).

## Assumptions

No link extraction exists, and the size of the corpus is not known. The graph is
synthetic. A real graph with another shape needs another number.

| Item | Value |
|---|---|
| Laws | 50,000 planned ("tens of thousands" in the charter) |
| Articles per law | 10 |
| PART_OF | 1 per article |
| CITES | 2 per article, skewed to a few laws; 1 article in 1000 has 200 |
| AMENDS | 0 to 3 per law; 1 law in 1000 amends 500 |
| REPEALS | 0.3 per law |
| Node properties | `tenant`, `key`, `kind`, `document_id` (36 characters) |
| Edge properties | `tenant`, `document_id` |
| Tenants | shared data only |

For scale: a third-party index of September 2026 lists 97,841 positions in
Dziennik Ustaw and 66,684 in Monitor Polski
([source](https://www.scrapeit.io/government-data-scrapers/isap), not checked
against the official API). 165,000 laws is that upper bound.

## Method

`scripts/memgraph_load_test.py` starts a throwaway container, creates the schema
of `MemgraphStore`, and loads the graph in batches of 5,000 with the same
properties (not through `upsert_node`, one transaction per item is too slow).
It then runs depth 5 `dependencies` calls with 500 rows (CITES, AMENDS,
PART_OF), 300 one at a time and 800 on 8 threads, merges every node again,
takes a snapshot and restarts the server.

```bash
.venv/bin/python scripts/memgraph_load_test.py --laws 50000 --limit-mb 1024 --server-limit-mb 900
```

## Memory by graph size (limit 8 GB)

Peak is the server's `memory_tracked`, the number that `--memory-limit` checks,
the highest value read after a phase. It can miss a shorter spike. Container is
the cgroup usage without inactive file cache, sampled during the phases.

| Laws | Nodes | Relationships | Peak | Container peak | Restart |
|---|---|---|---|---|---|
| 0 | 0 | 0 | 23 MiB | 49 MiB | |
| 20,000 | 220,000 | 682,193 | 402 MiB | 375 MiB | 8 s |
| 50,000 | 550,000 | 1,709,770 | 771 MiB | 761 MiB | 16 s |
| 100,000 | 1,100,000 | 3,436,470 | 1.39 GiB | 1,332 MiB | 33 s |
| 165,000 | 1,815,000 | 5,660,468 | 2.23 GiB | 2,121 MiB | 46 s |

## At the 1 GB container limit

| Laws | `--memory-limit` | Result |
|---|---|---|
| 50,000 | 1024 | passed |
| 75,000 | 1024 | the kernel killed Memgraph during the load (OOM) |
| 75,000 | 900 | "Memory limit exceeded" error, the server stayed up |
| 100,000 | 1024 | killed (OOM) |
| 50,000 | 900 | passed, peak 761 MiB, container 739 MiB |
| 60,000 | 900 | passed, peak 890 MiB, container 872 MiB |

## Queries at the chosen limit

| Laws | One at a time, p95 | 8 threads, p95 | 8 threads, slowest | Failed |
|---|---|---|---|---|
| 50,000 | 0.06 s | 0.23 s | 2.3 s | 0 |
| 60,000 | 0.07 s | 0.22 s | 8.1 s | 0 |

The slowest call at 60,000 laws is near the 10 s default of `MEMGRAPH_TIMEOUT`.

## Limits of this test

- One run for each size.
- `upsert_edge` in parallel with queries, and a delete and rebuild of the whole
  graph, were not measured. The rebuild job does not exist yet.
- Disk: the data volume held about 1 GB at 50,000 laws (snapshots and log).
- To cover all 165,000 positions, use `mem_limit: 3g` and about
  `--memory-limit=2800`. These two values were not run.

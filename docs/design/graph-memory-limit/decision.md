# Decision: graph-memory-limit

## Overview

A load test sets the memory limit of Memgraph, as ADR-0019 asks. The numbers, the
assumptions and the steps are in `docs/evals/graph-memory.md`.

Non-goals: the budget of the whole stack, tuning of queries.

## Decision

`--memory-limit=1280` for Memgraph and `mem_limit: 1536m` for the container.

- The highest peak was 1198 MiB, so 1280 leaves about 80 MiB. The peak came from queries
  just after a bulk load of the whole graph, which the application never does. The settled
  graph with the largest write needs about 1020 MiB.
- The container gets 256 MiB more, for memory that Memgraph does not count and for its files
  in the cache. With equal limits the kernel killed the process.

| Option | Why not |
|---|---|
| Keep 1024 for both | The largest write used 1023 MiB. |
| 2048 | Not needed after the two savings. It takes 512 MiB from the model. |
| Analytical storage mode | Less memory, but no transactions. A reader could see half of a law. |

## Contract

None. No new call crosses a module boundary. `scripts/graph_load_test.py` uses the public
calls of `MemgraphStore` for the schema, the queries and the largest write. It loads the
bulk data with its own statements, because one transaction for each law is too slow.

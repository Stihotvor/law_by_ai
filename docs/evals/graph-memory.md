# Memory of the graph

How much memory Memgraph needs for the planned corpus, and the limit that follows from it.

## Result

| | |
|---|---|
| Graph size | 500,000 nodes and 2,000,000 edges (an assumption, see below) |
| Settled graph, after a restart | 753 MiB |
| Highest peak in the test | 1.17 GiB (1198 MiB) |
| Chosen limit | `--memory-limit=1280`, container `mem_limit: 1536m` |
| Limit before | 1024 for both |

**Does the stack fit in 6 GB?** The services do, the model decides the rest. The limits of
all services that keep running add up to 3472 MiB (2960 MiB before). 6 GiB minus this is
2672 MiB for the operating system, Docker and the model. With 512 MiB for the system, about
2.1 GiB stay for the model. No model is chosen yet, so the whole stack is not proven to fit.
With 4 GB there is no room for a local model next to these limits.

## Assumptions

The size of the corpus is not known. These numbers are an estimate, not a count:

| Assumption | Value |
|---|---|
| Laws in the graph | 50,000 |
| Articles of a law, mean | 9, so 10 nodes for a law |
| `PART_OF` edges | 450,000, one for an article |
| Links between laws | 1,550,000, so 31 for a law. One reference gives two links |
| Types of links | 85 % `CITES`, 13 % `AMENDS`, 2 % `REPEALS` |
| Who is cited | Few laws get most links (Zipf). The most cited law has 107,971 links into it, more than a real law is likely to have |
| Tenants | Shared laws only. A private copy of a law adds its own nodes and edges |

Check the estimate when real laws are loaded: `SHOW STORAGE INFO` gives the memory, and
`scripts/link_report.py extract` the links. The settled graph took about 1.3 MiB for
1,000 nodes with their 4,000 edges, on top of about 95 MiB for the empty server.

## Measured on 2026-12-24

Memgraph Community 3.15.0, 1 CPU, all indexes and the constraint, all node and edge
properties, transactional storage, limits as chosen.

| Step | Time | Resident memory after the step |
|---|---|---|
| Idle, with indexes | | 95 MiB |
| Load of the nodes | 13.9 s | 688 MiB |
| Load of all edges | 52.6 s | 999 MiB |
| Queries from the most cited law, depth 1 to 5, both ways | 0.04 to 0.79 s | up to 1.17 GiB |
| Snapshot | 2.9 s | 970 MiB |
| Publish the most cited law again | 5.9 s | 1.01 GiB |
| Restart, until the server answers | 14 s | 753 MiB |

Memory after a load or a query falls again when Memgraph frees old versions. It does this
every 30 s. So a read or a write just after a big load shows the highest values.

## What the test changed

- **The edge index on `document_id` is gone.** It took about 300 MiB. It served only the
  removal of a document, which now reads all edges and takes 0.9 to 1.6 s.
- **Links into a law are written in parts of 5,000 rows**, in the same transaction. The most
  cited law needed 630 MiB on top of the settled graph before, and 270 MiB now.
- **The limit of Memgraph is below the limit of the container.** With 1536 for both, the
  kernel killed Memgraph. With 1280 and 1536 the graph fits.
- **Compression of properties is off.** It saved about 4 % and made a restart slower
  (36 s, not 17 s).

At 1024 MiB the settled graph and the write of the most cited law also passed, but with
1023 MiB in use. That leaves no room.

## When the limit is reached

Memgraph refuses the query with an error. In one run it also stopped (exit code 134) just
after that. The cause is not known. Compose starts it again, and it reads its data from the volume. The
graph sync tries the document again in the next minute. If this happens again and again,
raise both limits, and keep a gap of about 256 MiB between them.

## Run it again

The script needs an empty Memgraph, so never use the one of the stack. It takes about 90 s.

```bash
docker volume create graph-load-test
docker run -d --name graph-load-test --user 101:103 --cpus 1.0 \
  --memory 1536m --memory-swap 1536m -p 127.0.0.1:7687:7687 \
  -v graph-load-test:/var/lib/memgraph \
  -e MEMGRAPH_USER=load -e MEMGRAPH_PASSWORD=load-test-only \
  memgraph/memgraph:3.15.0 --memory-limit=1280 --telemetry-enabled=false

MEMGRAPH_URL=bolt://localhost:7687 MEMGRAPH_USER=load MEMGRAPH_PASSWORD=load-test-only \
  PYTHONPATH=src uv run python scripts/graph_load_test.py

docker rm -f graph-load-test && docker volume rm graph-load-test
```

`--laws` and `--links` set another size.

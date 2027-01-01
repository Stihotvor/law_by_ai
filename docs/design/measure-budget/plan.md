# Measure memory and search time with the real embedding model

Refs the memory and latency budget issue and ADR-0011. This is not the reference CPU.

## Goal
`docs/budget.md` says how much memory the stack uses with the real embedding model
(8-bit EmbeddingGemma 2) and the six laws loaded, and how long a law search takes.

## Changes
1. `scripts/measure_budget.py`: `--process NAME=PID` (repeatable) adds a program that runs
   outside Docker, such as a model server. Its memory is the PSS of the process and its
   children (`/proc/<pid>/smaps_rollup`), so shared pages count once. A process that is
   gone at the start is an error; one that ends during the run counts like a changed
   container (`--check` fails). Unit tests first.
2. `scripts/eval_law_search.py --times`: print, instead of writing the report, the count, p50, p95 and highest time of
   one `LawWordingSearch` call (query embedding, Qdrant, PostgreSQL). The report file is
   not written.
3. `docs/budget.md`: the new result, how it was run, what is not measured.

## How the run works
The app image cannot be built in this cloud machine (ghcr.io and deb.debian.org are
blocked). PostgreSQL, Redis, S3, Qdrant, Memgraph and Alloy run from the Compose file with
their limits. App, worker (`--beat`, concurrency 2) and embedding server run on the host
and are counted with PSS. Two phases, peak of each reported: (a) the worker builds and
indexes the six laws; (b) browser users search on "Law on a date" while the question set
runs.

## Not in scope
A local language model (written answers stay off), rerank, the reference CPU, the Search
page over documents, a change of ADR-0011's status.

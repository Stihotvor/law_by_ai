# Decision: measure the memory of the stack

## Problem
ADR-0011 names a budget of 4 to 6 GB, and nobody had measured the stack.

## Decision
`scripts/measure_budget.py` samples `docker stats` for each running service of a Compose project while a load command runs. It prints the peak per service, the total, the distance to 6 GB and the CPU. The result is in `docs/budget.md`.

- The total is the sum of the peaks, not the peak of the sum. It never shows less than the real use.
- The limit is 6 GB of 1000^3 bytes, the stricter reading.
- One-shot programs and test runners are not part of the stack (`NOT_SERVICES`).

## Contract (checked against the code)

| Case | Exit code |
|---|---|
| The load ends well, or `--seconds` are over | 0, also above the limit |
| No service of the project runs | 1 |
| The load command fails | 1, after the table |

## Open
- p95 latency of the search, and a run on the reference CPU.
- The small local model and the embedding server.

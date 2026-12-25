# Decision: CI fails above the memory budget

## Problem
Nothing stops a change that makes the stack need more than the 6 GB of ADR-0011.

## Decision
`scripts/measure_budget.py --check` exits with 1 when the sum of the highest samples is above 6 GB. The CI job `smoke-test` starts the whole stack and runs the smoke test through the script. The smoke test is the load, so there is no second run and no new job.

## Contract (checked against the code)

| Case | Exit code | Output |
|---|---|---|
| Total at most 6 GB (6 * 1000^3 bytes) | 0 | table, total and limit |
| Total above 6 GB | 1 | the same, with "ABOVE" |
| Total above 6 GB, no `--check` | 0 | the same |
| The load command fails | 1 | the message names its exit code |
| A container starts or ends in the measurement | 1, without `--check` 0 | the table and a warning that names it |
| No service of the project runs, or no sample worked | 1 | a message |

## Limits
- The `mem_limit` values of the services already add up to less than 6 GB. The step fails when someone raises them or adds a service, and the stack then really uses the memory.
- The smoke test is a light load, and the runner has another CPU than the reference machine.
- The embedding server and the small local model run outside this Compose file, so the step does not count them. `docs/budget.md` says how much memory is left for them.

# Decision: mutation gate for core modules

## Problem
The blocking mutation gate covered the agent packages only. The core modules that validate input had no such check.

## Decision
- The scope adds `src/core/documents.py` and `src/core/answers.py`, each with its own unit test file. More core modules join one by one, each in the PR that brings it to the threshold.
- `scripts/mutation_score.py` checks each entry of `source_paths` alone. One score over all entries hides a small module: the two core modules scored 56.22% on their own before this work, and a score over everything still passed.
- The threshold stays at 97, the same for agents and core. This is an assumed owner decision.

## Contract (checked against the code)

| Call | Input | Output | Errors |
|---|---|---|---|
| `mutation_score.py [mutants_dir [pyproject]]` | the `*.meta` files of mutmut, `[tool.mutmut] source_paths` | one `PASS` or `FAIL` line per entry | exit code 1 when an entry is below the threshold, has no mutants, or when the scope is empty |
| `core.answers._check_text(..., required=False)` | as before | none | as before; only the default is new, so that callers do not repeat it |

mutmut accepts a single file in `source_paths` and writes its result to `mutants/<path>.py.meta`.

## What survives
Local run over the whole scope: `src/agents/fetch` 3352 of 3446 (97.27%), `src/agents/bureaucracy_assistant` 271 of 271, `src/core/documents.py` 121 of 121, `src/core/answers.py` 129 of 130 (99.23%).

One mutant in `src/core/answers.py`: the default value of `limit` in the `AnswerStore.list_for_user` protocol. A protocol method has no body, so no test can reach it.

Four mutants changed `required=False` to `required=None`, which means the same. The new default value removes that code instead of excluding it.

## Alternatives
- One score over all entries: hides weak modules, see above.
- A lower threshold for core: refused, the threshold only goes up.
- All of `src/core/` at once: several modules are far below the threshold, so the gate would be red from the first day.

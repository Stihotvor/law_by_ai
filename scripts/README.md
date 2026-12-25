# Scripts

Operational and development scripts (e.g., running evaluations,
dev helpers). Not part of the installed packages.

- `link_report.py` — links between laws: report, sample for the owner, precision
  (`docs/evals/law-links.md`)
- `measure_budget.py`: peak memory of each service of a running stack, and the total
  (`docs/budget.md`). Needs Docker.
- `memgraph_load_test.py`: loads a synthetic legal graph into a throwaway Memgraph
  and reports its memory. Needs Docker.

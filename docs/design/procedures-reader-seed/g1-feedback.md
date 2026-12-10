# G1 feedback, round 1 (owner, 2026-12-10)

Rules for the rewrite of `specs/T1.md` to `specs/T4.md`. The technical content stays. Only the form changes.

1. No pointer codes in a spec. Remove `R1`, `C2`, `E5`, `G2`, `M3`, "decision item 7" and the like. Say the fact in plain words in place of the code. A spec must make sense without the other files.
2. Explain each domain term at first use. "Seed": the 3 starter procedure files in `data/procedures/` (PESEL, residence card, tax ID), which are loaded into the database. "Seed principal": the system admin identity `system:seed` that does the load. "Revision": one saved version of a procedure. "Update time": the time of the latest revision of that procedure (`procedure.updated_at`).
3. Use "can" for a user capability, not "must". Example: "a user can read the procedures".
4. Acceptance criteria: no fenced code block. Plannotator does not render a `gherkin` fence. Write each scenario as a `### Scenario: <name>` heading, followed by a plain list:
   - **Given** ...
   - **When** ...
   - **Then** ...
   - **And** ...
5. Definition of Done: concrete items only. No "the done_when check passes", no "no OPEN item remains", no "pass or skipped". List:
   - each file that is created or changed, with what it now holds,
   - each test file and the scenarios that it covers,
   - the exact commands with the expected result. The quality gate includes the tests: `.venv/bin/ruff check`, `.venv/bin/ruff format --check`, `.venv/bin/pyright`, `.venv/bin/pytest -m "not integration"` (all pass, 0 findings). Add the integration test command where the task has an integration test. Add the coverage and mutation gates of CONTRIBUTING.md.
   - for T3 and T4, the manual check on the Docker stack, with the expected log line or screen.
6. Write in simple technical English: short sentences, active voice, one term for one thing.

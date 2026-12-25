# Code review: procedures-reader-seed

Verdict: PASS WITH WARNINGS. Scope: 18a3bd8..HEAD (branch against main).

## Layers
- Gate: pass (ruff check, ruff format, pyright, unit tests). The lock check passes outside the sandbox. In the sandbox, uv cannot write its cache.
- TDD order: pass. The check covered 4 source commits in 8 commits.
- Structure: reviewed per wave. The step heading mismatch was resolved by a spec change at the owner's decision. The stale table after an upload was fixed.
- Security: no critical or high finding.
- Performance: no critical or high finding.
- Integration suite: 364 passed and 4 skipped on a clean DB. e2e: 6 of 6 passed.

## Warnings and why each one stays
1. Medium, then low: the selectbox option label shows the admin-written title (`src/ui/pages/procedures.py`, `_select_slug`). The Streamlit 1.66.1 docs give Markdown rules for the widget label and help text, but not for option labels from `format_func`. The finding is not confirmed. Only an admin can write titles. Follow-up: add a browser check, or reject Markdown characters in titles.
2. Low: the seed overwrite guard reads only the actor of the latest revision. An admin upload of identical content writes no revision. A check-then-import race is also possible. Only integrity is at risk, and an admin must be involved. Follow-up.
3. Low: the guard depends on `system:seed` never being a user email. Follow-up: add a test that email validation rejects it.
4. Low: YAML aliases can expand memory (`src/core/procedures/parse.py`). The parser is older than this branch, and only an admin can reach it. Follow-up: reject anchors and aliases.
5. Low: no audit log line for uploads or seed overwrites. Follow-up.
6. Low (performance): the admin page runs a few queries on each rerun, and the seed runs one query per file. Accepted at the current scale.

## Not run
- Mutation testing runs in CI only.

## Other notes
- Two separate in-memory procedure repository fakes now exist (`tests/fakes/procedures.py` and `tests/unit/bootstrap/fakes.py`). Follow-up: merge them.
- Each local integration run leaves `admin_action_audit` rows, so a second run on the same dev DB fails the migration round-trip tests. This existed before the branch. Follow-up.

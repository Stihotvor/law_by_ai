# A bound for get_recent_changes

**Requirement.** One call must not load every readable text.

**Decision.** A `limit` argument, 1 to `MAX_RECENT_CHANGES` (100), default 100. No app page calls the
method, so no caller changes.

**QA.** `tests/integration/plugins/test_postgres.py`: the bounds and the row count. Passed.

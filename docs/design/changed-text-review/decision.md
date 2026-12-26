# A changed text loses its approval

**Requirement.** An approval is for one text. `save_document` and `update_document` must send a
document back to `needs_review` when its text changes, as `upsert_document_by_source_url` does.

**Decision.** Both calls compare `core.content_hash` of the old and the new text. A change of spaces,
of the title or of other fields keeps the status.

**QA.** `tests/integration/test_document_upsert.py`: both calls, a changed and an unchanged text.
Passed.

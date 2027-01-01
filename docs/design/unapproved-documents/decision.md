# Decision: users see approved documents only

## Problem
A `user` could list, open and compare documents that still wait for review. Unreviewed legal
text can be wrong. Search, Ask, similar documents and related laws already used approved
documents only. The owner decided to hide the others. This replaces the line "A `user` sees
`needs_review` rows" of the Documents page design.

## Rule
| Page | `user` | `admin` |
|---|---|---|
| Documents | Approved documents only, no status filter, "Document not found." for a direct link | Everything |
| Changes, Documents tab | Entries, versions and differences of approved documents only | Everything |

## How
- The pages decide from the role. A `user` gets `status="approved"` in `list_documents` and
  `approved_only=True` in `list_document_sources`, `list_versions`, `list_changes` and `diff`.
  An opened document that is not approved counts as missing.
- The default of `approved_only` is off, so background jobs and admin code read every row.
- This is a page rule, like the other role rules. Row level security does not change, and
  there is no migration.

## Effects
- A fetch that brings a new text sends a document back to review. Users lose it until an admin
  approves it again.

## Not covered
- The history of an approved document can hold an older text that was never approved.

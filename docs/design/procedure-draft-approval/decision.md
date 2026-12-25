# Draft and approval state of a procedure

## Goal
A wrong upload does not reach readers. An admin approves a draft before it is current.

## Decision
- A revision is `draft` or `approved`. An upload always makes a draft. The default of the column and of
  `save` is `draft`, so a writer that forgets the state cannot publish.
- `procedure` and `procedure_step` hold the newest approved revision. `procedure.revision` is NULL while a
  procedure has drafts only, and then no read returns it. The reader queries did not become slower: they
  still read these two tables only.
- The next number is the newest revision plus one, under the row lock. An approval of a draft that is older
  than the current revision marks it and does not make it current: the newest approved revision wins.
- An approval is one transaction. The CHECK constraints of the steps run at the approval. If one fails, the
  revision stays a draft.
- **Who may approve (owner decision, 2026-12-25):** any admin, also the uploader, because a small tenant can
  have one admin. `may_approve(approver, uploaded_by)` in `core/procedures/service.py` is the only place that
  decides it. A second-admin rule is one more condition there. The refusal already has its own error and its
  own message on the page. The user docs and the tests that approve their own upload change with the rule. A
  tenant with one admin then needs a second one.
- The page binds a click on "Approve draft" to what the admin saw: the draft, its upload time and the current
  revision. If one of them changed, the click is lost and the page shows the new comparison. The page reads
  them right before the approval, not in its transaction, so a change in that moment is not seen. The service
  checks only the slug and the number.
- The seed approves its own files at import (`approved_by` is `system:seed`). A new stack must have procedures.
  This is not the owner review of the text.

## Append-only
`lawbyai_app` gets UPDATE on `state`, `approved_by` and `approved_at` only. It still cannot change content,
actor or time, and cannot delete. A trigger refuses any change of these three columns once a row is approved.
Rejected: a separate insert-only approval table. The issue asks for a state column, and each read would need
one more join.

## Contract (checked against the code)
| Call | Output | Errors |
|---|---|---|
| `ProcedureService.import_procedure_bytes(data, source)` | `ImportResult` with `state` | `PrincipalRequiredError`, `ProcedureValidationError`, `ProcedureStoreError` |
| `ProcedureService.approve_revision(slug, revision)` | the approved `RevisionInfo`. Already approved: the same row, unchanged | `PrincipalRequiredError`, `ApprovalRefusedError`, `ProcedureNotFoundError`, `ProcedureStoreError` |
| `ProcedureService.list_drafts()` | up to 100 `PendingDraft`, newest first, only drafts newer than the current revision | `PrincipalRequiredError`, `ProcedureStoreError` |
| `ProcedureService.get_procedure(slug)` | the newest approved revision or `None` | `ProcedureStoreError` |
| `ProcedureRepository.save(..., approved=False)` | `ImportResult` | `ProcedureStoreError` |

An upload that equals the newest revision writes nothing and keeps the state of that revision.

## Migration
`c9e1f4a7d230` follows `a4c7e2d95b18`. Every existing revision becomes `approved` with no approver, because it
was live. The downgrade stops while a draft exists.

## Known limits
- There is no reject or delete. An abandoned draft stays in the list until a newer revision is approved.
- The seed skips a procedure whose newest revision comes from an admin, also when it is a draft. So an
  abandoned draft also stops the updates of that starter procedure. An approval of a newer file, or an upload
  of the seed file, replaces its content, but the admin stays the owner.
- Like every write to these tables, the approval is guarded by the service, not by the database.

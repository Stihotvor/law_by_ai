# View and compare old procedure revisions

## Goal
An admin sees the content of one old revision and the difference between two revisions.

## Decision
- The page shows the content as YAML and the difference as a unified diff of the two YAML texts. YAML
  is the format that the admin uploads, so the shown text can be uploaded again to restore a revision.
- The YAML has no line folding. An edit of one step text is one removed and one added line.
- The page reads content only after the admin chooses a revision. The history still lists at most 100
  revisions, and only listed revisions can be chosen.
- Content is shown with `st.code`, never as Markdown. Logs and error messages hold the class name of
  an error only.

## Contract (checked against the code)
| Call | Output | Errors |
|---|---|---|
| `ProcedureService.get_revision(slug, revision)` | `RevisionDetail`: revision, actor, time, `procedure` | `PrincipalRequiredError` before any read, `ProcedureNotFoundError` for an unknown slug or revision, `ProcedureStoreError` |
| `ProcedureService.diff_revisions(slug, old, new)` | diff text, empty for equal content | the same, and `ValueError` when `old == new` (the page never sends this) |
| `ProcedureRepository.get_revision(slug, revision)` | `RevisionDetail` or `None`. The only method that returns `content` | `ProcedureStoreError`, also for stored content that fails validation |
| `revision_yaml(detail)` | YAML that `parse_procedure_yaml` accepts | none |

A row from before schema version 2 has no `aliases` and no `text_pl` key. The model defaults fill them,
and the YAML leaves them out again.

## Not built
A restore button. Draft and approval state is a separate task.

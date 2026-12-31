# Delete one saved checklist

## Problem
On the Ask page a user can only erase everything ("Erase my data"). One saved answer or one
saved checklist cannot be removed.

## What the user gets
- Each history entry (answer or refusal) has "Delete". It removes that answer and its
  citations. If it was the user's last answer for that procedure, the ticks of the procedure go too.
- Each entry under "Saved checklists" has "Delete checklist". It removes the ticks of that
  procedure only. Answers stay in the history and have their own "Delete".
  The checklist shown at the top of the page has the same button when it has ticks. A procedure
  that is no longer readable shows no saved checklist; deleting its history entry still works.
- The confirm text of a history entry says that the ticked steps of the procedure are deleted too
  when it is the last answer for it.
- Both need a second click ("Confirm" or "Cancel"). There is no undo, and the text says so.

## Design
- `AnswerStore.delete(answer_id, user_id) -> bool`: one transaction. Delete the answer where
  id, user and tenant match, returning its procedure slug. Citations go by the FK cascade.
  When a row went, it had a slug and no other answer of this user has that slug, delete the
  user's ticks of every revision of the slug. A missing or foreign answer returns `False` and
  changes nothing.
- `ProgressStore.clear(user_id, slug)`: delete the user's ticks of one procedure in the tenant.
- The tenant comes from the tenant context only (`PrincipalRequiredError` without one). The user
  id comes from the signed-in user. RLS stays as the second guard. No migration: the app role
  already has DELETE on both tables.
- UI: `ui/components/delete_item.py` holds the two-click confirm. The open question is bound to
  (user id, item) in the session. After a delete the page drops the checklist kept in the
  session only when it is the same procedure, and reruns. Every query, also the "other answer"
  check and the tick delete, filters by tenant and user.
- Log: the kind of item and, for an answer, whether a row went. No question, title or slug.

Known limit: two tabs that delete the last two answers of one procedure at the same moment can
both keep the ticks. They then still show under "Saved checklists" and can be deleted there.

## Tests first
- Integration (PostgreSQL): delete removes answer and citations; ticks stay while another
  answer uses the procedure and go with the last one; another user and another tenant get
  `False` and lose nothing (answers and ticks, same slug); the same user id in another tenant if
  the schema allows it; a refusal or an answer without a slug leaves all ticks; a failed tick
  delete rolls back the answer delete; no tenant raises; `clear` leak test.
- UI page tests: confirm and cancel, failure text, the pending question is per user,
  an unrelated session checklist survives, tick boxes do not re-save after a delete.
- Browser test (runs in CI): delete one history entry.

Approved by an Opus architect agent in place of the owner, with the changes above folded in.

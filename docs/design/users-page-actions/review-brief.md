# Review brief: users-page-actions

Mode: BRAINSTORM. Reviewers: egm-design, egm-zoom-out, egm-codebase-details (all completed). Findings are deduplicated. Line numbers come from the reviewers and are not re-checked by the synthesizer. Verify before editing the design.

Verified by all reviewers (no action): Alembic head `a8d3f6b21c09`; the session trigger fires on `is_active, password_hash` (77985ac8fa22:68-77); audit CHECK holds 2 names, column `String(32)`, six new names fit (c4a91e7f2b58:41,134); the last-admin trigger already fires on a `role` change with 23514 and `trg_users_last_admin` (c4a91e7f2b58:61-82); `_session_user` re-reads the row and `session_version` (auth.py:234-241); `valid_role` exists (rbac.py:23,40); the no-op `UPDATE ... WHERE role <> :new` does not bump the version.

Totals: Blocker 0, Major 8, Nit 12.

## Major

### M1. Check order contradicts itself
- Claim: requirements.md:58 (tenant, not found, self, role "at the service", actor, last admin), decision.md:33 (service checks role after actor), decision.md:34 (store checks role after self), brief.md:26 (service refuses self before any lock, but decision.md:33-34 puts self only in the store).
- Evidence: `_actor()` runs first in every service method (service.py:127). The store raises not found, then self (user_store.py:299-301).
- Fix: write one order in the port docstring, service and store. Suggested: service checks tenant, actor, self and `valid_role`, then calls the store. The store re-checks not found, self and role as defence in depth. Reword requirements.md:58. Give the store re-check its own error class, or drop it.

### M2. Last-admin refusal is unreachable through the service
- Claim: requirements.md:37 and :57 (the second concurrent demotion "sees one admin and is refused"); decision.md:34 reuses `_lock_admins_or_refuse`.
- Evidence: user_store.py:105-108. The helper requires the actor in the locked active-admin set, and the self check comes first, so the set holds at least 2 rows and `len(locked) <= 1 and user_id in locked` cannot be true. The race loser is no longer an admin and gets `PrincipalRequiredError`, not `LastAdminError`. The page message "Cannot remove the last admin." is then dead code. The same holds for the existing deactivate flow.
- Fix: restate both claims. The actor-in-set check is the real guard. Test `LastAdminError` only through the trigger backstop (stale or non-admin actor, or a forced 23514). Decide whether the new method keeps `LastAdminError`. Do not promise it as a user-visible result.
- Note: this reasoning comes from one reviewer. Confirm by reading user_store.py:100-110 before relying on it.

### M3. "Active admin" is not what the store reads
- Claim: decision.md:34, "if the target is an active admin and the new role is not admin".
- Evidence: `_read_target_role` returns only the role (user_store.py:66-72). `deactivate_user` branches on `role == "admin"` and relies on `user_id in locked` (user_store.py:107, :302). An inactive admin falls out of the locked set.
- Fix: reword to "target role is admin; the helper's `user_id in locked` test decides", or add a `(role, is_active)` read. Add the test "demote an inactive admin through the service" (listed in requirements.md:60, missing from the test list).

### M4. Activate and promote have no defined lock path
- Claim: decision.md:34, activate does "actor lock, target lock".
- Evidence: `_lock_target` is documented for role user (user_store.py:111-114). The actor-then-target order differs from the id-ordered admin-set lock.
- Fix: state that `set_role` to `admin` and `activate_user` use `_lock_actor` + `_lock_target` (update the lock docs). Only an admin demotion takes the admin-set lock. Note the lock-order deadlock check against a concurrent deactivate, and that existing code already mixes these orders.

### M5. Confirm state omits the target role
- Claim: brief.md:29 and decision.md:35, `CONFIRM_KEY = (action, user_id)` with panel text derived from the row.
- Evidence: users.py:160-195. The panel is rebuilt from the fresh list on each rerun. Admin A clicks "Make admin" on X, another admin changes X, and A's Confirm can apply the opposite change.
- Fix: store `(action, user_id, new_role)`. Drop the state when the current role already equals `new_role`. Confirm sends the stored role, never one recomputed from the row. If you keep render-time derivation, say so and specify the success flash for a role no-op.

### M6. 23514 mapping is too broad
- Claim: decision.md:34,47, "SQLSTATE 23514 maps to LastAdminError".
- Evidence: the audit CHECK `ck_admin_action_audit_action` also raises 23514 (c4a91e7f2b58:142-144). The trigger raises 23514 with constraint `trg_users_last_admin` (:73). `deactivate_user` has no IntegrityError handling today (user_store.py:296-316), so requirements.md:48 reads as if a mapping exists.
- Fix: map only (sqlstate 23514, constraint_name `trg_users_last_admin`), like `_is_duplicate_email` (user_store.py:51-55). Wrap only the role UPDATE, not `_record_action`. Re-raise everything else. Say the mapping is new. Add a race test for it, because the non-locking role read (user_store.py:66) can go stale and this mapping is the real fallback.

### M7. Inactive-user role path is inconsistent between layers
- Claim: requirements.md:60, service and store allow a role change on an inactive user; the page hides the button.
- Evidence: such a change bumps the session version and writes a `promote_user` or `demote_user` row, so a script could silently promote a hidden inactive user.
- Fix: prefer a `WHERE is_active` guard in the store that returns `False`. Otherwise document and test it in the service docstring.

### M8. Scope claim conflicts with required test changes
- Claim: requirements.md:8 puts "any change to create and deactivate behaviour" out of scope.
- Evidence: decision.md:35 changes the last-admin text and the `CONFIRM_KEY` type. Existing tests pin the old text (tests/unit/ui/test_users_page.py:503), the str value (:610, :645) and the key name (:53).
- Fix: list these test updates in the implementation section. Decide whether to rename `CONFIRM_KEY` (the value `users_confirm_deactivate` becomes misleading).

## Nit

- N1. Invalid role maps to `UserCreateRefusedError`, and the page shows "Cannot create this user." (decision.md:33, users.py:59). Add `InvalidRoleError` or a neutral message.
- N2. `_lock_admins_or_refuse` text is hard-coded (user_store.py:108, users.py:63,83). The page maps by class, so a message parameter (decision.md:34) is YAGNI. Drop the parameter and fix the wording.
- N3. `_COLUMNS` and `_WIDTHS` are zipped with `strict=True` (users.py:217, :66). Change both together or the page raises `ValueError`. Say so in decision.md:35.
- N4. Button keys are per user id (users.py:165,172,191). Two actions per row collide on `confirm_{id}` and `cancel_{id}`. Use `confirm_{action}_{id}` and a distinct role-button key such as `setrole_{id}`.
- N5. Add to the migration test: the trigger definition after upgrade (`UPDATE OF is_active, password_hash, role`) and the old one after downgrade (tests/integration/test_users_login_store.py:261-277), and that an `is_active` update with an unchanged role bumps exactly once (three OR terms).
- N6. `NOT VALID` then `VALIDATE` (requirements.md:49, decision.md:30) gives no benefit. ACCESS EXCLUSIVE is held until commit and the audit table is small. Use a plain drop and add. Keep `lock_timeout`.
- N7. Downgrade count: use `action NOT IN ('create_user','deactivate_user')` (this includes `reset_password`, which the CHECK allows). Run the count after `NO FORCE` and before the CHECK rewrite (c4a91e7f2b58:104-110). State that FORCE is re-applied on success. The downgrade must restore the old trigger body (77985ac8fa22:68-77) and drop the new trigger first.
- N8. Generalise `_set_inactive` (user_store.py:117-126) to `_set_active(session, user_id, tenant, active)` for `activate_user` instead of a second helper (brief.md:18, Option A).
- N9. Service INFO log (service.py:140-145) records only `changed` for `set_role`. Add `role=<new role>` so promotion and demotion are distinguishable. The "Database error" fallback should log the exception class only (users.py:86).
- N10. `docs/migrations.md` probably lists commands, not revisions. Verify, or drop the "one line if the file lists revisions" task.
- N11. `reset_password` is pre-added to the CHECK (requirements.md:46) as a speculative step. It was the owner's call, so keep it. The migration test must assert exactly six names (requirements.md:39).
- N12. The `AdminActionAudit` ORM model has no audit CHECK (tenant_models.py), so no model change is needed. No action.

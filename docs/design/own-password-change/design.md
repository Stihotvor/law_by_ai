# Change your own password

## Need
Only another admin can set a password today, and an admin cannot set their own. A signed-in
user sets a new one after typing the current one. Every other session of the user ends.

## Plan
- A new page `Account` for every signed-in user (`src/ui/views/account.py`): current password,
  new password, new password again.
- `core.users.change_own_password` takes no user id. The user comes from the request principal
  and the tenant from the context, like `erase_own_data`.
- Order: own row, password rule and "differs from the current one" (not counted), throttle,
  check of the current password, throttle reset, hash, store.
- The store updates only while the hash is still the one that was checked, so a reset by an
  admin in between wins. The session version trigger ends the other sessions.
- The page that made the change stays signed in: it takes the new session version and writes
  the cookie again.

## Choices
- The throttle is the one of the admin step-up (`user:stepup:<user id>`, the login limits).
  Both check the same password, so two counters would double the guesses.
- The audit row is `reset_password` with the actor as the target. No admin can reset their own
  password on the Users page, so the pair is unambiguous and needs no migration.
- A wrong current password does not count for the login lock, so a person with an open session
  cannot lock the account for the login form.

## Known limit
Another tab of the same browser still holds the old session version. Its next action signs it
out and deletes the shared cookie, so the changing tab must sign in again after a reload. This
fails closed; sign-out of a revoked session always worked this way.

## Tests
Unit tests of the service and the page, an integration test against PostgreSQL (sessions,
audit, another tenant, a changed hash, no tenant), and one browser test with two sessions.

# Demo seed

## Goal
A demo-ready local stack of the five working pages with sample data and one start
command. No new product feature.

## Decision
- `scripts/seed_demo.py` finds the admin that the init service made from `INIT_ADMIN_*`.
  In the admin tenant it creates one regular user, `demo.user@example.com`, with a random
  password. The script prints the password once and never stores it.
- It saves 8 shared documents (no tenant) through `PostgreSQLStore.save_document` and
  approves 4 of them through `approve` with the admin principal. 4 stay in `needs_review`.
  One has an https source link. Each source name starts with `DEMO DATA - `.
- Each document id comes from a fixed UUID5 of its slug. A rerun updates the same rows,
  keeps their status, creates no user and prints no password.
- The demo runs in its own Compose project (`law-by-ai-demo`), because the test suite writes
  rows into the default database volume.
- The runtime image holds no `scripts/`. A compose service `seed-demo` in the `demo`
  profile mounts `scripts/` read-only and runs `seed_db.py`, then `seed_demo.py`. `up`
  never starts it.

## Alternatives
- Put the seed in `src/bootstrap` and run it from the init service. It would put demo
  data in every production start. Rejected.
- Use `docker compose exec app`. The app service has no `INIT_ADMIN_EMAIL` and no
  `scripts/`. Rejected.

## Limits
- The script runs only when `DEMO_SEED=1`. The compose service sets it. A hand run against a real
  environment stops with a message.
- A document that an admin rejected stays rejected: the seed skips its source URL.
- The user is created after the documents, so a failed document step does not use up the
  one-time password.
- `seed_db.py` runs before `seed_demo.py`, so it writes the procedures even when there is no
  admin.
- A lost demo password needs an admin reset on the Users page.
- The seed uses the store's seed-only `create_user`, which writes no audit row. An audit
  row for seed users is a follow-up.

## Tests
- Unit: pure parts and call order with a fake store (`tests/unit/scripts`).
- Integration: the real store on a scratch database, run twice
  (`tests/integration/test_seed_demo.py`).
- Click-through of the five pages as admin and as the demo user on the documented stack.

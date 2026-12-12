# AFK report: users page actions (issue 315, PR 1 of 2)

Start: 2026-12-12 12:32 (+01:00). End: 2026-12-12 15:50. Result: the PR is open as a draft and is not merged. Two checks could not run in the unattended session (see Blockers).

PR: https://github.com/Stihotvor/law_by_ai/pull/320 (draft, `Refs #315`). Branch: `feature/315-users-page-actions`.

## What was delivered
- Migration `845ec83746a4`: audit CHECK with six action names, session trigger also on `role`, lock order `users` then audit table, downgrade stops when new action rows exist.
- `activate_user` and `set_role` in the port, the service and the PostgreSQL store, with `SelfRoleChangeError` and a last-admin backstop (SQLSTATE 23514 on `trg_users_last_admin`).
- Users page: Activate on inactive rows, "Make admin" or "Make user" with a Confirm step, pending state `(action, user_id, new_role)`.
- Reset password is PR 2 and stays on issue 315 (owner decision in the issue comment).

## Phases
| Phase | Result |
|---|---|
| plan | requirements, brief, decision, tasks T1 to T4, specs, 2 review rounds |
| build | T1 to T4 done, one commit each, plus one QA test commit |
| verify | gate, G2 agent reviews, QA results, draft PR, follow-up issues |

## Review verdicts (effort high: migration, auth, tenant data)
| Review | Verdict | Notes |
|---|---|---|
| G1 solution-architect (opus, high), round 1 | BLOCK, fixed | impossible trigger-refusal test, fake location, breaking page tests, a contradicting scenario |
| G1 dba (opus, high) | BLOCK, fixed | lock order users then audit, store-level actor tests, trigger scenario dropped |
| G1 egm readiness, egm design | 0 blockers | fake location fixed |
| G1 solution-architect, round 2 | BLOCK, text only | three stale lines fixed, checked by grep and the artifact checker, no round 3 (cap 2) |
| Per-wave py-reviewer | 4 findings, all fixed | head-pinning test, real login test, old-cookie test |
| G2 code-reviewer | WARN | no critical or high. It had no shell, so the gate was run by the lead |
| G2 review-security | PASS | two LOW notes (see follow-ups) |
| Architect on the e2e gap (opus, high) | do not merge | draft PR and wait for the owner |

## Decisions
- Scope: PR 1 holds the migration, activate, set role, page. Reset password is PR 2 (issue comment of the owner).
- Own role change is refused. The trigger carries the session bump for `role`. No `ck_users_role`.
- Role button on active rows only, and the store updates active rows only. Activate has no confirm step.
- The 23514 mapping is defence in depth only, because the actor lock keeps one admin in the set. A deadlock with a stale read is an accepted risk.
- The Docker integration tests are covered by CI only. The AFK limit is logged in `afk-log.md`.

## Gates and QA
- ruff check, ruff format --check, pyright, bandit: pass. pip-audit and the mutation gate were not run locally (the mutation scope does not cover the changed files).
- Unit tests: 3367 pass. Changed-line coverage 99% (floor 90%).
- QA (54 cases): see `qa/results.md`. After the extra tests, 34 pass, 0 fail, 19 not run (Docker or e2e), 1 with no test (the 20-run concurrency case).
- CI: first run had not reported when this report was written. Auto-fix is on for the PR.

## Blockers
- `scripts/e2e.sh` and the Docker integration suite cannot run here: the compose file reads the docker env file, and the sandbox denies it. The project rule asks for `scripts/e2e.sh` when `src/ui/` changes. Not bypassed. The new e2e case is unrun.

## Follow-ups
| Issue | Board | Reason |
|---|---|---|
| https://github.com/Stihotvor/law_by_ai/issues/321 | todo | run e2e and integration checks, then merge PR 320 (owner decision) |
| https://github.com/Stihotvor/law_by_ai/issues/322 | todo | race test, log action name, rate limit decision |
| PR 2 of issue 315 | stays on 315 | reset password with its own throttle key prefix |

## First decision for the owner
Run `scripts/e2e.sh` on the branch (recommended), then mark PR 320 ready and merge after `integration-test` passes. Issues 301, 302 and 303 were not started: the approval covered issue 315 only.

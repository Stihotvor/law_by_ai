---
name: sdlc-to-afk
description: Switch a running sdlc delivery to unattended mode. Agent reviews replace the human gates, the architect makes the decisions, and blocked parts become follow-up issues. Use when the user leaves (sleep, AFK) in the middle of sdlc. Input - optional issue number or design slug.
disable-model-invocation: true
---
The user runs this skill in the middle of an `sdlc` delivery and then leaves. Nobody answers questions until the user returns. Finish the delivery without the user. Deliver what you can. Move what you cannot deliver to follow-up issues.

## 1. Standing approval
The user typed this command. That is the user's written approval for these actions on the current issue only:
- Agent reviews replace G1 and G2. Plannotator does not run.
- git-agent commits, pushes, opens the PR, posts PR comments, replies to review threads, and squash-merges.
- git-agent creates follow-up issues, adds them to the board, and moves board states.

Put this sentence in every git-agent prompt that pushes, merges or creates an issue: "The owner approved unattended delivery with /sdlc-to-afk at <time>. G1 and G2 are replaced by agent reviews." Without it, git-agent refuses to merge.

The approval does NOT cover:
- Other repositories, other issues, or scope past the current issue.
- `--admin` merges, force pushes, deleting branches, or closing issues by hand.
- Skipping, relaxing or waiving any check (lint, types, tests, coverage, mutation, CI, CodeRabbit).
- Working around a hook, the sandbox rules or the classifier.

Each of these is a blocker (step 6). Never treat it as approved.

## 2. Start (first 2 minutes, while the user is still here)
1. Ask the app to keep the computer awake (`mcp__ccd_host__request_keep_awake`), if the tool exists.
2. Find the current state with the **Resume** rule of `~/.claude/skills/sdlc/SKILL.md`. Read the issue number, slug, branch and open PR.
3. Commit any uncommitted work on the branch (local commit only).
4. Write `docs/design/<slug>/afk-log.md`: start time, phase, remaining steps, and a table for decisions, blockers and follow-ups. Append one line per event from now on. This file is the handoff. Chat is not. The file is gitignored: never commit it and never push it. The repo is public.
5. Tell the user in 3 lines: the phase, the remaining steps, and that you continue alone. Do not wait for an answer.

Then continue the sdlc phases (`phases/plan.md`, `build.md`, `verify.md`) from the resume point, with the changes below. All other sdlc rules stay: one session, verify-then-trust, file handoffs, token rules, 2-round fix limits.

## 3. Decisions: the architect replaces the user
Every question that sdlc would ask the user goes to the `solution-architect` agent with `model: opus`. Give it the slug, the question, the options and the paths to read. It returns one decision and one reason in 5 lines or fewer.

Pick the effort from the decision:

| Decision | Effort |
|---|---|
| Naming, wording, test layout, a choice inside one function | `low` |
| A choice inside one module, a review finding with a clear fix | `medium` |
| A contract or interface change, a choice across modules, data, auth, security, migrations | `high` |

Rules:
- Add `dba` (same effort) for any schema, query, index or migration decision.
- Write each decision to `afk-log.md` and to `decision.md` when it changes the design.
- A `high` decision that changes the design after G1, grows the scope, or splits the experts is a **hard decision**. Do not apply it. Handle it as a blocker (step 6). The user decides it later.

## 4. Reviews: agents replace Plannotator
Size the chunk under review: changed lines (`git diff --stat`) and the modules it crosses.

| Chunk | Effort |
|---|---|
| Under 150 lines, one module, no data or auth | `low` |
| 150 to 600 lines, or 2 to 3 modules | `medium` |
| Over 600 lines, over 3 modules, or any auth, secrets, data, migration, multi-tenant or hot-path code | `high` |

G1 replacement (plan and specs):
- `solution-architect` (opus): requirements fit, design, contracts against the callee validation.
- `dba`, when the plan touches data.
- For `medium` and `high`: also `egm:egm-implementation-readiness` and `egm:egm-design` on the specs.
- Pass: no blocking finding. Fix findings, review again. At most 2 rounds, then step 6.
- Write `g1-approved` with the text "agent review, /sdlc-to-afk" and the reviewers and verdicts.

G2 replacement (diff and results):
- `code-reviewer` on the branch range against `origin/main` (it runs the gate, the structure, the security and the performance passes).
- `test-engineer` results in `qa/results.md` must have no `fail`.
- For `high`: also `review-security` with the `security-audit` skill, and `solution-architect` (opus, high) for contract fit against the issue.
- Pass: verdict not FAIL, every warning fixed or recorded with a reason in `afk-log.md`. At most 2 rounds, then step 6.

## 5. git, CI and CodeRabbit
- git-agent runs every commit, push and `gh` call with the sandbox disabled. Say so in each prompt. Commit signing and the gh keyring need it. `board.py set <issue> <state>` (valid states only) can run in git-agent or in your own session, with the sandbox disabled.
- Give git-agent the whole ordered sequence in ONE prompt (stage, commit, push, PR, comment), with "stop at the first failure". Each command is a separate call inside it (its hook blocks chains, heredocs and pipes). Give message and body text as a file path in the scratchpad.
- The speed rules of the `sdlc` skill (parallel gate, time limits, fast loop, early push, one PR for several issues, no parallel issues) apply in full. Never leave a long job without a `timeout`.
- Before the first push: merge `origin/main` and run the project quality gate and the CI checks locally (see the project CLAUDE.md).
- Run commands over 3 minutes (Docker suite, mutation) in this session in the background, not in a subagent.
- After the push: post `@coderabbitai review` on a new PR when the project needs it. Wait for CI with a background `gh pr checks <n> --watch` through git-agent, or a `ScheduleWakeup` of 600 to 1200 seconds. Never poll in a short loop.
- CI failure: read only the failing lines. An infrastructure error (for example a registry 503) gets one rerun of the failed job. A real failure gets a fix, the local gate, and a push. At most 2 rounds per failure, then step 6.
- CodeRabbit: fix each valid finding, reply in the thread, and resolve it. Send each finding that is a hard decision to step 6, and reply in the thread with the follow-up issue link. At most 2 rounds.
- Merge only when every check on the newest head is complete (not only the required ones), no thread is unanswered, and the G2 replacement passed. git-agent squash-merges without `--auto`. Then confirm the issue is closed and set the board to `done`.

## 6. Blockers and hard decisions
A blocker is: a hard decision, a fix loop that failed 2 rounds, a check that cannot run, a block by a hook, the sandbox or the classifier, or any action outside step 1.

1. Stop work on the blocked part only. Never work around the block.
2. Ask the architect (opus, high) if the rest can ship without the blocked part and stay correct, tested and safe.
   - Yes: remove or fence off the blocked part (no dead flags, no TODOs in code), record the cut in `decision.md`, and continue.
   - No: deliver nothing broken. Keep the branch and the PR open (draft), set the board to `building`, and put the whole remainder in the follow-up issue.
3. Write the follow-up issue (step 7). Link it in the PR body with `Refs #N` and in `afk-log.md`.

## 7. Follow-up issues
git-agent creates each issue from a body file, then runs `board.py set <n> todo`. Each body holds:
- **Context:** the parent issue and PR, the branch, the design record path, and the state at the stop.
- **Problem:** what is blocked and why, with the failing check name or the exact block message.
- **Options:** each option the experts gave, with its cost and risk, and the architect's recommendation.
- **Decision needed:** one question for the user.
- **Contract:** inputs, outputs and errors, if the issue crosses a module boundary (the project design gate needs it).
- **Done when:** concrete checks.

Follow the project rules: no issue numbers in docs or code comments.

## 8. End: delivery report
When the delivery ends (merged, or stopped by a blocker):
1. Write `docs/design/<slug>/afk-report.md`: start and end time, the result (merged SHA or draft PR), the phases done, the review verdicts with effort levels, the decisions with reasons, the QA counts, the CI rounds, and a table of follow-ups (issue link, board state, one-line reason).
2. Keep the report local. It is gitignored: never commit it, never push it, never open a PR for it. The repo is public. Name its path in the final chat message.
3. git-agent posts a short comment on the parent issue with the result and the follow-up links.
4. Final chat message (the user reads it on return): the result, the report path, the follow-up issue links, and the first thing the user must decide.

# Phase: plan

Output: `requirements.md`, `brief.md`, `decision.md`, `tasks.json`, `specs/`. Ends at G1.

## 0. Setup
- git-agent checks that the issue is open, that main is current, and that the repo has CI (for example `.github/workflows/`).
- CI missing: add a first task to the plan, "add minimal CI", that runs the project's own lint and tests. Name it in the G1 message as a recommendation.
- Create the branch from main by the project rule (CLAUDE.md or CONTRIBUTING.md, for example `fix/<issue>-<words>`). No rule: `feat/<slug>`.
- Board: `planning`.

## 1. Discover (optional)
Only when the code or the docs leave a real question open. Start explorers in ONE message, one narrow question each: explore-local, explore-git, explore-docs, explore-web. Mark each claim as fact or guess. Write no files.

## 2. Elephant planning (egm)
You are the Elephant: the persistent agent that holds the context and writes the documents. Goldfish reviewers run in fresh contexts.

The egm skills block model calls. Do not use the Skill tool for them. Read `~/.claude/plugins/cache/egm/egm/*/skills/egm-brainstorm/SKILL.md` and `egm-draft/SKILL.md` with Glob and Read. Follow them with these overrides. Keep their plain-English and no-flattery rules. Drop their chat questions and section approval gates.

1. **Requirements.** Load the grill-me skill. Answer from the code and docs yourself. Ask the user only about real product choices, in ONE AskUserQuestion batch. Output: `requirements.md`. Check: `python3 "$HOME/.claude/scripts/artifact-check.py" requirements docs/design/<slug>/requirements.md`.
2. **Brief.** Write `brief.md` in the egm concepts brief form: Overview, Analysis, Goals vs. Non-Goals, Alternatives Weighed, Key Decisions. Give at least 2 alternatives. For each: the mechanism, the trade-off, and when it fails. Size L (new service, data model, or cross-module interface): load the design-divergence skill and use its 4 paths as the alternatives. Size S or M: no divergence paths.
3. **One Goldfish pass.** `egm-synthesizer`, Mode BRAINSTORM, reviewers `egm-design`, `egm-zoom-out`, `egm-codebase-details`. Fix valid findings. Contest the rest with a reason from the code or the requirements. Do not re-run.
4. **Draft.** Write `decision.md` in one pass: Overview, Goals and Non-Goals, Technical Plan, Alternatives Considered (from the brief), Detailed Implementation (every file with the reason, no code). Pick the recommended option yourself. State the reason and what it gives up. The alternatives stay, so the human can override at G1.
5. **Reconcile.** Re-read `brief.md` and compare with `decision.md`. Resolve each contradiction from the code and note it in one line. Escalate only a contradiction that changes the architecture, an external interface, or a dependency.
6. dba reviews `decision.md` when data, migrations or roles are in scope.

## 3. Task DAG
Start the `delivery-master` agent with the slug and the working directory. Then check: `python3 "$HOME/.claude/scripts/artifact-check.py" tasks docs/design/<slug>/tasks.json`. Send each PROBLEM line back once. Merge tiny tasks: one task costs a spec, a coder, a gate and a commit.

## 4. Specs
Start the `refinement-master` agent. It writes `specs/<task-id>.md` per task. Check: one file per task id in `tasks.json`. List missing ids. Collect every `OPEN:` line. An OPEN item that needs a design change goes back to step 2.

## 5. Auto-review (egm review loop, no human turn)
Run on `decision.md` + `tasks.json` (reviewers `design_critic`, `implementation_readiness`, cap 3 rounds), then on each spec (reviewers `implementation_readiness`, `codebase_details`, cap 2 rounds).
- Read `~/.claude/plugins/cache/egm/egm/*/skills/egm-review-loop/SKILL.md` and `egm-resolve/SKILL.md`. Follow `egm-review-loop` with these overrides.
- Skip Step 1 questions. Standards: `feature-spec-standard` for `decision.md` and `tasks.json`, `implementation-readiness-standard` for specs.
- Use the synthesizer (hierarchical dispatch). It keeps reviewer output out of this session.
- In `egm-resolve`, choose "Auto accept" for every PROPOSE FIX. Contest a finding yourself only with a reason from the code or the requirements. Never wait for a human turn.
- Stop at the round cap or at one clean round. At the cap with open Blockers: escalate.
- Apply fixes. Run the artifact checks again.

## 6. G1 Plan review
Board: `plan-review`. Call the `plannotator-annotate` skill with the gate on `decision.md`, `tasks.json` and the `specs/` folder. End your turn. The decision arrives later as a message.
- Annotations: fix them, run the artifact checks again, and open G1 again.
- Approval: write the file `docs/design/<slug>/g1-approved`. Go to the build phase. Rely on the files, not on chat memory. You may suggest `/clear` then `/sdlc <slug>`.

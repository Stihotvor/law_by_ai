# Goldfish Review Report — ROUND 3 (hard cap)

**Target:** `docs/design/maintenance-batch/decision.md` + `docs/design/maintenance-batch/tasks.json` (full files), `docs/design/maintenance-batch/specs/T1.md` (skimmed for consistency)

**Standard applied:** `feature-spec-standard.md`

**Review question:** Are round 2's 5 Major + 4 Nit findings genuinely fixed against the real repo (not just nearby prose), and does this round's own editing introduce anything new?

## Reviewer Status

| Reviewer | Status |
| --- | --- |
| `egm-design` | completed |
| `egm-implementation-readiness` | completed (persona file resolved at `implementation_readiness.md`, not the `egm-implementation-readiness.md` path given — flagging the path mismatch for whoever maintains the adapter, it did not block the review) |

## Round 2's 9 Findings — Disposition (verified against real code by both reviewers independently)

| # | Round 2 Finding | Severity (R2) | Status (R3) | Evidence |
| --- | --- | --- | --- | --- |
| 1 | Pool-capacity arithmetic unsound, ignored `POSTGRES_MAX_OVERFLOW` | Major | **Fixed** | `src/config/settings.py:311,316` confirm `POSTGRES_POOL_SIZE=3`, `POSTGRES_MAX_OVERFLOW=2` → 5 real connections, matching decision.md's revised claim. The "≤300ms, one timeout cycle" conclusion is correct and no longer the self-contradictory 900ms multiplication. One wording nit: decision.md's mechanism — "connections free roughly together once their query is canceled" — is imprecise (staggered starts free at staggered times); the bound actually holds via "the earliest of 5 busy connections frees within ≤300ms of now," which the doc doesn't spell out. Not blocking. |
| 2 | Throttle sizing (10/10) plausibly rejects routine single-admin review | Major | **Partially fixed — see new Major finding below** | The constant is now 30/10 with a human-click-rate justification, which is directionally right (one reviewer independently derived ~4 throttle hits per approve/reject action from the real code's `st.rerun()` calls in `_start()`/`_confirm()`, implying ~7 full review actions fit in one window — practically safe). But decision.md never performs the review-workflow step-count derivation round 2 explicitly asked for, substituting a weaker generic req/s argument instead. Separately, a stale sentence elsewhere in the same document still states the superseded `max_hits=10`/`window_s=10` as "a concrete default" — see new Major finding. |
| 3 | Overview/requirements.md "one commit per issue" contradicted tasks.json's own multi-task-per-issue structure | Major | **Fixed, textually — but see new Major finding on squash-merge** | Grepped all live `*.md` in the slug: `brief.md:52`, `requirements.md:16,24,49`, and `decision.md`'s Overview now consistently read "one commit per task... mapping unambiguously to one issue." No live doc retains the old "one commit per issue" phrasing (only the historical `review-decision.md`/`review-decision-r2.md` reports do, correctly out of scope). `requirements.md:24` additionally now states the commit-structure check happens "at PR-assembly time (the verify phase), not by the build-phase quality gate." This textual fix is real, but its premise is undermined by real tooling — see below. |
| 4 | T9's `done_when` never checks commit-per-issue / PR-body `Closes` lines, and nothing else in the DAG does either | Major | **Still Open — worse than round 2 identified** | decision.md's Overview now explicitly assigns this check to "the git-agent step that assembles the final PR (verify phase, not `tasks.json`)." Checked the real SDLC tooling: `.claude/skills/sdlc/phases/verify.md` step 3 ("Ship") has git-agent *construct* the `Closes #N` lines when opening the PR — it does not check commit structure. Step 6 ("Merge") lists CI-green / no open CodeRabbit finding / review verdict / QA conditions — none of these checks "one commit per task." Worse: step 6 states **git-agent squash-merges**, which collapses every commit on the PR branch into exactly one commit on `main` — directly destroying the "one commit per task, mapping unambiguously to one issue" property the whole bisect/revert rationale depends on. A separate generic rule file (`~/.claude/scripts/git-agent-rules.md`) says "merge commit, no squash," conflicting with `verify.md` for this project, with no local override found in `CLAUDE.md`/`CONTRIBUTING.md`. Net: the document now *names* a location for the check, but that location doesn't perform the check, and the real merge mechanism falsifies the claim it's supposed to support. See new Major finding below — this needs a G1 owner decision, not another document pass. |
| 5 | "Structured log field" never named | Major | **Fixed** | decision.md and `specs/T1.md` both now commit to three concrete, fixed messages: `_log.warning("documents list throttled")`, `_log.error("documents list timed out: %s", ...)`, and the existing `_log.error("documents list failed: %s", ...)` kept unchanged. Verified against real `src/ui/views/documents.py:70,154`: plain stdlib `logging.getLogger(__name__)`, `%s` interpolation, no structured kwargs anywhere in the file — matches the style decision.md claims to follow. |
| Nit A | Over-limit rejection message text unpinned | Nit | **Fixed** | Exact string `"Too many searches in a short time. Try again later."` now given in decision.md and repeated verbatim in `specs/T1.md`'s Gherkin. |
| Nit B | Settings-helper citation pointed to a less-analogous precedent | Nit | **Fixed, verified against real code** | decision.md/`specs/T1.md` now cite `USER_CREATE_MAX`/`USER_CREATE_WINDOW_SECONDS` (confirmed `_positive` at `settings.py:753,758`) instead of `POSTGRES_POOL_SIZE` (confirmed `_int_at_least` at `settings.py:311,316`). Citation now matches real convention. |
| Nit C | `SET LOCAL` scope across merged query + fallback left implicit | Nit | **Fixed in decision.md** | decision.md's Technical Plan now states explicitly both queries "run inside the same session/transaction where `SET LOCAL statement_timeout = '300ms'` was set... so the timeout bounds either one identically." `specs/T1.md` is slightly less explicit (states the `SET LOCAL` bullet generally, without tying the fallback query to it by name) — cosmetic asymmetry only, decision.md is the authoritative document and is explicit. |
| Nit D | Docker test command inconsistent between T2 and T9 | Nit | **Fixed** | `tasks.json` T2 and T9 `done_when` now both read `docker compose --profile test -f docker/docker-compose.yml run --rm test`, character-for-character identical. |

**Summary of the 9:** 6 of 9 cleanly fixed and verified (1, 3-textual, 5, Nit A, Nit B, Nit C, Nit D — that's 7 actually fixed cleanly). 2 remain substantively open: throttle sizing's rigor gap plus a stale-text contradiction (findings 2), and the T9/PR-assembly check (finding 4), which is now open for a sharper, real-tooling reason (squash-merge) rather than round 2's original "simply unchecked" framing.

## Severity Breakdown — New Findings (fresh full read, round 3)

| Severity | Count |
| --- | --- |
| 🔴 Blocker | 0 |
| 🟡 Major | 2 |
| 🟢 Nit | 4 |

## Prioritized Findings (new this round)

### Squash-merge policy actively contradicts the "one commit per task, maps unambiguously to one issue" premise and its bisect/revert rationale - Severity: Major — **recommend G1 owner decision**
* **Reviewer Lens:** `egm-implementation-readiness`
* **Affected Scope:** `decision.md` Overview; `requirements.md:24,49`; `brief.md:52`; `.claude/skills/sdlc/phases/verify.md` (Ship/Merge steps); `~/.claude/scripts/git-agent-rules.md`
* **Discrepancy Description**: This round made the "one commit per task" wording textually consistent everywhere in the slug (round 2 finding 3, confirmed above). But the project's real SDLC tooling, `.claude/skills/sdlc/phases/verify.md` step 6 ("Merge"), states git-agent **squash-merges**. A squash-merge collapses every commit on the PR branch into exactly one commit on `main`, regardless of how many task-commits exist upstream. Since this PR closes all three issues (#333, #358, #298) together on one branch, the real post-merge history on `main` will contain exactly **one** commit spanning all three issues — not "one commit per task" and not a commit that "maps unambiguously to one issue." This falsifies the literal Success Metric in `requirements.md:49` and the repeatedly-reaffirmed bisect/revert rationale in `requirements.md:24`, `brief.md:52`, and `decision.md`'s Overview. A separate generic rule file, `~/.claude/scripts/git-agent-rules.md`, says "merge commit, no squash" — directly conflicting with `verify.md`'s instruction for this project, with no local override found in `CLAUDE.md` or `CONTRIBUTING.md` to resolve the conflict either way. This also sharpens round 2's still-unresolved T9/PR-assembly finding: decision.md claims the git-agent "verify phase" step is "where the commit history... actually get checked" — but that step doesn't check commit history, it destroys the very commit boundaries the design relies on.
* **Rationale & Recommendation**: This does not block T1-T9 execution (the squash happens automatically at Ship/Merge, outside task execution), so it is not a Blocker. But it falsifies a written Success Metric under the project's own real merge tooling, so it needs an explicit owner call at G1: either (a) revise the bisect/revert claim to acknowledge it doesn't survive the merge step and explain what property actually does survive (e.g., "bisectable on the PR branch before merge" only), (b) override the squash policy for this specific PR (merge commit instead), or (c) resolve the `verify.md` vs. `git-agent-rules.md` conflict project-wide. Do not let this loop to a round 4; it is a decision, not a wording fix.

### Stale, superseded `max_hits=10`/`window_s=10` sentence left uncorrected alongside the fixed 30/10 value - Severity: Major — mechanical fix, no G1 needed
* **Reviewer Lens:** `egm-implementation-readiness`
* **Affected Scope:** `decision.md` Technical Plan, #333 paragraph (two consecutive paragraphs)
* **Discrepancy Description**: decision.md's first mention of the new throttle instance still reads "...its own `max_hits=10`/`window_s=10` setting (10 requests per 10 seconds per actor — a concrete default, open to the owner's override at G1)." Two sentences later, in the very next paragraph: "Sizing: `max_hits=30`, `window_s=10` (not the first draft's 10/10)." The first mention was never updated when the sizing was corrected — and it explicitly calls its (wrong, superseded) number "a concrete default," which a coder could implement verbatim. The Detailed Implementation table's `settings.py` row and `specs/T1.md` both correctly state 30/10 only — the stale "10/10" survives in exactly this one paragraph.
* **Rationale & Recommendation**: Delete or correct the stale "max_hits=10/window_s=10... a concrete default" clause in the first Technical Plan paragraph so only 30/10 appears anywhere in decision.md. One-line edit; does not need another review round.

### Nit: Overview's "Each tasks.json task is its own commit" overgeneralizes — untrue for 3 of 9 tasks
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** `decision.md` Overview
* **Discrepancy Description**: The rewritten Overview sentence (itself a fix for round 2 finding 3) states unconditionally "Each `tasks.json` task is its own commit." But T3, T4 (`git-agent`, opening GitHub follow-up issues, `files: []`) and T5 (`elephant`, manual browser capture, `files: []`) produce no commit at all — they are non-code actions. Only T1, T2, T6, T7, T8 (and the gate, T9) produce commits. No functional problem (tasks.json's own `files`/`agent` fields already make this clear), but it's a factual overstatement in the exact sentence that was rewritten for commit-mapping precision.
* **Rationale & Recommendation**: Qualify the sentence, e.g. "Each code-producing task (T1, T2, T6, T7, T8) is its own commit; T3/T4/T5 produce no commit (GitHub issues / manual capture)." Cosmetic — safe to proceed without this if G1 prefers to batch it with the squash-merge edit above.

### Nit: "fourth `ActorThrottle` instance" is an ordinal miscount (it's the third); echoes a pre-existing miscount in requirements.md
* **Reviewer Lens:** `egm-implementation-readiness`
* **Affected Scope:** `decision.md` Technical Plan / Detailed Implementation table; `specs/T1.md` Technical Approach; `requirements.md` (separate, pre-existing claim)
* **Discrepancy Description**: decision.md and `specs/T1.md` both describe the new throttle as "a fourth `ActorThrottle` instance (alongside the two already built in `users.py`)." Repo-wide grep (`ActorThrottle(`) finds exactly **two** existing instantiations, both in `users.py` (`limiter`, `reset_limiter`). Two existing + one new = third, not fourth. Zero behavioral impact. Traces back to a separately wrong claim already in `requirements.md` ("three independent per-actor limits... in `users.py`" — real count is two).
* **Rationale & Recommendation**: Fix both mentions to "third"/"two" for consistency. Cosmetic, not load-bearing; does not need to gate sign-off.

### Nit: pool-capacity "connections free roughly together" phrasing is imprecise (conclusion is still sound)
* **Reviewer Lens:** `egm-implementation-readiness`
* **Affected Scope:** `decision.md` Technical Plan, `SET LOCAL statement_timeout` sentence
* **Discrepancy Description**: The stated mechanism — "connections free roughly together once their query is canceled" — isn't generally true; connections started at staggered times free at staggered times. The ≤300ms bound is still correct, but via a cleaner argument the document doesn't state: since `statement_timeout` guarantees no connection is held longer than 300ms from when its own query started, the *earliest* of the 5 busy connections frees within ≤300ms of "now," regardless of synchronization. Not a math error of round 2's kind (the self-contradictory 900ms); purely a weak-phrasing gap.
* **Rationale & Recommendation**: Optional tightening — replace "roughly together" with the earliest-of-5 argument above. Does not need to gate sign-off.

## Final-Round Recommendation

This is round 3, the hard cap. Of round 2's 5 Major + 4 Nit findings: 7 are cleanly fixed and verified against real code. 2 remain substantively open:

1. **Throttle sizing rigor** (round 2 Major #2) — the number (30/10) is practically defensible (one reviewer independently derived ~4 hits/approve-reject action, ~7 full actions fit per window), but the document's stated reasoning doesn't perform the specific derivation round 2 asked for, and a stale leftover sentence still states the old, superseded 10/10 value as current. **The stale-text half is a mechanical one-line fix, not a design question — fix before sign-off, no G1 needed.** The rigor-gap half is minor enough to proceed without further looping.
2. **T9/PR-assembly commit-structure check** (round 2 Major #4) — now open for a sharper reason: the real SDLC Merge step squash-merges, which actively destroys the "one commit per task" property the design's bisect/revert rationale depends on, and conflicts with a separate generic git-agent rule file. **This is a genuine G1-level question for the owner**, not resolvable by further document editing alone — it requires a decision about merge policy or about what property the design can actually claim post-merge.

No Blockers. No round 2 finding was reintroduced in its original form. The 4 new Nits (Overview overgeneralization, ActorThrottle ordinal miscount, pool-capacity wording) are cosmetic and do not require another review round.

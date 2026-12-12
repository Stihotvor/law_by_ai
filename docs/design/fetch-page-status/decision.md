# Decision: fetch page status, failure reason and Retry

## Overview
The Fetch page refreshes the task status by itself, shows a fixed failure reason and a Retry button on FAILURE, and shows the saved document id on SUCCESS. The change is in the page and in one new pure module. The fetch task, the Celery settings and the error classes do not change.

Recommended option: A in each group of the brief. That is a polling fragment with an app rerun at the stop, a map on the exact class name, a start time in the session state with a pure wait rule, and Retry by flag and app rerun. The alternatives stay in the brief.

Issue drift: the issue facts are stale. The page queues with `app.send_task`, not `fetch_document.delay`, and the page tests are in `tests/unit/test_fetch_page.py`. The owner decision on the title at G1 also needs an update of the issue text.

## Goals and Non-Goals
Goals:
- FAILURE shows one fixed reason (the six rows of the requirements) and a Retry button. No raw error text.
- PENDING shows "Queued." under 30 s, the waiting text from 30 s, and the expired text at 120 s.
- Polling every 2 s stops at a final state and at 120 s on every other path. "Refresh status" stays.
- SUCCESS `saved` shows the document id and the source URL. `skipped` shows the rejected text.
- Retry queues the same source and id in the page body after `require_admin()`.

Non-goals: a failed-task list, a URL to id helper, a task change, a title on SUCCESS, a Documents link, a tenant on the fetch task, dedupe, a browser test of a real fetch.

## Technical Plan

```mermaid
flowchart TD
    B[Page body: require_admin] --> R{Retry flag?}
    R -->|yes: pop flag| Q[_queue: task id, source, id, start time, stop flag off]
    R -->|no| F[Form submit] --> Q
    Q -->|Retry queue failed| ERR[st.error outage text, skip status this run]
    B --> W{Task id stored?}
    W -->|yes| FR[st.fragment run_every = 2, or None when stopped]
    W -->|yes| RF[Refresh status button, outside the fragment]
    FR --> EL[elapsed = now - start time]
    EL --> S[AsyncResult.state]
    S -->|outage| OT[st.error outage text]
    S -->|PENDING| WT[st.info wait_text elapsed]
    S -->|RETRY, RECEIVED, STARTED, other| NF[state line only]
    S -->|FAILURE| FT[st.error failure_text exc] --> RB[Retry button: set flag, rerun app]
    S -->|REVOKED| RV[st.error Fetch failed., no Retry]
    S -->|SUCCESS| RT[result_text payload]
    OT -->|at 120 s| STOP[Set stop flag, rerun app once]
    WT -->|at 120 s| STOP
    NF -->|at 120 s| STOP
    FT --> STOP
    RV --> STOP
    RT --> STOP
```

1. Pure module `src/ui/components/fetch_status.py`. No Streamlit import, no Celery import, no clock.
   - Constants: `POLL_SECONDS = 2`, `QUEUED_SECONDS = 30`, `EXPIRE_SECONDS = 120`. Each has a short comment that says why. None matches a DB column.
   - `failure_text(exc: object) -> str`: looks up `type(exc).__name__` in a fixed dict of the six mapped names. A miss, or `None`, gives "Fetch failed." It never reads the message or the args.
   - `wait_text(elapsed: float) -> tuple[str, bool]`: returns the PENDING text and `True` when polling must stop (elapsed at 120 s or more). Boundaries: under 30 s, 30 s to under 120 s, 120 s or more.
   - `result_text(payload: Mapping[str, object]) -> tuple[str, bool]`: returns a plain text and `True` when the text is an error. It reads the payload with `.get` only. `invalid` gives "Invalid document id for this source." and `unsupported` gives "This source does not support fetch by id." (the current texts, moved from the page `_ERRORS`). `skipped` gives the rejected text. `saved` gives "Saved. Document id: <document_id>. Source: <source_url>." Any other status gives "Result: <status>", as today. A missing `document_id`, `source_url` or `status` gives the fixed placeholder "(not given)" in its place.
2. Page `src/ui/views/fetch.py`.
   - Session keys, all next to `TASK_KEY`: `SOURCE_KEY = "fetch_source"`, `EXTERNAL_ID_KEY = "fetch_external_id"`, `STARTED_KEY = "fetch_started_at"`, `STOPPED_KEY = "fetch_poll_stopped"`, `RETRY_KEY = "fetch_retry"`.
   - `_queue(source, external_id) -> bool`: on success, stores the task id, the source, the id, `time.monotonic()` and `STOPPED_KEY = False`, and returns `True`. On a queue error, it shows the existing error with `st.error`, changes no key and returns `False`, as today.
   - Page body order: `st.title`, `require_admin()`, `_retry_if_asked()`, `_submit_form()`, then the status fragment, then the "Refresh status" button.
   - `_retry_if_asked() -> bool`: pops `RETRY_KEY`. When it was set and `SOURCE_KEY` and `EXTERNAL_ID_KEY` exist, it calls `_queue` with them. The pop comes first, so a failed queue does not loop. It returns `True` only when the Retry queue failed.
   - Retry queue failure: the page body shows only the outage text of `_queue` in `st.error` and skips the status fragment for this run. So the failure text of the old task is not shown as a second error. The old task id stays in `TASK_KEY`, and "Refresh status" shows its status again.
   - Status: `st.fragment(run_every=None if stopped else POLL_SECONDS)(_show_status)(task_id)`. The interval is set on each full run from `STOPPED_KEY`.
   - "Refresh status" is a button in the page body, outside the fragment, shown when a task id is stored. A click runs a full app rerun, so the app shell runs the session-version check.
   - `_show_status(task_id)`, in this order on every path:
     1. Elapsed time: a missing `STARTED_KEY` stores `time.monotonic()` now (elapsed 0). Then elapsed is `time.monotonic()` minus `STARTED_KEY`.
     2. Read the state once. On a backend outage, show the task id line with `st.markdown` and "Task status is not available. Try again later." with `st.error`. No other error shows.
     3. Else show the task id and state line with `st.markdown`, then the text for the state:
        - PENDING: the `wait_text(elapsed)` text with `st.info`.
        - FAILURE: `st.error(failure_text(result.result))`, then `st.button("Retry")`. A click sets `RETRY_KEY = True` and calls `st.rerun(scope="app")`. The fragment never calls `_queue`.
        - REVOKED: "Fetch failed." with `st.error`. No Retry button.
        - SUCCESS: only when `isinstance(result.result, dict)`, the `result_text` text with `st.error` when it is an error, else with `st.text` (plain text, so the source URL is never inside markdown).
        - RETRY, RECEIVED, STARTED and any other non-final state: the state line only.
     4. Stop rule: the path stops at a final state (`celery.states.READY_STATES`: SUCCESS, FAILURE, REVOKED). Every non-final path (outage, PENDING, RETRY, RECEIVED, STARTED, other) stops when elapsed is 120 s or more. On a stop, set `STOPPED_KEY = True` and, only if it was not set before, call `st.rerun(scope="app")` once. So the timer ends with exactly one extra full run.
3. No change to `src/tasks/`, `src/agents/fetch/`, `src/ui/app.py` or the settings.

## Accepted Limit
A fragment rerun runs only `_show_status`, so it skips the app shell session-version check. This is true only while the fragment polls, which is 120 s at most. The fragment view is read-only. It shows only fixed texts, the task id and state, the document id and the source URL. Every action (Retry, Refresh status, Fetch) runs in a full app rerun with the session-version check.

## Alternatives Considered
- Sleep and full rerun loop. It blocks the script thread and resets typed input. Not chosen.
- A third-party auto-refresh component. A new dependency for a built-in feature. Not chosen.
- A blocking `result.get(timeout=...)`. It freezes the UI, and a test forbids `get`. Not chosen.
- `isinstance` on the real error classes. A rebuilt stand-in class never matches. Not chosen.
- A failure code returned by the task. It changes the task contract and hides FAILURE from a later failed-task store. Not chosen.
- An injected clock callable. More code, and a patch on the wrong module makes boundary tests flaky. Not chosen.
- Queue inside the fragment on Retry. A fragment rerun skips the app shell auth. Not chosen.
- Show the title by a store read on the page. It adds a DB call and a tenant question to a page-only task. Left to the owner.

## Detailed Implementation
Source files:
- `src/ui/components/fetch_status.py` (new): the three pure functions and the limit constants. Reason: the text rules are unit tested with no Streamlit, no Celery and no clock.
- `src/ui/views/fetch.py`: the session keys, `_queue` update, `_retry_if_asked`, the fragment wrap, `_show_status` with the stop rule and the Retry button, "Refresh status" in the page body, and the removal of `_ERRORS` and `_show_result` (moved to the pure module). Reason: the page only wires state, widgets and the pure rules.
- `src/ui/components/README.md`: one line for the new module. Reason: the package README lists each module.

Test files and cases:
- `tests/unit/ui/test_fetch_status.py` (new, plain pytest):
  - `failure_text` for each mapped class, built from the real class in `agents.fetch.errors` (guards a rename), and for a stand-in class made with `type(name, (Exception,), {})` (the rebuilt shape).
  - `failure_text` for an unmapped class, a subclass of `FetchTransportError` that is not in the map, `None` and a string. Each gives "Fetch failed."
  - `failure_text` never returns the message: an exception with the text "http://internal-host/x" gives no text that holds it.
  - `wait_text` at 0, 29.9, 30, 119.9, 120 and 500 s: the three texts and the stop flag.
  - `result_text` for `saved`, `skipped`, `invalid`, `unsupported`, an unknown status, and a `saved` payload with no `document_id` and no `source_url` (placeholder "(not given)").
- `tests/unit/test_fetch_page.py` (existing file, AppTest). See `specs/T2.md` for the test names, the session presets and the updates to existing tests.
- No new browser test. `scripts/e2e.sh` runs before done because the change touches `src/ui/`.

Delivery: two commits. T1 adds the pure module with its unit tests. T2 wires the page with its AppTest tests. Each commit builds and passes its tests alone. Size S/M. The PR uses `Closes` for the issue.

Open for the owner:
- Title on SUCCESS: the payload has no title. Recommended: show the document id and the source URL now. Add `title` to the `saved` payload in a follow-up task change.
- Tactical note kept from the issue: Retry queues with no tenant and saves a second row on a repeat. The strategic fixes (a tenant on the fetch task, dedupe on `source_url`) are separate issues.

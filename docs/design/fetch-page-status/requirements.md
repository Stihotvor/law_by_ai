# Requirements: fetch page status, failure reason and Retry

An admin queues a fetch on the Fetch page. Today the page shows a result only on SUCCESS. A failed task shows the bare state `FAILURE` with no reason. The admin must click "Refresh status" again and again. This task makes the page show a safe failure reason, refresh the status by itself, offer Retry on a failure, and show the saved document on SUCCESS. The change is on the page only. The fetch task does not change.

Terms used in this record:
- Task state: the Celery state that `app.AsyncResult(task_id).state` returns (`PENDING`, `SUCCESS`, `FAILURE`, other states).
- Result payload: the dict that the task returns on SUCCESS. Keys, from `src/tasks/fetch.py`: `invalid` and `unsupported` give `status` and `external_id`. `skipped` gives `status` and `source_url`. `saved` gives `status`, `document_id` and `source_url`. No payload holds a title.
- Failure reason: a fixed text that the page picks from the class name of the rebuilt exception.
- Elapsed time: seconds since the page queued the task, from a start time in `st.session_state`.
- Polling: the automatic status refresh by `st.fragment(run_every=2)`.
- Final state: SUCCESS, FAILURE, or a task state in `celery.states.READY_STATES`.

## Business Goals
- Who gains: the admin who fetches documents. The admin sees why a fetch failed, without a log search, and can try again with one click.
- No raw error text reaches the UI. `FetchTransportError` text can hold a URL with internal hosts.
- Decided in the refined issue: page only, no task change, map on the class name, 30 s and 120 s limits, Retry only on FAILURE.
- Decided by the owner (title, option 1): SUCCESS shows the document id and the source URL, with no title. A follow-up issue adds `title` to the `saved` result.

## Scope
- A pure module `src/ui/components/fetch_status.py` (no Streamlit import) with the failure text map, the wait text rule and the result text rule.
- Page `src/ui/views/fetch.py`: new session keys, polling fragment, stop rule, Retry, SUCCESS text.
- Unit tests for the pure module and AppTest tests for the page. A manual check covers the real polling start and stop (see Success Metrics).

## Non-goals
- A list of failed tasks (needs a `failed_task` table, own issue).
- A pasted URL to id helper (own issue).
- Any change to `src/tasks/fetch.py`, the Celery settings or the error classes.
- A title on SUCCESS (needs a task change, follow-up issue).
- A tenant on the fetch task, or a dedupe of repeated fetches (own issues).
- A Documents page or a link to it (no Documents page exists).
- A "running" state (`task_track_started` is not set, so STARTED is never reported).

## Intent (before)

```mermaid
flowchart LR
    F[Admin submits fetch] --> Q[Task queued]
    Q --> S[Page shows state]
    S -->|manual click| S
    S -->|FAILURE| X[Bare FAILURE, no reason, no Retry]
    S -->|SUCCESS| R[Result: saved]
```

## Intent (after)

```mermaid
flowchart LR
    F[Admin submits fetch] --> Q[Queue: store task id, source, id, start time]
    Q --> P[Fragment polls every 2 s]
    P -->|PENDING under 30 s| T1[Queued.]
    P -->|PENDING 30 to 120 s| T2[Waiting for a worker...]
    P -->|PENDING at 120 s| T3[No result yet. Stop polling]
    P -->|SUCCESS| OK[Saved text with document id. Stop polling]
    P -->|FAILURE| E[Fixed reason and Retry. Stop polling]
    E -->|Retry: full rerun, require_admin| Q
```

## Acceptance Rules
1. On FAILURE the page shows exactly one fixed reason, picked by `type(result.result).__name__`:
   - `DocumentNotFoundError`: "The source has no such document."
   - `FetchTransportError`, `RedirectNotAllowedError`: "The source is not reachable."
   - `ResponseTooLargeError`: "The document is too large."
   - `PayloadError`: "The source sent data we cannot read."
   - `SourceConfigError`: "The source is not configured."
   - Any other class, or a result that is not an exception: "Fetch failed."
2. The page never shows `str(exc)`, `repr(exc)`, `exc.args`, a traceback or `result.traceback`.
3. A SUCCESS payload with status `skipped` shows "An admin rejected this document before. It was not fetched again."
4. A SUCCESS payload with status `saved` shows a saved text with the `document_id` and the `source_url`. The texts for `invalid` and `unsupported` do not change.
5. When the task state is PENDING, the page shows a wait text from the elapsed time:
   - Under 30 s: "Queued."
   - From 30 s to under 120 s: "Waiting for a worker. If this lasts, the task may have expired."
   - At 120 s or more: "No result yet. The task may have expired. Press Refresh status or fetch again."
6. Polling runs every 2 s with `st.fragment(run_every=2)`. It stops at a final state and at 120 s. After a stop, no timer runs and the page calls `AsyncResult` only on a full rerun.
7. The "Refresh status" button stays as a fallback. A click after a stop reads the state once more.
8. The page keeps `TASK_KEY`, `SOURCE_KEY`, `EXTERNAL_ID_KEY` and a start time key in `st.session_state`. A new submit and a Retry replace all four.
9. Retry shows only on FAILURE, and only when `SOURCE_KEY` and `EXTERNAL_ID_KEY` exist. A click queues the same source and the same id with `app.send_task(FETCH_DOCUMENT, args=[source, external_id])`, with no tenant.
10. Retry queues only in the page body after `require_admin()`, on a full app rerun. A `user` role never queues a retry, also with a retry flag preset in the session state.
11. The wait text rule and the failure text map are pure functions. Unit tests call them with no Streamlit and no clock.
12. Gates pass with no relaxed threshold: ruff check, ruff format --check, pyright, `.venv/bin/pytest -m "not integration"`, the coverage and mutation gates of CONTRIBUTING.md, and `scripts/e2e.sh` (the change touches `src/ui/`).

## Security
- Display: only fixed texts, the task id, the document id and the source URL from the result payload. The task builds the source URL from the source and the id, so it holds no error text.
- Error text: the map reads only the class name. A rebuilt exception of an unknown class gets "Fetch failed."
- Authorization: Retry queues only in the page body after `require_admin()`. The button handler only sets a flag. The full rerun also runs the app shell auth (session version check).
- Polling reruns only the fragment. A fragment rerun does not run the app shell auth. It reads only the state of a task that this session queued, and it stops at 120 s. This is an accepted limit.
- Tenant: Retry keeps the current behavior (no tenant, shared row). A repeated fetch saves a second row, because `source_url` has no UNIQUE constraint. Tactical, see the decision.

## Success Metrics
- Every row of rule 1, and rules 3 and 5 at the boundaries (29.9, 30, 119.9, 120 s), pass as plain unit tests.
- AppTest tests pass for each mapped class, `skipped`, `saved`, Retry with the same arguments, the hidden Retry when the source or id key is missing, the `user` retry refusal, the single error after a failed queue (Retry and form submit), and the stop flag at SUCCESS, FAILURE and 120 s.
- `scripts/e2e.sh` passes. The e2e stack starts no Celery worker, so a browser test cannot see a fetch reach FAILURE. A manual check of the real polling start and stop goes in the PR body and the QA cases.

## Technical Constraints
- Streamlit 1.66.1. `st.fragment(run_every=...)` and `st.rerun(scope="app")` exist in this version.
- Celery uses the default JSON result serializer and the default `result_expires` of 1 day (no override in `src/tasks/celery_app.py` or `src/config/settings.py`). The backend rebuilds a task exception, so the page cannot rely on `isinstance` with the real class.
- Valkey keeps no disk copy. A restart loses results, and an unknown or expired id reads as PENDING.
- The page must not import `tasks.fetch` (an existing test checks this). It uses `app.send_task` and `app.AsyncResult`.
- AppTest does not fire `run_every` timers. Tests drive the elapsed time by a preset start time in the session state.

## Edge Cases
- `result.result` on FAILURE is `None` or not an exception: "Fetch failed."
- A subclass of a mapped class that is not in the map (for example a future subclass of `FetchTransportError`): "Fetch failed." The map is exact by name.
- The backend is down during polling: the page shows "Task status is not available. Try again later." Polling goes on until 120 s.
- A start time key is missing (a task id from an old session): the page treats the elapsed time as 0 and stores the start time now.
- `SOURCE_KEY` or `EXTERNAL_ID_KEY` is missing (a task id from before a deploy): FAILURE shows the failure reason with no Retry button.
- Two fast Retry clicks: the first full rerun pops the retry flag. The second click acts on the new task, which is PENDING, so no Retry button shows.
- The task expires after 1 day, or Valkey restarts: the state reads PENDING. The 120 s rule then shows the expired text.
- A REVOKED state (no code revokes today): final, "Fetch failed.", no Retry.

## Failure Modes
- Queue down on Retry or on a form submit: the page shows only the `_queue` error, because the status fragment is skipped for that run. The old task id stays, and "Refresh status" shows its status again.
- Unknown error class: "Fetch failed." The worker log keeps the full error.
- The user never sees a stack trace, raw error text or an internal URL from an error.

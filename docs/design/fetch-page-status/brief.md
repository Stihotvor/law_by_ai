# Brief: fetch page status, failure reason and Retry

Size: S/M. Page only. One design is enough, so this record has no divergence paths.

## Overview
The Fetch page gets a polling fragment that reads the task state every 2 s. It stops at a final state or at 120 s. A FAILURE shows a fixed reason from the class name of the rebuilt exception, and a Retry button. Retry sets a flag and asks for a full app rerun. The page body then queues the same source and id after `require_admin()`. The text rules live in a pure module, `src/ui/components/fetch_status.py`, with no Streamlit import.

## Analysis
Facts from the code (2026-12-12):
- `src/ui/views/fetch.py` (82 lines) queues with `app.send_task(FETCH_DOCUMENT, args=[source, external_id])` (line 26), not with `fetch_document.delay`. It stores only `TASK_KEY` ("fetch_task_id"). It shows a result only for SUCCESS with a dict payload (line 64), and a manual "Refresh status" button (line 66).
- `src/tasks/fetch.py` returns `{"status": "invalid"|"unsupported", "external_id"}`, `{"status": "skipped", "source_url"}` or `{"status": "saved", "document_id", "source_url"}`. No payload holds a title. Every other error raises, and Celery sets FAILURE.
- `src/agents/fetch/errors.py`: `RedirectNotAllowedError` is a subclass of `FetchTransportError`. `FetchTransportError` holds free text with a possible URL.
- `src/tasks/celery_app.py` sets only broker, backend, include and beat. So the JSON result serializer and `result_expires` of 1 day are the Celery defaults. The backend rebuilds a task exception from its module and class name. If the import fails, Celery makes a stand-in class with the same name. So the class name is stable, but `isinstance` is not.
- `require_admin()` (`src/ui/components/auth.py`) reads only `st.session_state["user"]["role"]` and calls `st.stop()` for a non-admin. The session version check is in `require_auth`, which the app shell runs on a full rerun. A fragment rerun runs only the fragment function, so it runs neither.
- No Documents page exists. `src/ui/app.py` registers Home, Procedures, Fetch (`url_path="fetch"`) and Users.
- No code in `src/ui/` uses `st.fragment` yet.
- Page tests are in `tests/unit/test_fetch_page.py` (AppTest from file, `patch("tasks.celery_app.app.send_task")` and `patch("tasks.celery_app.app.AsyncResult")`). `tests/e2e/` has no fetch test.

## Goals vs Non-Goals
Goals:
- A fixed, safe failure reason for each FAILURE, and Retry with the same source and id.
- Automatic status refresh that stops at a final state and at 120 s.
- Wait texts at 30 s and 120 s, testable with no real clock.
- The saved document id on SUCCESS, and a text for `skipped`.
- Retry keeps the admin check and the full auth path.

Non-goals: a failed-task list, a URL to id helper, a task change, a title on SUCCESS (needs a task change, see Open), a Documents link, a tenant on the fetch task, dedupe.

## Alternatives Weighed

### Status refresh
A. `st.fragment(run_every=2)` with an app rerun at the stop (recommended)
- Mechanism: one status function. Each full run wraps it with `st.fragment(run_every=2)` while polling is on, or with `run_every=None` after a stop. When the fragment sees a final state or 120 s, it sets a stop flag and calls `st.rerun(scope="app")` once.
- Trade-off: built into Streamlit 1.66, no new dependency, only the fragment reruns. But a fragment rerun skips the app shell auth, and the stop needs one extra full rerun.
- When it fails: a stop path that forgets the flag keeps the timer alive. A test of the flag at each final state guards it.

B. Sleep and full rerun loop
- Mechanism: in the page body, when the state is PENDING, `time.sleep(2)` and then `st.rerun()`.
- Trade-off: no fragment, and every rerun runs the full auth. But each loop blocks the script thread and redraws the form, so typed input can flicker or reset.
- When it fails: many open tabs hold many sleeping script threads. A form input during the sleep is lost on the rerun.

C. Third-party auto-refresh component
- Mechanism: a component such as `streamlit-autorefresh` reruns the whole app on a browser timer.
- Trade-off: simple to call, full auth on each run. But it adds a dependency, and the stop rule needs the same flag logic.
- When it fails: a component that falls behind a Streamlit upgrade breaks the page. The invite-only repo then carries an extra supply chain risk.

D. Blocking wait with `result.get(timeout=...)`
- Mechanism: the page waits on the result inside one script run.
- Trade-off: no timer. But the script blocks, the UI freezes, and an existing test forbids `get`.
- When it fails: a lost task blocks for the full timeout on each run.

### Failure reason
A. Map on the class name (recommended)
- Mechanism: `type(result.result).__name__` looks up a fixed dict. A miss gives "Fetch failed."
- Trade-off: works on the rebuilt exception and on a stand-in class. But the map does not follow subclasses, so a new subclass falls to "Fetch failed." until someone adds a row.
- When it fails: a class is renamed in `errors.py` and the map keeps the old name. A test that imports each mapped class by name guards it.

B. `isinstance` on the real classes
- Mechanism: the page imports `agents.fetch.errors` and checks the classes in order, subclass first.
- Trade-off: follows subclasses. But a stand-in class from the backend never matches, and the UI takes an import of the agent package.
- When it fails: the result backend cannot import the module, and every failure shows "Fetch failed."

C. The task returns a failure code
- Mechanism: the task catches the fetch errors and returns `{"status": "failed", "reason": "<code>"}`.
- Trade-off: no rebuilt exception, and the page maps codes. But it changes the task contract (out of scope), and Celery then never marks the task FAILURE, so a later failed-task store loses its signal.
- When it fails: the failed-task list issue needs FAILURE, and the two designs conflict.

### Elapsed time
A. Start time in session state and a pure rule (recommended)
- Mechanism: `_queue` stores `time.monotonic()` under a start time key. The page computes the elapsed seconds and passes them to a pure function, `wait_text(elapsed)`, which returns the text and a stop flag.
- Trade-off: the rule tests need no clock. A page test presets the start time to `time.monotonic() - 45`. But the page still reads the real clock once per run.
- When it fails: a server restart wipes the session anyway, so a monotonic value never crosses a process. A missing key is treated as 0 s.

B. Injected clock object
- Mechanism: a module level `now` callable that tests patch.
- Trade-off: exact control. But AppTest runs the page from a file, so a patch must target the imported helper module, not the page, and the indirection adds code.
- When it fails: a test patches the wrong module and the real clock runs, so the test is flaky near a boundary.

### Retry placement
A. Flag, then app rerun, then queue in the page body (recommended)
- Mechanism: the Retry button sets a retry flag and calls `st.rerun(scope="app")`. The page body, after `require_admin()`, pops the flag and calls `_queue` with the stored source and id.
- Trade-off: the full auth path runs before the queue, and the Users page uses the same rule (actions in the body, never in a callback). But it costs one more rerun.
- When it fails: the flag stays after a failed queue. Popping the flag before the queue call prevents a loop.

B. Queue in the fragment
- Mechanism: the Retry click reruns the fragment, which calls `require_admin()` and `_queue`.
- Trade-off: one rerun less. But the app shell auth does not run, so a demoted or ended session keeps its old role in the session state.
- When it fails: an admin whose session version changed can still queue from an open tab.

## Key Decisions
1. Pure module `src/ui/components/fetch_status.py` with `failure_text`, `wait_text` and `result_text`, and the limit constants. Reason: easy unit tests, no Streamlit, and the page stays thin.
2. Map on the exact class name. Reason: the backend rebuilds the exception, and the class name survives the rebuild.
3. Fragment with `run_every=2` while polling. A stop flag in the session state, set at a final state or at 120 s, then one `st.rerun(scope="app")`. Reason: built in, and the flag is easy to test because AppTest does not fire timers.
4. Start time from `time.monotonic()` in the session state. The pure rule takes elapsed seconds. Reason: tests preset the start time and never patch a clock.
5. Retry by flag and app rerun, queued in the page body after `require_admin()`. Reason: the full auth path runs first.
6. SUCCESS shows `document_id` and `source_url`, no title. Reason: the payload has no title, and the task is out of scope. The owner decides on the follow-up.

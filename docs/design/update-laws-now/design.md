# Update laws now

## Need
The law texts are updated only by the weekly job (Sunday 04:00). An admin cannot start it.

## How current a law is
Home already shows one date per loaded law: "amendments included up to <date>"
(`known_until`, the last day whose amendments the stored build includes). This is the
"checked until" date. The wording stays, because Law on a date and Search use the same words.

## Design
- **Button** "Update laws now" on Home, under the law list, shown to admins only. The queue
  call is guarded by `admin_only`. The button only sends the Celery task
  `update_law_versions` (name only, no arguments). The UI never builds a law itself: that
  is slow and needs the memory of the worker.
- The message expires after one hour, so a click does not run long after it.
- **Status**: a fragment polls the result every 2 s. It shows queued or running, then the
  counts (saved, unchanged, failed, unindexed). A line says that a date can stay old after a
  good run, when an amendment cannot be placed. `busy` is read before "no law set", because
  both have all counts 0. Then the page reloads once, so that the
  dates are new. While a run of this session is pending, the button is disabled. After
  30 minutes the fragment stops polling and says so.
- **One run at a time**: the task takes a PostgreSQL session advisory lock
  (`storage/advisory_lock.py`, no wait), on its own connection. A second run, from the
  button or from beat, changes nothing and returns `busy`. A dead worker frees the lock
  with its connection. The task engine has two connections (lock and store), and the key is
  new (not the graph or migration key).
- **Queued or running**: the task sets `track_started`, so the two show apart.
- **Result of the task**: the four counts as before, plus `busy` (0 or 1).
- **No law set** (`LAW_VERSIONS` empty, all counts 0): the page says so. Only the worker
  has this setting, so the page learns it from the result.
- **Errors**: the queue or result store is down: a fixed message. The task fails: a fixed
  message that points to the worker log (Failed tasks does not take this task). An expired
  message (`REVOKED`) is final too. No exception text is shown.

## Tests
- Unit: page (admin sees the button, a user does not, a user cannot queue), texts, busy.
- Integration: the task with PostgreSQL, only the network faked: it saves a build, and
  returns `busy` while the lock is held.
- Browser: an admin clicks the button and the real worker answers.

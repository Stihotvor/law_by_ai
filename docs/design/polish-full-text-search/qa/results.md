# Results: Polish full-text search

## Memory (2026-12-24, production Compose file, documents of 5,000,000 characters)

| Service | Peak | Old limit | New limit | Note |
|---|---|---|---|---|
| `init` | 144 MiB | 128m | 256m | Killed at 128m while the migration filled two documents. |
| `seed-demo` | 96 MiB | 128m | 128m | |
| `app` | 227 MiB | 256m | 256m | Includes one extra Python process of the test. |
| `celery-worker` | 487 MiB | 304m | 640m | Two real tasks at once. At 304m both child processes were killed. Idle peak: 271 MiB. |
| `postgres` | 128 MiB | 128m | 128m | No kill. Private memory 5 MiB, the rest is file cache and shared buffers. |

The method differs from `specs/T3.md` in one point: the worker tasks ran as real Celery tasks,
sent from another container. A save started with `exec` adds a process to the container and reads too high.

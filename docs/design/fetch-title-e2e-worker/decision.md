# Decision: document title in the saved result, and a worker in the e2e stack

## Requirements
- R1. The `saved` result of the fetch task has `title`, the stored document title.
- R2. The Fetch page shows the title as plain text. A result with no title shows the id and the URL, as before.
- R3. The browser cases QA-024 to QA-026 of `docs/design/fetch-page-status/` run with a real worker.

Owner decision assumed: yes to the title and yes to the worker in the e2e stack.

## Contract
| Call | Output | Notes |
|---|---|---|
| `fetch_document(source, external_id, tenant_id)` | `{"status": "saved", "document_id", "source_url", "title"}` | `title` is `FetchedDocument.meta.title`, the value that `save_document` stores. Other statuses do not change |
| `result_text(payload)` | `Saved: <title>. Document id: <id>. Source: <url>.` | `Saved.` with no title when `title` is missing, empty or not a string (a result queued by an older worker) |

The title comes from the source, so it is untrusted. The page shows it with `st.text`, never as Markdown.

## Worker in the e2e stack
- The service uses the app image, so there is no fourth image to build.
- It runs `tests/smoke/worker_bootstrap.py`: the Sejm ELI API comes from fixtures, and the worker has no outbound network. DU/2024/1 exists, every other act gives 404.
- The PENDING case still needs a worker that takes no task. The fixture `paused_worker` tells the worker to stop reading the queue, and at the end it empties the queue and starts the reading again. The alternative, a second run of the suite without the worker, makes the script and the run longer.

## Case mapping
| Case | Test |
|---|---|
| QA-024 | `test_saved_document_shows_its_title_and_polling_stops`: with the worker paused, five polls take 8 to 12 s |
| QA-025 | the same test: after the saved text, no websocket frame for 10 s |
| QA-026 | `test_failed_fetch_shows_reason_and_retry_and_polling_stops`: reason and Retry with no click, then no frame for 10 s |

## Not in scope
Dedupe of a repeated fetch, and a tenant on the fetch task.

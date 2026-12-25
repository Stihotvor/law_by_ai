# Decision: map a pasted URL to a document id

## Requirements
- R1. The Fetch page accepts a document id or a known public URL of the document.
- R2. All known URL forms of one act give one id, so the task builds one canonical URL and the rejection check holds.
- R3. A URL of another host gives "Invalid document id for this source." and no request is sent.

Non-goals: no generic web source, no new source.

## Design
The source owns its URL forms. The page asks the source, and the task does not change: a URL sent to the task as an id is still `invalid`.

| Call | Input | Output | Error |
|---|---|---|---|
| `LegalSource.to_external_id(text)` | trimmed user input | the text when it has no `://`, else `id_from_url(text)` | `InvalidReferenceError` |
| `LegalSource.id_from_url(url)` | URL | document id | `InvalidReferenceError`. The base class refuses every URL |
| `DocumentFetcherAgent.make_ref(source, id)` | id from the call above | canonical URL | unchanged |

`make_ref` still checks the id against the id pattern of the source.

## Accepted forms (`sejm_eli`)
- `api.sejm.gov.pl/eli/acts/DU/2024/1`, also with `/text.html` or `/text.pdf`
- `eli.gov.pl/api/acts/DU/2024/1`, with the same endings
- `eli.gov.pl/eli/DU/2024/1`, also with `/ogl`, `/ogl/pol` and `/ogl/pol/html` or `/pdf`
- `isap.sejm.gov.pl/isap.nsf/DocDetails.xsp?id=WDU20240000001`

Rules: exact host, http or https on the default port, no user name, ASCII only, at most 500 characters. A leading zero of the position is dropped.

URLs of a consolidated text (`/tj`, `/uj`) are refused. The source fetches the published text, so the admin would get another text than the one in the URL.

## Evidence for the forms
- `eli.gov.pl/eli/...` and `eli.gov.pl/api/acts/...`: seen in search results on 2026-12-24.
- `api.sejm.gov.pl/eli/acts/...`: used by the source.
- ISAP: written from knowledge of the format (`W`, publisher, year, 3-digit issue number, 4-digit position). It was not checked live, because the hosts are blocked in the build environment.

## Alternatives
- Map the URL in the task: a failed task and a retry would hold the raw URL. Not chosen.
- One regex setting per source: hides the ISAP id format. Not chosen.

## QA
| Case | Test |
|---|---|
| Known forms, other hosts, unsafe URLs | `tests/unit/agents/fetch/sources/test_sejm_urls.py` |
| Page queues the id, or nothing | `tests/unit/test_fetch_page.py`, `tests/e2e/test_fetch_page.py` |
| Rejected act through each URL form gives `skipped` | `tests/integration/test_fetch_task_sejm.py` |

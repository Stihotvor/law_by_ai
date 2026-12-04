# Web source fetcher: requirements

Decided: the module lives in `src/agents/fetch/web/`. It reuses the stdlib `HtmlParser` approach, so there is no new dependency. A robots.txt failure skips the page. The result is a new small `WebPage` model.

## Business Goals

- Production ingest needs a polite fetcher. It must obey robots.txt, limit the request rate per host, and return clean text.
- The module is the base for the hashing task and the embedding task. Both need a stable `title`, `text`, `url` and `fetched_at`.
- The existing demo fetch path does not check robots.txt. The new module must be the only path that ingest uses for generic web pages.
- Non-goals: no storage, no hashing, no PDF or OCR.

Decided: one polite fetch call that returns a page or a skip result.

## Technical Constraints

- Python 3.13, `httpx==0.28.1` (already pinned). No new runtime dependency.
- Runs on 4-6 GB RAM. Reply size is capped with the existing `FETCH_MAX_BYTES` setting.
- Location: `src/agents/fetch/web/`, as ADR-0016 places sources in the fetch package. The issue text names `src/data/sources/web.py` and must be updated.
- Reuse `Throttle` (`sources/_throttle.py`) logic, but keep one throttle per host. The existing class is process-wide.
- Reuse the HTML text parsing from `formats/text.py`. Extend the skip tags with `nav`, `header`, `footer` and `aside` for the web path only. Add a title reader.
- robots.txt uses `urllib.robotparser`. A 404 means allow. A 401 or 403 means deny. A 5xx, a timeout or a network error means skip the page.
- The rate limit comes from a setting (`WEB_MIN_INTERVAL`, seconds, default 1.0). The clock and the sleep function are injectable.
- The rate limit holds per process only. With N Celery prefork workers the per-host rate can be N times higher. The owner accepted this. A shared limit is a follow-up.
- The robots.txt body cap is 512 KiB. A longer body gives the skip reason `robots_unavailable`.
- Tests use `httpx.MockTransport` and a fake clock. No network.
- Quality gate: ruff check, ruff format --check, pyright, pytest.
- Only `https` URLs are fetched. Hosts that resolve to internal addresses are refused, with the same rule as the existing fetch agent.

## Edge Cases

- robots.txt disallows the path: no page request is sent. The call returns a skip result.
- robots.txt is missing (404): the page is allowed.
- robots.txt returns 403: the page is skipped.
- robots.txt is fetched once per host and cached for the life of the fetcher object.
- Two calls to the same host with limit N seconds: the gap is at least N seconds. Two different hosts do not wait for each other.
- HTML in UTF-8 and in windows-1250 with Polish letters (ą ę ł ń ó ś ź ż): characters are unchanged.
- A page with no `<title>`: the title is an empty string.
- A page that redirects to another host: the redirect target is checked against robots.txt and the throttle of its own host, or the call is refused. Max 3 redirects.
- A non-HTML content type (PDF, image): the call returns a skip result with the reason `unsupported_content_type`.
- A body over the size cap: the call raises `ResponseTooLargeError`.

## Failure Modes

- Page transport error or 5xx: raise `FetchTransportError` with the status code. The caller decides about a retry.
- Page 404: raise `DocumentNotFoundError`.
- robots.txt unreachable: return a skip result with the reason `robots_unavailable`. No page request is sent.
- The fetcher must not log the page body. Error messages must not hold the body.
- A skip result is a normal return value, not an exception. The caller can store it as a status.
- The call has a total deadline. A slow server cannot hold a worker longer than `FETCH_TOTAL_TIMEOUT`.

## Success Metrics

- 4 acceptance tests from the issue pass: fixture parse, robots disallow, rate gap, Polish diacritics.
- 0 page requests are sent when robots.txt disallows the path (asserted by the mock transport).
- Rate gap between two calls on the same host is at least N seconds with the fake clock. Gap between two hosts is 0 seconds.
- A 1 MiB fixture page parses in under 200 ms on the CI runner.
- Coverage and mutation gates of CONTRIBUTING.md pass for the new module.
- The new code adds 0 runtime dependencies to `pyproject.toml`.

# Path 2: transport middleware

Lens: all politeness lives in a custom `httpx.BaseTransport` wrapper. A thin function does the rest.

## Structure (new package `src/agents/fetch/web/`)

- `transport.py`: `PoliteTransport(inner, *, min_interval, clock, sleep)`. Its `handle_request` does the host guard, the robots check, the throttle wait and the delegation.
- `robots.py`: per-host `RobotFileParser` cache. It fetches robots.txt through the inner transport. Maps 404 to allow, 401 and 403 to deny, 5xx and network error to `RobotsUnavailable`.
- `_host_throttle.py`: dict host to existing `Throttle`, guarded by a lock.
- `extract.py`: `extract_page(data, charset) -> (title, text)`. Subclasses the private `_TextExtractor` or makes its skip set a parameter.
- `models.py`: `WebPage`, `WebSkip`.
- `errors.py`: `RobotsDisallowed`, `RobotsUnavailable`, internal to the transport.
- `fetch.py`: `fetch_page(url, client) -> WebPage | WebSkip` and `build_client(settings)`.

## Flow

1. `fetch_page` rejects non-https URLs and sends the request with stream.
2. `PoliteTransport` checks the host, loads robots, raises `RobotsDisallowed` before the inner transport sees a page request.
3. Otherwise it waits on the host throttle and delegates. Each redirect hop passes through the transport.
4. `fetch_page` maps status and content type, reads the capped body, extracts.

## Failure modes

Handled: same list as path 1. Partly handled: the total deadline cannot live in the transport, so `fetch_page` needs its own check. Not handled: retries (by design).

## Effort and risk

Effort M. Five small modules. Transport and client semantics need careful tests (stream, close, exception propagation).

- Risk 1: httpx may wrap or change exceptions raised in a custom transport. This needs a spike test.
- Risk 2: a plain `httpx.Client` bypasses politeness. `build_client` must be the only constructor that ingest uses.
- Risk 3: the lock in `Throttle` is held while sleeping. The per-host dict lock must not be held during `wait`.

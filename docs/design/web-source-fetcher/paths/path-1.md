# Path 1: hexagonal composition

Lens: one `WebFetcher` holds only the policy order. Each rule sits in a small collaborator that tests replace with a fake.

## Structure (new package `src/agents/fetch/web/`)

- `models.py`: frozen `WebPage(url, title, text, fetched_at)`, `WebSkip(url, reason)`, `SkipReason` enum (`robots_disallowed`, `robots_unavailable`, `unsupported_content_type`).
- `robots.py`: `RobotsPolicy` Protocol and `CachedRobots`. One cache entry per host. It parses with `urllib.robotparser`. 404 allows. 401 and 403 deny. 5xx, timeout and network error give `Unavailable`.
- `throttle.py`: `HostThrottles` creates one existing `Throttle` per host, guarded by a lock. The clock and sleep are injected.
- `extract.py`: `HtmlExtractor` Protocol and `WebHtmlExtractor`. It reuses `_decode` and the `_TextExtractor` of `formats/text.py`. It adds nav, header, footer and aside to the skip tags and reads the title. This needs a small refactor of `text.py`: the skip set becomes a constructor argument and a title hook is added.
- `client.py`: client factory with `follow_redirects=False`, timeouts, https only, internal-host check.
- `fetcher.py`: `WebFetcher(robots, throttles, extractor, client_factory, max_bytes, total_timeout, clock).fetch(url) -> WebPage | WebSkip`, and `build_web_fetcher(settings)`.

## Flow

1. Check scheme and host. Start the deadline.
2. Ask robots. Denied or unavailable returns a `WebSkip`. No page request is sent.
3. Wait on the host throttle. Send GET with stream. Follow at most 3 redirects by hand. Each hop repeats steps 1 to 3 for its own host.
4. Map status: 404 raises `DocumentNotFoundError`. 5xx or transport error raises `FetchTransportError`. Non-HTML content type returns a skip.
5. Read the body up to `max_bytes`, else `ResponseTooLargeError`.
6. Extract title and text. Return `WebPage`.

## Failure modes

Handled: all in requirements. Weak spots: the throttle sleep can exceed the deadline unless it is capped at the remaining time. Crawl-delay is ignored. The robots.txt body needs its own small cap.

## Effort and risk

Effort M. About 6 small modules plus the `text.py` refactor.

- Risk 1: the `text.py` refactor could change the demo `HtmlParser`. Keep the defaults and the existing tests.
- Risk 2: hand-made redirect loop and deadline accounting hide bugs (robots cached under a wrong host key).
- Risk 3: the per-host dict grows without bound in a long-lived process.

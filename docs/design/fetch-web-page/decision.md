# Fetch a web page from the Fetch page

## Requirement
`agents/fetch/web/` (robots.txt, rate limit, redirects, size and time limits) has no caller.
An admin gives a URL on the Fetch page. The page text arrives as a `needs_review` document.
Private and local addresses are refused, also after a redirect.

## Contract
`ui/views/fetch.py` (admin only): the source list gets `web`. The text box then takes a URL.
It queues `fetch_web_page(url)` with the same tenant header as `fetch_document`.
Polling, result texts and Retry are the ones the page already has.

`tasks.fetch.fetch_web_page(url: str, tenant_id: str | None = None) -> dict[str, str]`

| Case | Result |
|---|---|
| not `https`, credentials, port other than 443, over 1,024 characters, unparsable | `invalid_url` |
| the site sends a compressed body | `unsupported_encoding` |
| requested or final URL was rejected before | `skipped` |
| host or redirect target is not a public address (a block met while reading robots.txt gives `robots_unavailable`) | `blocked` |
| robots.txt forbids it / cannot be read | `robots_disallowed` / `robots_unavailable` |
| not HTML | `unsupported_content_type` |
| page has no text | `empty` |
| a legal source saved this URL | `other_source` |
| saved | `saved` / `updated` / `unchanged`, with `document_id`, `source_url` (final URL), `title` |

Network errors retry as for `fetch_document`. A redirect that is not allowed, a 404 and a too
large body fail the task, so it shows on Failed tasks.

The row: `source="web"`, `source_url` = final URL, `title` = page title, else the URL, cut to 512
(`legal_document.title`). Status and versions come from `upsert_document_by_source_url`.

## Address safety
The fetcher already checks the host before each request, but the connection resolves the name
again, so a DNS answer can change in between (the accepted gap of ADR-0016). A URL typed by a user
makes that gap matter. So the web fetcher gets its own transport (`agents/fetch/web/transport.py`):
at connect time it resolves the name once, refuses it unless every address is public and the port
is 443, and connects to the checked address. TLS still checks the certificate against the host name.
This covers the page, robots.txt and every redirect. It replaces the private pool of
`httpx.HTTPTransport`, as `core/http_deadline.py` already does.

## Alternatives
- A `web` legal source in the source registry: a source needs a fixed `base_url`, so it does not fit.
- Keep only the check before the request: less code, leaves DNS rebinding open.

## Limits
A page is cut off at 5 MiB and the task at 180 s, because parsing runs after the fetch deadline.
One fetcher per task, so the per-host spacing holds inside one task only. One admin queues one page.
No crawling, no scripts are run: a page that builds its text with JavaScript gives `empty`.

## Failed tasks
`fetch_web_page` is recorded with its `url` and can be run again. The task name CHECK gets a
migration.

## Review
The architect agent asked for: the failed-task record, one canonical URL form, the same URL
rules on redirects, rejection checks before the fetch and before the save, a socket deadline,
no compressed bodies, and the tenant on the index message. All are in.

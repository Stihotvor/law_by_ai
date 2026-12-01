# Decision: web source fetcher

## Context

Production ingest needs a polite page fetcher: robots.txt, a per-host rate limit, clean text. The requirements are in `requirements.md`. ADR-0016 puts sources in the fetch package, so the module lives in `src/agents/fetch/web/`. No new dependency is allowed.

## Options

- Path 1: `WebFetcher` composes injected collaborators (robots policy, per-host throttle, extractor, client factory). The redirect loop is written by hand.
- Path 2: `PoliteTransport` wraps an httpx transport. A thin `fetch_page` function does the rest.

## Decision

Path 1. The user chose it at the design gate.

- The deadline, the redirect policy and the address check stay in one place, as in the REST strategy.
- No code depends on how httpx passes exceptions from a custom transport. A plain client cannot skip the rules.
- Prerequisite refactor in the same change: make `Throttle`, `_decode` and the text extractor public in a shared module of `agents/fetch/`. `Throttle.wait` gets a deadline cap on its sleep. The per-host dict lock is never held during a wait.
- The robots.txt body has its own size cap of 512 KiB. A longer body gives the skip reason `robots_unavailable`, and no page request is sent.
- An `http://` redirect hop is refused. The call raises the rejection error.
- The extra skip tags `nav`, `header`, `footer` and `aside` apply on the web path only. The demo `HtmlParser` output stays the same.
- `FETCH_TOTAL_TIMEOUT` and `FETCH_MAX_BYTES` already exist in settings. `WEB_MIN_INTERVAL` is a new setting.
- Paths 3 and 4 were not made. The work is size M, so the divergence used 2 lenses.
- The rate limit holds per process only. With N Celery prefork workers the per-host rate can be up to N times higher. The owner accepted this. A Redis-backed shared limit is a follow-up task.
- The issue text changes to the new location and drops the dependency on the data-models task.

## Consequences

- More code than path 2 in the redirect loop. Tests must cover relative `Location`, `http://` hops, the 3-hop cap, and robots cache keys per host.
- A small change to `formats/text.py` and `_throttle.py`. The existing tests and the demo behaviour must stay the same.
- DNS rebinding stays open, as ADR-0016 accepts. The DNS lookup in the address check has no timeout. This is a known limit.
- The per-host dict grows without bound. This is fine for the current worker life time.
- Follow-ups: shared rate limit (Redis), Crawl-delay support.

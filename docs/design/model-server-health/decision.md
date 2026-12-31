# Model servers in the health list

## Problem
Search uses an embedding server. Written answers on "Law on a date" use an LLM server. When one
of them is down, search is partial or no text is written, and nothing on the screen says why.

## Decision
- `core.health` gets a second set of probes, `model_probes()`: `embedding` always, `llm` only when
  `LAW_ANSWERS_WRITTEN` is on. It runs through the existing `health(probes)`, with the same 2 s limit.
- The backing-service set of `health()` does not change. So the worker and its `service.health`
  gauges do not change, and a stack without model servers does not report them down.
- A probe sends `GET <base URL>/models`, with the key of that server. Before it sends, it applies the
  checks of the real client (URL form, `MODEL_HOST_ALLOWLIST`, https for a key). It uses
  `MODEL_CA_BUNDLE`, ignores proxy variables and follows no redirect.
  - Up: any 2xx, and also 403, 404 or 405 (the server answers, but has no model list or the key
    may not read it). A wrong base path also gives 404, so it counts as up.
  - Down: no answer, a refused or unusable setting, 401, 5xx or any other status.
  - It costs no tokens. It does not prove that the model is loaded.
- The LLM probe reads the settings of the `legal_research` agent, which writes those texts.
- Sidebar:
  - An admin sees one line, as now, with the model servers in the same list.
    Example: `Health: degraded (embedding down)`.
  - A signed-in user who is not an admin sees nothing while the model servers answer. When one is
    down, they see what it means for them, with no server name, address or key:
    "Search is partial: only the word search works now." and "No written answers now: only the
    articles are shown."
  - Results are cached for 10 seconds for all sessions. A signed-out visitor starts no probe.

## Limits
- The sidebar runs before the page, so a model host that does not answer can delay a page by up
  to 2 s once in 10 s.
- Qdrant down also makes search partial. A user gets no sidebar line for it; the Search page
  warns already. This is out of scope.

## Not chosen
- Admins only: the user with partial search would still not know why.
- A real embedding call as the probe: proves more, but costs money on a hosted server every 10 s.
- Model servers in `health()`: changes the worker gauges and marks a stack with no model as broken.

## Tests
Unit: each status class, each refused setting, no key or address in the result or log, the set of
probes with written answers on and off, the sidebar for admin, user and visitor.
Integration: the probe against the fake embedding server, up and stopped.

## Files
`src/core/health.py`, `src/core/embeddings.py` (the client checks become one shared function), `src/ui/components/health_status.py`, `docs/operations.md`, tests.

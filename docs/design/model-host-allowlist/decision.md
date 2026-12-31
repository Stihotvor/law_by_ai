# Host allowlist for model servers

## Problem
The app sends legal text and questions to whatever host `LLM_BASE_URL`, a per-agent
`LLM_BASE_URL_<AGENT>` or `EMBEDDING_BASE_URL` names. A typo or a wrong override sends them
to a stranger, and nothing stops it.

## Decision
- New optional setting `MODEL_HOST_ALLOWLIST`: host names or IP addresses, separated by commas.
  Empty (default) means no restriction.
- When set, an LLM or embedding call to an unlisted host fails before any connection:
  `LLMConfigError` in `core.llm.config.resolve`, `EmbeddingConfigError` when the
  `EmbeddingClient` is made. These are the errors a bad base URL gives today, so callers
  already handle them. The message names the variable, never the URL.
- One function in `core/net.py` does the check for both. It reads the host with `httpx.URL`,
  the parser that the request itself uses, so the checked host is the connected host.
- Match: the whole host, without port, case ignored. No wildcards, no subdomain rule.
  `localhost` and loopback addresses must be listed too.
- An entry that is not a plain host (scheme, port, path, `*`) is an error, and so is a value
  with only spaces or commas. A broken list never means "allow all". Only an unset or ""
  value means no restriction.
- Spaces around entries are ignored. IDN names match in Unicode or punycode, IPv6 addresses
  match in short or long form. A URL that `httpx` cannot read is refused without echoing it.
- The check runs after the URL-form check.
- Existing checks stay: URL form, https for a key, no redirects, no proxy variables.

## Not covered
- Mistral OCR (`MISTRAL_BASE_URL`), Tavily, Qdrant and other services are not model servers
  of this setting.
- `scripts/bench_llm.py` posts to its own `--server-url` with plain `httpx`. It is a manual
  tool with a loopback default.
- The list is about names. It does not check which address a name resolves to.

## Changes
`config/settings.py` (property and table), `core/net.py`, `core/llm/config.py`,
`core/embeddings.py`, `docker/.env.example`, `docker/docker-compose.yml`,
`docs/operations.md`, `CLAUDE.md` open gap line.
`core/http_deadline.py` does not change: redirects are off, so the configured host is the only one.

## Tests first
- Unset: any host works as before.
- Set: listed host passes (case, port, IPv6 with and without brackets); unlisted host,
  subdomain, suffix and trailing dot fail for LLM and embedding; per-agent override is checked.
- The error holds no URL. No request reaches the transport.
- Bad entries fail. The setting is in the compose file, the env example and the docstring.

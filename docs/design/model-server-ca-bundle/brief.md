# Custom certificate bundle for the model servers

## Problem
The LLM and embedding clients use `trust_env=False`, so they ignore `SSL_CERT_FILE` and
`SSL_CERT_DIR`. A model server with a certificate from a private authority cannot be used.

## Decision
- One setting, `MODEL_CA_BUNDLE`: path of a PEM file, inside the app and worker containers.
  Empty by default, which changes nothing.
- The certificates in the file are added to the default store. They do not replace it, so a
  public server and a private server work together.
- It applies to the LLM and embedding clients only. Verification and the host name check stay
  on. `trust_env` stays off, so proxy variables are still ignored.
- A file that is missing, unreadable or holds no certificate is a configuration error
  (`LLMConfigError`, `EmbeddingConfigError`) that names the variable. No client falls back to
  the default store.
- `deadline_transport(ca_bundle)` in `core/http_deadline.py` builds the context and raises
  `ValueError`; each client maps it to its own error.

## Guard for the private httpx field
The transport is made by setting the private `httpx.HTTPTransport._pool`. A test sends a real
TLS request to a local server signed by a test authority. It fails when the bundle is not
given and passes when it is. If an httpx upgrade stops using `_pool`, the pass case fails.

## Rules from the architect review
- A file is accepted only if it holds at least one certificate, checked in a separate empty
  context, so a file with only a revocation list is refused.
- The custom context goes only to the rebuilt pool, never to `HTTPTransport(verify=...)`,
  so the TLS test fails if httpx stops using `_pool`.
- Python 3.13 checks certificates strictly (`VERIFY_X509_STRICT`), so a private authority
  without the usual extensions is refused.
- Clients are cached: a changed file needs a restart of the app and the worker.

## Out of scope
The other outbound clients (Qdrant, OCR, fetch) and a mount for the file in Compose.

## Tests
- TLS to a local server: refused without the bundle, accepted with it, for both clients.
- Wrong host name is refused with the bundle.
- Bad bundle gives the configuration error of each client.
- The default context still verifies (`CERT_REQUIRED`, `check_hostname`).

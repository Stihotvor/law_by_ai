# Qdrant API key and server update

This record replaces the "no key on the stack" choice in the `qdrant-store` design record.

## Problem

- Every container on the `backend` network could read and write the vectors of all tenants.
- The server version 1.15.5 has the advisory GHSA-f632-vm87-2m2f (CVE-2026-25628, arbitrary file write through `/logger`).

## Decisions

1. The server is 1.16.3. The advisory names 1.15.6 as the fixed version, but no 1.15.6 image or release exists. The Python client stays below 1.16.
2. The server requires `QDRANT_API_KEY`. The `app`, `celery-worker` and `test` services receive it. The `init` service only refuses a placeholder value.
3. `QDRANT_ALLOW_HTTP_KEY` lets `QdrantStore` send the key over plain http. Only Compose sets it. The default keeps the https rule. With the opt-in, the client ignores proxy variables and skips the version check.

## Accepted risk

The key crosses the internal `backend` network in clear text. A process that can read this traffic can read the key. TLS with an own certificate authority avoids this. It needs certificate creation, trust setup and rotation, so it is not part of this change.

## Verification

- `tests/integration/test_qdrant_store.py` checks that a request without the key, or with a wrong key, gets status 401.
- The server logs a warning because it cannot create `.qdrant-initialized` on the read-only root. The tests and the healthcheck pass with it.

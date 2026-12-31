"""An uploaded file on its way from the app to the worker: one slot in Redis.

The bytes do not go into the task message: the message stays small and Redis, which has
little memory and no disk, holds at most one upload. The task gets the digest only.
"""

from __future__ import annotations

import hashlib
from functools import lru_cache

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from config.settings import get_settings

SLOT_KEY = "upload:slot"
SLOT_SECONDS = 900  # an upload that no worker took is dropped; the task expires with it
MAX_UPLOAD_MB = 2  # Redis has 32 MB for the queue, the results and this slot
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
# The registry of parsers also reads HTML, which an upload does not take.
UPLOAD_SUFFIXES = (".pdf", ".docx", ".txt", ".png", ".jpg", ".jpeg")
_TIMEOUT_SECONDS = 5
# Compare and delete in one step (KEYS[1] the slot, ARGV[1] the bytes of the caller).
_RELEASE = (
    "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end return 0"
)


def digest_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@lru_cache(maxsize=1)
def _client() -> redis.Redis:
    return redis.Redis.from_url(  # pyright: ignore[reportUnknownMemberType]
        get_settings().redis_url,
        socket_timeout=_TIMEOUT_SECONDS,
        socket_connect_timeout=_TIMEOUT_SECONDS,
        # A repeated SET NX would report this upload's own bytes as another upload.
        retry=Retry(NoBackoff(), 0),
    )


def put_upload(data: bytes) -> bool:
    """Put *data* in the slot; return False when another upload waits there."""
    return bool(_client().set(SLOT_KEY, data, nx=True, ex=SLOT_SECONDS))


def release_upload(data: bytes) -> bool:
    """Free the slot only when it still holds *data*; say if it did.

    One script, so another upload that took the slot in the meantime is never deleted.
    """
    reply = _client().eval(_RELEASE, 1, SLOT_KEY, data)  # pyright: ignore
    return bool(reply)


def take_upload(digest: str) -> bytes | None:
    """Return the bytes with *digest* and free the slot; None when the slot has other bytes."""
    data = _client().get(SLOT_KEY)
    if not isinstance(data, bytes) or digest_of(data) != digest or not release_upload(data):
        return None
    return data

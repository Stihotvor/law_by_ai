"""The files received from an official source, kept as they came.

Each content is one compressed object in the file store, named by its checksum. A row in
the index says from which address it came and when. Nothing is overwritten: a file that
changed at the source gets a new row and a new object. The object is written first, so a
row always has its object.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import logging
import zlib
from dataclasses import dataclass
from typing import Protocol

from minio import Minio
from minio.error import S3Error

__all__ = ["SourceArchive", "SourceIndex", "SourceRecord"]

_log = logging.getLogger(__name__)

# Keys of the archive in the bucket, which the S3 fetch sources share.
_PREFIX = "sources/"


@dataclass(frozen=True)
class SourceRecord:
    address: str
    sha256: str
    size: int
    changed: str  # the change date that the source gave for it; empty when it gave none


class SourceIndex(Protocol):
    def newest(self, address: str) -> SourceRecord | None: ...

    def add(self, record: SourceRecord) -> None: ...


def _key(sha256: str) -> str:
    return f"{_PREFIX}{sha256}.gz"


class SourceArchive:
    def __init__(self, index: SourceIndex, client: Minio, bucket: str) -> None:
        self._index = index
        self._client = client
        self._bucket = bucket

    def holds(self, address: str, changed: str) -> bool:
        """Say if ``read`` would give a saved file."""
        return self.read(address, changed) is not None

    def read(self, address: str, changed: str) -> bytes | None:
        """Return the saved file, or None when it must be downloaded.

        That is so when there is none, when the source reports another change date, and
        when the object is missing or damaged.
        """
        # Without a change date nothing says that the saved file is still the current one.
        if not changed:
            return None
        record = self._index.newest(address)
        if record is None or record.changed != changed:
            return None
        content = self._load(record.sha256)
        if content is None:
            _log.warning("saved source file is missing or damaged: address=%s", address)
        return content

    def save(self, address: str, content: bytes, changed: str) -> None:
        """Keep *content*; do nothing when it is the newest saved file already.

        A missing or damaged object of it is written again.
        """
        record = SourceRecord(address, hashlib.sha256(content).hexdigest(), len(content), changed)
        recorded = self._index.newest(address) == record
        if recorded and self._load(record.sha256) is not None:
            return
        packed = gzip.compress(content, mtime=0)
        self._client.put_object(self._bucket, _key(record.sha256), io.BytesIO(packed), len(packed))
        if not recorded:
            self._index.add(record)

    def _load(self, sha256: str) -> bytes | None:
        """The object with this checksum, or None when it is missing or damaged."""
        try:
            response = self._client.get_object(self._bucket, _key(sha256))
        except S3Error as error:
            if error.code != "NoSuchKey":
                raise
            return None
        try:
            packed = response.read()
        finally:
            response.close()
            response.release_conn()
        try:
            content = gzip.decompress(packed)
        except (OSError, EOFError, zlib.error):
            return None
        return content if hashlib.sha256(content).hexdigest() == sha256 else None

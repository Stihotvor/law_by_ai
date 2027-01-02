import gzip
from typing import Any, cast

import pytest
from minio import Minio
from minio.error import S3Error

from storage.source_archive import SourceArchive, SourceRecord

ADDRESS = "https://example.test/act/text.html"


class Index:
    def __init__(self) -> None:
        self.rows: list[SourceRecord] = []

    def newest(self, address: str) -> SourceRecord | None:
        return next((r for r in reversed(self.rows) if r.address == address), None)

    def add(self, record: SourceRecord) -> None:
        self.rows.append(record)


class Response:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def read(self) -> bytes:
        return self._data

    def close(self) -> None: ...

    def release_conn(self) -> None: ...


def _error(code: str) -> S3Error:
    return S3Error(cast(Any, None), code, code, "", "", "")


class Bucket:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.error = "NoSuchKey"

    def put_object(self, bucket: str, key: str, data: Any, length: int) -> None:
        self.objects[key] = data.read(length)

    def get_object(self, bucket: str, key: str) -> Response:
        if key not in self.objects:
            raise _error(self.error)
        return Response(self.objects[key])


def _archive() -> tuple[SourceArchive, Index, Bucket]:
    index, bucket = Index(), Bucket()
    return SourceArchive(index, cast(Minio, bucket), "docs"), index, bucket


def test_gives_back_what_was_saved_while_the_change_date_stays() -> None:
    archive, _, bucket = _archive()

    archive.save(ADDRESS, b"one", "2026-01-01")

    assert archive.read(ADDRESS, "2026-01-01") == b"one"
    assert archive.holds(ADDRESS, "2026-01-01")
    assert archive.read(ADDRESS, "2026-02-02") is None
    assert archive.read(ADDRESS, "") is None
    assert archive.read(ADDRESS + "x", "2026-01-01") is None
    (key,) = bucket.objects
    assert key.startswith("sources/")
    assert gzip.decompress(bucket.objects[key]) == b"one"


def test_keeps_the_old_file_and_adds_a_row_only_for_a_change() -> None:
    archive, index, bucket = _archive()

    archive.save(ADDRESS, b"one", "a")
    archive.save(ADDRESS, b"one", "a")
    archive.save(ADDRESS, b"two", "b")
    archive.save(ADDRESS, b"one", "c")  # back to the first content

    assert [row.changed for row in index.rows] == ["a", "b", "c"]
    assert len(bucket.objects) == 2
    assert archive.read(ADDRESS, "c") == b"one"


@pytest.mark.parametrize(
    "stored",
    [
        b"not gzip",
        gzip.compress(b"other", mtime=0),
        b"\x1f\x8b",
        gzip.compress(b"one", mtime=0)[:10] + b"\xff\xff",
    ],
)
def test_a_damaged_object_is_downloaded_again_and_repaired(stored: bytes) -> None:
    archive, _, bucket = _archive()
    archive.save(ADDRESS, b"one", "a")
    (key,) = bucket.objects
    bucket.objects[key] = stored

    assert archive.read(ADDRESS, "a") is None
    assert not archive.holds(ADDRESS, "a")

    archive.save(ADDRESS, b"one", "a")

    assert archive.read(ADDRESS, "a") == b"one"


def test_a_missing_object_is_downloaded_again_but_a_store_error_is_raised() -> None:
    archive, index, bucket = _archive()
    archive.save(ADDRESS, b"one", "a")
    bucket.objects.clear()

    assert archive.read(ADDRESS, "a") is None
    archive.save(ADDRESS, b"one", "a")
    assert archive.read(ADDRESS, "a") == b"one"
    assert len(index.rows) == 1
    bucket.objects.clear()
    bucket.error = "AccessDenied"
    with pytest.raises(S3Error):
        archive.read(ADDRESS, "a")

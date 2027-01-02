"""The Sejm ELI data of acts: metadata and the units of the HTML text.

With a source archive, every file is kept. The record of an act is read from the Sejm each
time; its text is read from the archive while the change date of the record stays the same.
An act with no HTML text has its PDF kept too. Only a whole file is kept. A failure of the
archive is logged and stops nothing: the file is then downloaded.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx

from agents.fetch.shared import Throttle
from config.settings import get_settings
from core.law_keys import check_law_key
from core.law_versions.html import Unit, parse_act
from storage.source_archive import SourceArchive

__all__ = ["SejmActSource"]

_log = logging.getLogger(__name__)

_API = "https://api.sejm.gov.pl/eli/acts/"
# The HTML of the Civil Code is about 3 MB; more than this is not a law.
_MAX_BYTES = 20 * 1024 * 1024
_TIMEOUT_S = 60.0
# A scanned or long act can be a large PDF: the Civil Code of 1964 is 35 MB.
_MAX_PDF_BYTES = 64 * 1024 * 1024
# A PDF ends with its end mark; some writers add a few bytes after it.
_PDF_TAIL = 1024
_THROTTLE = Throttle(lambda: get_settings().sejm_min_interval)


def _whole_text(body: bytes) -> bool:
    """Say if *body* is a whole page of an act: one that is cut off or empty is not kept."""
    if not body.rstrip().endswith(b"</html>"):
        return False
    try:
        page = body.decode("utf-8")  # strict, as units() reads it
    except UnicodeDecodeError:
        return False
    return bool(parse_act(page))


def _whole_pdf(body: bytes) -> bool:
    """Say if *body* has the start and the end mark of a PDF file."""
    return body.startswith(b"%PDF") and b"%%EOF" in body[-_PDF_TAIL:]


class SejmActSource:
    """One run of the update; it keeps what it has read."""

    def __init__(
        self, client: httpx.Client | None = None, archive: SourceArchive | None = None
    ) -> None:
        self._client = client or httpx.Client(timeout=_TIMEOUT_S)
        self._archive = archive
        self._read: dict[str, bytes] = {}
        self._metas: dict[str, dict[str, Any]] = {}

    def meta(self, act: str) -> dict[str, Any]:
        path = check_law_key(act)
        if path not in self._metas:
            body = self._get(path)
            meta = json.loads(body)
            if self._archive:
                changed = str(meta.get("changeDate") or "")
                self._save(self._archive, path, body, changed)
                if not meta.get("textHTML") and meta.get("textPDF"):
                    self._keep_pdf(self._archive, f"{path}/text.pdf", changed)
            self._metas[path] = meta
        return self._metas[path]

    def units(self, act: str) -> list[Unit]:
        return parse_act(self._text(check_law_key(act)).decode("utf-8"))

    def close(self) -> None:
        self._client.close()
        self._read.clear()
        self._metas.clear()

    def _text(self, act: str) -> bytes:
        path = f"{act}/text.html"
        if not self._archive or path in self._read:
            return self._get(path)
        changed = str(self.meta(act).get("changeDate") or "")
        saved = self._saved(self._archive, path, changed)
        if saved is not None:
            self._read[path] = saved
            return saved
        body = self._get(path)
        if _whole_text(body):
            self._save(self._archive, path, body, changed)
        else:
            _log.warning("text not kept, it is not a whole act: path=%s", path)
        return body

    def _keep_pdf(self, archive: SourceArchive, path: str, changed: str) -> None:
        """Keep a PDF for later use; the build does not read it, so a failure stops nothing."""
        if self._saved(archive, path, changed) is not None:
            return
        try:
            body = self._get(path)
        except (httpx.HTTPError, ValueError) as error:
            _log.warning("PDF not kept: path=%s error=%s", path, type(error).__name__)
            return
        del self._read[path]  # nothing reads it in this run
        if _whole_pdf(body):
            self._save(archive, path, body, changed)
        else:
            _log.warning("PDF not kept, it is not a whole PDF: path=%s", path)

    def _saved(self, archive: SourceArchive, path: str, changed: str) -> bytes | None:
        try:
            return archive.read(_API + path, changed)
        except Exception as error:
            _log.warning("source archive not read: path=%s error=%s", path, type(error).__name__)
            return None

    def _save(self, archive: SourceArchive, path: str, body: bytes, changed: str) -> None:
        try:
            archive.save(_API + path, body, changed)
        except Exception as error:
            _log.warning("source file not kept: path=%s error=%s", path, type(error).__name__)

    def _get(self, path: str) -> bytes:
        limit = _MAX_PDF_BYTES if path.endswith(".pdf") else _MAX_BYTES
        if path not in self._read:
            _THROTTLE.wait()
            body = bytearray()
            with self._client.stream("GET", _API + path) as response:
                response.raise_for_status()
                for part in response.iter_bytes():
                    body += part
                    if len(body) > limit:
                        raise ValueError(f"{path} is larger than {limit} bytes")
            self._read[path] = bytes(body)
        return self._read[path]

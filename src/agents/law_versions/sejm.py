"""The Sejm ELI data of acts: metadata and the units of the HTML text."""

from __future__ import annotations

import json
from typing import Any

import httpx

from agents.fetch.shared import Throttle
from config.settings import get_settings
from core.law_keys import check_law_key
from core.law_versions.html import Unit, parse_act

__all__ = ["SejmActSource"]

_API = "https://api.sejm.gov.pl/eli/acts/"
# The HTML of the Civil Code is about 3 MB; more than this is not a law.
_MAX_BYTES = 20 * 1024 * 1024
_TIMEOUT_S = 60.0
_THROTTLE = Throttle(lambda: get_settings().sejm_min_interval)


class SejmActSource:
    """One run of the update; it keeps what it has read."""

    def __init__(self, client: httpx.Client | None = None) -> None:
        self._client = client or httpx.Client(timeout=_TIMEOUT_S)
        self._read: dict[str, bytes] = {}

    def meta(self, act: str) -> dict[str, Any]:
        return json.loads(self._get(check_law_key(act)))

    def units(self, act: str) -> list[Unit]:
        return parse_act(self._get(f"{check_law_key(act)}/text.html").decode("utf-8"))

    def close(self) -> None:
        self._client.close()
        self._read.clear()

    def _get(self, path: str) -> bytes:
        if path not in self._read:
            _THROTTLE.wait()
            body = bytearray()
            with self._client.stream("GET", _API + path) as response:
                response.raise_for_status()
                for part in response.iter_bytes():
                    body += part
                    if len(body) > _MAX_BYTES:
                        raise ValueError(f"{path} is larger than {_MAX_BYTES} bytes")
            self._read[path] = bytes(body)
        return self._read[path]

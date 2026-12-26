"""Celery task that packs the Git repository of document versions.

The repository holds three small files for each version until a run packs them.
"""

from __future__ import annotations

import logging

from config.settings import get_settings
from storage.git_versions import GitVersionRepository
from tasks.celery_app import PACK_VERSIONS, app

_log = logging.getLogger(__name__)

__all__ = ["pack_document_versions"]


@app.task(name=PACK_VERSIONS)
def pack_document_versions() -> bool:
    """Pack the repository; return False when there is none yet or another run packs it."""
    packed = GitVersionRepository(get_settings().document_versions_path).pack()
    _log.info("version repository pack done: packed=%s", packed)
    return packed

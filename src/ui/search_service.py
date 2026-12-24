"""Builds the hybrid search for the pages. One client per process for each server."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import NoReturn

import streamlit as st

from config.settings import get_settings
from core.embeddings import EmbeddingClient
from core.search.errors import SearchSourceError
from core.search.hybrid import HybridSearch, QueryEmbedder
from storage.qdrant import QdrantStore
from ui.components.auth import get_store

_log = logging.getLogger(__name__)


class _NotConfigured:
    """Stands in for an embedding client with bad settings: the text search still works."""

    def embed(self, texts: Sequence[str]) -> NoReturn:
        raise SearchSourceError("the embedding client is not configured")


@st.cache_resource
def _embedder() -> QueryEmbedder:
    settings = get_settings()
    try:
        return EmbeddingClient(settings, timeout=settings.search_embedding_timeout)
    except ValueError as exc:  # EmbeddingConfigError, or a number out of range
        _log.error("embedding client not configured: %s", exc)
        return _NotConfigured()


@st.cache_resource
def _vectors() -> QdrantStore:
    return QdrantStore()


def get_search() -> HybridSearch:
    """Return the hybrid search over the shared store and clients."""
    return HybridSearch(
        get_store().search_reader(), _embedder(), _vectors(), get_settings().search_min_similarity
    )

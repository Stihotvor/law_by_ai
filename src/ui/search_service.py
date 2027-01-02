"""Builds the hybrid search for the pages. One client per process for each server."""

from __future__ import annotations

import logging
from typing import NoReturn

import streamlit as st

from config.settings import get_settings
from core.embeddings import EmbeddingClient
from core.law_versions.search import LawWordingSearch
from core.search.cited_answers import CitedAnswerService
from core.search.errors import SearchSourceError
from core.search.hybrid import FoundDocument, HybridSearch, QueryEmbedder
from core.search.similar import similar_documents
from storage.qdrant import QdrantStore
from storage.qdrant_law import QdrantLawStore
from ui.components.auth import get_store

_log = logging.getLogger(__name__)


class _NotConfigured:
    """Stands in for an embedding client with bad settings: the text search still works."""

    def embed_query(self, query: str) -> NoReturn:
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


@st.cache_resource
def _law_vectors() -> QdrantLawStore:
    return QdrantLawStore()


def get_law_vectors() -> QdrantLawStore:
    """Return the shared client of the article vectors."""
    return _law_vectors()


def get_law_search() -> LawWordingSearch:
    """Return the search of dated article wordings."""
    return LawWordingSearch(
        get_store().law_version_store(),
        _embedder(),
        _law_vectors(),
        get_settings().search_min_similarity,
    )


def find_similar_documents(document_id: str) -> tuple[FoundDocument, ...]:
    """Return the approved documents near one document that the caller has read."""
    return similar_documents(document_id, _vectors(), get_store().search_reader())


def get_answer_service() -> CitedAnswerService:
    """Return the cited answers over the shared store and clients."""
    settings, store = get_settings(), get_store()
    search = HybridSearch(
        store.search_reader(),
        _embedder(),
        _vectors(),
        settings.search_min_similarity,
        foreign_min_similarity=settings.search_foreign_min_similarity,
        weak_similarity=settings.search_weak_match_similarity,
    )

    def text(document_id: str) -> str | None:
        """The text for the article label; a failed read only drops the label."""
        try:
            row = store.get_document(document_id)
        except Exception as exc:
            _log.warning("article label read failed: %s", type(exc).__name__)
            return None
        return None if row is None else str(row["content"])

    return CitedAnswerService(search, store.answer_store(), settings.min_confidence, text)

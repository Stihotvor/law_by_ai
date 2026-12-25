"""Ports of the bureaucracy assistant."""

from typing import Protocol

from agents.bureaucracy_assistant.types import Candidate


class ProcedureRetriever(Protocol):
    """Finds procedures for a question. Best first. Score is absolute."""

    def search(self, question: str, limit: int) -> list[Candidate]:
        """Return up to `limit` candidates; score 0.0 means no term overlap."""
        ...

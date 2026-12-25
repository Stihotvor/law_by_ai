"""Fakes for the init procedures step: an in-memory repository and a store that has it."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from factories.bootstrap import FakeStore
from fakes.procedures import RepositoryStub

from core.procedures import ImportResult, Procedure, ProcedureSummary, RevisionInfo, RevisionState


class FakeProcedureRepository(RepositoryStub):
    """In-memory procedure repository: revisions per slug, newest first."""

    def __init__(self) -> None:
        self.procedures: dict[str, Procedure] = {}
        self.revisions: dict[str, list[RevisionInfo]] = {}
        self.error: Exception | None = None
        self.flags: list[bool] = []

    def save(
        self,
        procedure: Procedure,
        actor: str,
        *,
        only_if_owner: bool = False,
        approved: bool = False,
    ) -> ImportResult:
        """Save a new revision unless the content is the same; record the flag."""
        self.flags.append(only_if_owner)
        if self.error is not None:
            raise self.error
        history = self.revisions.setdefault(procedure.slug, [])
        if only_if_owner and history and history[0].actor != actor:
            return ImportResult(
                slug=procedure.slug,
                revision=history[0].revision,
                state=history[0].state,
                changed=False,
                skipped=True,
            )
        if self.procedures.get(procedure.slug) == procedure:
            return ImportResult(
                slug=procedure.slug, revision=len(history), state=history[0].state, changed=False
            )
        self.procedures[procedure.slug] = procedure
        number = len(history) + 1
        state = RevisionState.APPROVED if approved else RevisionState.DRAFT
        info = RevisionInfo(revision=number, actor=actor, created_at=datetime.now(UTC), state=state)
        history.insert(0, info)
        return ImportResult(slug=procedure.slug, revision=number, state=state, changed=True)

    def get(self, slug: str) -> Procedure | None:
        """Return the procedure or None."""
        return self.procedures.get(slug)

    def list_revisions(self, slug: str, limit: int) -> list[RevisionInfo]:
        """Return up to *limit* revisions, newest first."""
        return self.revisions.get(slug, [])[:limit]

    def list(self) -> list[ProcedureSummary]:
        """Return no summaries (init does not list)."""
        return []


@dataclass
class SeedStore(FakeStore):
    """``FakeStore`` that also gives an in-memory procedure repository."""

    procedures: FakeProcedureRepository = field(default_factory=FakeProcedureRepository)

    def procedure_repository(self) -> FakeProcedureRepository:
        """Return the in-memory repository."""
        self._call("procedure_repository")
        return self.procedures

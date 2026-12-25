"""Port between the procedure service and the procedure store."""

from typing import Protocol

from .models import (
    ImportResult,
    PendingDraft,
    Procedure,
    ProcedureSummary,
    RevisionDetail,
    RevisionInfo,
)


class ProcedureRepository(Protocol):
    """Procedure store. Each call opens and closes its own session."""

    def save(
        self,
        procedure: Procedure,
        actor: str,
        *,
        only_if_owner: bool = False,
        approved: bool = False,
    ) -> ImportResult:
        """Store *procedure* as a new draft by *actor*, or write nothing if identical.

        With *approved* the new revision is approved by *actor* and becomes current in the
        same transaction. An identical newest revision keeps its state.

        Identical means ``procedure.content()`` equals the newest revision content, draft or
        approved; without *only_if_owner* the actor does not count. Then ``changed=False``.
        With *only_if_owner*, if the newest revision exists and was written by
        another actor, nothing is written and the result has ``skipped=True``,
        ``changed=False`` and the newest revision. A new slug or the same actor
        continues as without the flag.
        Raises ``ProcedureStoreError`` on a store failure, with the cause chained.
        """
        ...

    def get(self, slug: str) -> Procedure | None:
        """Return the newest approved revision, or ``None`` if there is none."""
        ...

    def approve(self, slug: str, revision: int, approver: str) -> RevisionInfo | None:
        """Approve one revision and return it, or ``None`` if unknown.

        It becomes current unless a newer revision is approved already. An approved
        revision is returned unchanged.
        Raises ``ProcedureStoreError`` on a store failure; then nothing is written.
        """
        ...

    def list_drafts(self, limit: int) -> list[PendingDraft]:
        """Return up to *limit* drafts newer than the approved revision, newest first.

        Raises ``ProcedureStoreError`` on a store failure, with the cause chained.
        """
        ...

    def list_revisions(self, slug: str, limit: int) -> list[RevisionInfo]:
        """Return up to *limit* revisions of *slug*, newest first; ``[]`` if unknown.

        Raises ``ProcedureStoreError`` on a store failure, with the cause chained.
        """
        ...

    def get_revision(self, slug: str, revision: int) -> RevisionDetail | None:
        """Return one revision of *slug* with its content, or ``None`` if unknown.

        This is the only method that returns stored revision content.
        Raises ``ProcedureStoreError`` on a store failure, with the cause chained.
        """
        ...

    def list(self) -> list[ProcedureSummary]:
        """Return a summary of every procedure with an approved revision, sorted by slug."""
        ...

"""Port between the procedure service and the procedure store."""

from typing import Protocol

from .models import ImportResult, Procedure, ProcedureSummary, RevisionDetail, RevisionInfo


class ProcedureRepository(Protocol):
    """Procedure store. Each call opens and closes its own session."""

    def save(
        self, procedure: Procedure, actor: str, *, only_if_owner: bool = False
    ) -> ImportResult:
        """Store *procedure* as a new revision by *actor*, or write nothing if identical.

        Identical means ``procedure.content()``
        equals the latest revision content; without *only_if_owner* the actor does not
        count. Then ``changed=False``.
        With *only_if_owner*, if the newest revision exists and was written by
        another actor, nothing is written and the result has ``skipped=True``,
        ``changed=False`` and the current revision. A new slug or the same actor
        continues as without the flag.
        Raises ``ProcedureStoreError`` on a store failure, with the cause chained.
        """
        ...

    def get(self, slug: str) -> Procedure | None:
        """Return the current procedure with its ``revision``, or ``None`` if not found."""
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
        """Return a summary of every stored procedure, sorted by slug."""
        ...

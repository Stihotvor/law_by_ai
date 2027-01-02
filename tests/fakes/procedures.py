"""Shared in-memory ProcedureRepository fake."""

from datetime import UTC, date, datetime
from pathlib import Path

from core.procedures import (
    ImportResult,
    PendingDraft,
    Procedure,
    ProcedureStoreError,
    ProcedureSummary,
    RevisionDetail,
    RevisionInfo,
    parse_procedure_yaml,
)

_NOW = datetime(2026, 11, 27, tzinfo=UTC)
SEED_DIR = Path(__file__).resolve().parents[2] / "data" / "procedures"


def load_seed_procedures() -> dict[str, Procedure]:
    """Return the real seed procedures by slug, at revision 1 as after a first import."""
    seeds: dict[str, Procedure] = {}
    for path in sorted(SEED_DIR.glob("*.yaml")):
        text = path.read_text(encoding="utf-8")
        procedure = parse_procedure_yaml(text, date.today(), source=path.name)
        seeds[procedure.slug] = procedure.model_copy(update={"revision": 1})
    return seeds


class RepositoryStub:
    """Every method of the ``ProcedureRepository`` port, refusing. A fake overrides what it uses."""

    def save(
        self,
        procedure: Procedure,
        actor: str,
        *,
        only_if_owner: bool = False,
        approved: bool = False,
    ) -> ImportResult:
        raise NotImplementedError

    def approve(self, slug: str, revision: int, approver: str) -> RevisionInfo | None:
        raise NotImplementedError

    def list_drafts(self, limit: int) -> list[PendingDraft]:
        raise NotImplementedError

    def get(self, slug: str) -> Procedure | None:
        raise NotImplementedError

    def get_revision(self, slug: str, revision: int) -> RevisionDetail | None:
        raise NotImplementedError

    def list_revisions(self, slug: str, limit: int) -> list[RevisionInfo]:
        raise NotImplementedError

    def list(self) -> list[ProcedureSummary]:
        raise NotImplementedError


class InMemoryProcedureRepository(RepositoryStub):
    """In-memory store: reads are recorded, `save` is counted and not supported.

    `fail_get` and `fail_list` raise `ProcedureStoreError`; slugs in `hide` read as missing.
    """

    def __init__(
        self,
        items: dict[str, Procedure] | None = None,
        *,
        fail_get: bool = False,
        fail_list: bool = False,
        hide: frozenset[str] = frozenset(),
    ) -> None:
        self.items = items if items is not None else {}
        self.fail_get = fail_get
        self.fail_list = fail_list
        self.hide = hide
        self.writes = 0
        self.got: list[str] = []
        self.flags: list[bool] = []

    def save(
        self,
        procedure: Procedure,
        actor: str,
        *,
        only_if_owner: bool = False,
        approved: bool = False,
    ) -> ImportResult:
        self.writes += 1
        self.flags.append(only_if_owner)
        raise NotImplementedError

    def get(self, slug: str) -> Procedure | None:
        self.got.append(slug)
        if self.fail_get:
            raise ProcedureStoreError("down")
        return None if slug in self.hide else self.items.get(slug)

    def list_drafts(self, limit: int) -> list[PendingDraft]:
        return []

    def list_revisions(self, slug: str, limit: int) -> list[RevisionInfo]:
        return []

    def list(self) -> list[ProcedureSummary]:
        if self.fail_list:
            raise ProcedureStoreError("down")
        return [
            ProcedureSummary(
                slug=p.slug,
                title=p.title,
                revision=p.revision or 1,
                updated_at=_NOW,
                aliases=p.aliases,
                translations=p.translations,
            )
            for _, p in sorted(self.items.items())
        ]

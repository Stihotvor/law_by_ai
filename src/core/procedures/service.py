"""Procedure service: the one entry point for seed, upload page and assistant.

Uses only the ``ProcedureRepository`` port. The admin check runs before any
store call; the actor comes from the request principal, never from an argument.
"""

import re
from collections.abc import Callable
from datetime import date

from core.security import ADMIN, RequestPrincipal, require_admin_principal

from .errors import ApprovalRefusedError, ProcedureNotFoundError, ProcedureValidationError
from .models import (
    KEBAB_PATTERN,
    MAX_SLUG_CHARS,
    MAX_STEP_KEY_CHARS,
    MAX_STEP_TEXT_CHARS,
    MAX_STEPS,
    ImportResult,
    PendingDraft,
    Procedure,
    ProcedureSummary,
    RevisionDetail,
    RevisionInfo,
)
from .parse import DEFAULT_SOURCE, MAX_YAML_BYTES, parse_procedure_yaml
from .ports import ProcedureRepository
from .render import revision_diff

_SLUG = re.compile(KEBAB_PATTERN)
# Page size of the history and of the draft list; must match MAX_REVISION_LIMIT of the store.
MAX_REVISIONS = 100


def may_approve(approver: RequestPrincipal, uploaded_by: str) -> bool:
    """Say who may approve a draft. This is the only place that decides it.

    Any admin may, also the one who uploaded the draft: a small tenant can have one admin.
    For a second-admin rule, also require ``approver.email != uploaded_by``.
    """
    return approver.role == ADMIN


def check_caps(procedure: Procedure, source: str) -> None:
    """Refuse a procedure that could not be saved as an answer. Reasons never hold step text."""
    if len(procedure.slug) > MAX_SLUG_CHARS:
        raise ProcedureValidationError(
            source, None, f"slug is too long: over {MAX_SLUG_CHARS} characters"
        )
    if len(procedure.steps) > MAX_STEPS:
        raise ProcedureValidationError(source, None, f"too many steps: over {MAX_STEPS}")
    for step in procedure.steps:
        if len(step.key) > MAX_STEP_KEY_CHARS:
            raise ProcedureValidationError(
                source, step.key, f"step key is too long: over {MAX_STEP_KEY_CHARS} characters"
            )
        texts = [("text", step.text), ("text_pl", step.text_pl or "")]
        texts += [(f"{lang} text", t.text or "") for lang, t in step.translations.items()]
        for name, value in texts:
            if len(value) > MAX_STEP_TEXT_CHARS:
                raise ProcedureValidationError(
                    source,
                    step.key,
                    f"step {name} is too long: over {MAX_STEP_TEXT_CHARS} characters",
                )


class ProcedureService:
    """Admin import and read access to curated procedures."""

    def __init__(
        self, repository: ProcedureRepository, *, today: Callable[[], date] = date.today
    ) -> None:
        self._repository = repository
        self._today = today

    def import_procedure(
        self,
        text: str,
        *,
        source: str = DEFAULT_SOURCE,
        only_if_owner: bool = False,
        approved: bool = False,
    ) -> ImportResult:
        """Parse *text* and store it as a draft of the current admin.

        *source* names the input (for example a file name) in validation errors.
        With *only_if_owner* the store skips the write when the newest revision was
        saved by another actor (``ImportResult.skipped``). With *approved* a new revision
        is current at once: only the seed uses it, for the files that ship with the app.

        Raises:
            PrincipalRequiredError: no admin principal (nothing is parsed or stored).
            ProcedureValidationError: the YAML is invalid or breaks a step, text or key
                cap (nothing is stored).
            ProcedureStoreError: the store failed (cause chained by the repository).
        """
        actor = require_admin_principal().email
        procedure = parse_procedure_yaml(text, self._today(), source=source)
        check_caps(procedure, source)
        return self._repository.save(
            procedure, actor, only_if_owner=only_if_owner, approved=approved
        )

    def import_procedure_bytes(self, data: bytes, *, source: str = DEFAULT_SOURCE) -> ImportResult:
        """Check size and UTF-8 of uploaded *data*, then store it as a draft.

        Errors never include the input content.

        Raises:
            PrincipalRequiredError: no admin principal (nothing is checked or stored).
            ProcedureValidationError: too large, not UTF-8, or invalid YAML.
            ProcedureStoreError: the store failed.
        """
        require_admin_principal()
        if len(data) > MAX_YAML_BYTES:
            raise ProcedureValidationError(source, None, f"too large: over {MAX_YAML_BYTES} bytes")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise ProcedureValidationError(source, None, "file is not valid UTF-8") from None
        return self.import_procedure(text, source=source)

    def approve_revision(self, slug: str, revision: int) -> RevisionInfo:
        """Approve one revision as the current admin and return it.

        Readers see the newest approved revision. An approved revision stays unchanged.

        Raises:
            PrincipalRequiredError: no admin principal (nothing is read).
            ApprovalRefusedError: ``may_approve`` refuses this admin (nothing changes).
            ProcedureNotFoundError: unknown or malformed *slug*, or unknown *revision*.
            ProcedureStoreError: the store failed (nothing changes).
        """
        principal = require_admin_principal()
        draft = self.get_revision(slug, revision)
        if not may_approve(principal, draft.actor):
            raise ApprovalRefusedError
        approved = self._repository.approve(slug, revision, principal.email)
        if approved is None:
            raise ProcedureNotFoundError
        return approved

    def list_drafts(self) -> list[PendingDraft]:
        """Return up to ``MAX_REVISIONS`` drafts that wait for approval, newest first (admin)."""
        require_admin_principal()
        return self._repository.list_drafts(MAX_REVISIONS)

    def list_revisions(self, slug: str) -> list[RevisionInfo]:
        """Return up to ``MAX_REVISIONS`` revisions, newest first (admin only).

        A malformed *slug* gives ``[]`` without a store call.
        """
        require_admin_principal()
        if not _SLUG.fullmatch(slug):
            return []
        return self._repository.list_revisions(slug, MAX_REVISIONS)

    def get_revision(self, slug: str, revision: int) -> RevisionDetail:
        """Return one revision with its content (admin only).

        Raises:
            PrincipalRequiredError: no admin principal (nothing is read).
            ProcedureNotFoundError: unknown or malformed *slug*, or unknown *revision*.
            ProcedureStoreError: the store failed.
        """
        require_admin_principal()
        found = self._repository.get_revision(slug, revision) if _SLUG.fullmatch(slug) else None
        if found is None:
            raise ProcedureNotFoundError
        return found

    def diff_revisions(self, slug: str, old: int, new: int) -> str:
        """Return a unified text diff from *old* to *new*; empty when the content is equal.

        Raises the errors of ``get_revision``, and ``ValueError`` when *old* equals *new*
        (a programming error).
        """
        require_admin_principal()
        if old == new:
            raise ValueError("the two revisions must be different")
        return revision_diff(self.get_revision(slug, old), self.get_revision(slug, new))

    def get_procedure(self, slug: str) -> Procedure | None:
        """Return the newest approved revision, or ``None`` if none or *slug* is malformed."""
        if not _SLUG.fullmatch(slug):
            return None
        return self._repository.get(slug)

    def list_procedures(self) -> list[ProcedureSummary]:
        """Return the approved procedures sorted by slug (the repository sorts)."""
        return self._repository.list()

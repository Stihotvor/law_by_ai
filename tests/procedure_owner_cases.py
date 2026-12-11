"""Shared owner-rule cases for ``ProcedureRepository.save(..., only_if_owner=...)``.

Plain data, used against the in-memory fake (unit) and PostgreSQL (integration),
so the two cannot drift apart. ``revision_delta`` is the result revision minus the
revision before the call (``0`` before a new slug).
"""

from dataclasses import dataclass

CALLER = "system:seed"
OTHER = "admin@example.com"


@dataclass(frozen=True)
class OwnerCase:
    """One call of ``save`` and what it must return."""

    name: str
    newest_actor: str | None
    same_content: bool
    flag: bool
    changed: bool
    skipped: bool
    revision_delta: int


CASES: tuple[OwnerCase, ...] = (
    OwnerCase("new_slug", None, False, True, True, False, 1),
    OwnerCase("same_actor_equal", CALLER, True, True, False, False, 0),
    OwnerCase("same_actor_changed", CALLER, False, True, True, False, 1),
    OwnerCase("other_actor_equal", OTHER, True, True, False, True, 0),
    OwnerCase("other_actor_changed", OTHER, False, True, False, True, 0),
    OwnerCase("flag_off_other_actor", OTHER, False, False, True, False, 1),
)

"""Saved checklist progress: the tick record, the repository port and the input rules.

One tick says that a user confirmed one step of one procedure, on the revision that was
current at that time. The tenant never travels as an argument: the adapter reads it from
the tenant context once per call. No I/O. The caps match the CHECK constraints and the
columns of ``procedure_progress``.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

MAX_STEP_KEY_LENGTH: int = 64  # width of procedure_progress.step_key; = MAX_STEP_KEY_CHARS
MAX_SLUG_LENGTH: int = 128  # must match MAX_SLUG_CHARS (core.procedures.models)

# Duplicates core.procedures.models.KEBAB_PATTERN on purpose, as core.answers does: no
# dependency between the two core modules. A unit test pins the string literals equal.
_KEBAB_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


@dataclass(frozen=True)
class StepTick:
    """One ticked step: the procedure revision it was made on, and the time."""

    revision: int
    confirmed_at: datetime


# Ticks of one user: procedure slug -> step key -> tick.
Progress = dict[str, dict[str, StepTick]]


class ProgressStoreError(Exception):
    """A store failure. Holds the operation and the SQLSTATE only, no data."""

    def __init__(self, operation: str, sqlstate: str | None = None) -> None:
        super().__init__(f"progress store failed: operation={operation} sqlstate={sqlstate}")
        self.operation = operation
        self.sqlstate = sqlstate


class ProgressStore(Protocol):
    """Repository port. The tenant comes from the tenant context."""

    def confirm(self, user_id: str, slug: str, step_key: str, revision: int) -> bool:
        """Tick a step; ``False`` when *revision* or *step_key* is not current any more.

        A tick on an older revision is replaced. A repeated tick keeps the first time.
        """
        ...

    def withdraw(self, user_id: str, slug: str, step_key: str) -> None:
        """Remove the tick of a step. A missing tick is not an error."""
        ...

    def clear(self, user_id: str, slug: str) -> None:
        """Remove every tick of one procedure. No ticks is not an error."""
        ...

    def list_for_user(self, user_id: str) -> Progress:
        """Return every tick of this user; the procedure with the newest tick is first."""
        ...

    def purge_expired(self, retention_days: int, batch: int) -> int:
        """Delete at most *batch* expired ticks of all tenants.

        The ticks of a user on one procedure expire together, *retention_days* after the last one.
        """
        ...


def _check_kebab(value: str, field: str, cap: int) -> None:
    if len(value) > cap or not _KEBAB_PATTERN.fullmatch(value):
        raise ValueError(f"{field} is invalid or longer than {cap}")


def validate_slug(slug: str) -> None:
    """Raise ``ValueError`` for a slug that is not kebab case or is too long."""
    _check_kebab(slug, "slug", MAX_SLUG_LENGTH)


def validate_step_ref(slug: str, step_key: str) -> None:
    """Raise ``ValueError`` for a slug or a step key that is not kebab case or is too long."""
    _check_kebab(slug, "slug", MAX_SLUG_LENGTH)
    _check_kebab(step_key, "step_key", MAX_STEP_KEY_LENGTH)


def validate_revision(revision: int) -> None:
    """Raise ``ValueError`` unless *revision* is at least 1."""
    if revision < 1:
        raise ValueError("revision must be at least 1")

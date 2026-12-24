"""View and diff of stored revisions: the service rules and the text rendering."""

from collections.abc import Callable
from datetime import UTC, date, datetime

import pytest
from fakes.procedures import RepositoryStub

from core.procedures import (
    Procedure,
    ProcedureNotFoundError,
    ProcedureService,
    ProcedureStoreError,
    RevisionDetail,
    RevisionState,
    Step,
    parse_procedure_yaml,
    revision_yaml,
)
from core.security import ADMIN, USER, PrincipalRequiredError, RequestPrincipal, principal_context

ADMIN_PRINCIPAL = RequestPrincipal(email="a@x.org", role=ADMIN)
LONG = "Weź paszport: " + "bardzo długi tekst " * 20 + "koniec."


def _detail(revision: int, *texts: str) -> RevisionDetail:
    steps = tuple(
        Step(
            key=f"step-{n}",
            text=text,
            source_url="https://example.gov.pl/a",
            last_checked=date(2026, 11, 1),
            verify_with_office="Ask.",
        )
        for n, text in enumerate(texts)
    )
    procedure = Procedure(
        schema_version=2,
        slug="pesel",
        title="PESEL",
        aliases=("PESEL",),
        steps=steps,
        revision=revision,
    )
    return RevisionDetail(
        revision=revision,
        actor="a@x.org",
        created_at=datetime(2026, 11, 1, tzinfo=UTC),
        state=RevisionState.APPROVED,
        procedure=procedure,
    )


class Repository(RepositoryStub):
    """Holds three revisions of "pesel"; the third equals the first."""

    def __init__(self) -> None:
        self.items = {
            1: _detail(1, "One.", LONG),
            2: _detail(2, "One, changed.", LONG),
            3: _detail(3, "One.", LONG),
        }
        self.calls: list[tuple[str, int]] = []
        self.error: Exception | None = None

    def get_revision(self, slug: str, revision: int) -> RevisionDetail | None:
        self.calls.append((slug, revision))
        if self.error is not None:
            raise self.error
        return self.items.get(revision) if slug == "pesel" else None


@pytest.fixture
def repo() -> Repository:
    return Repository()


CALLS: list[Callable[[ProcedureService], object]] = [
    lambda service: service.get_revision("pesel", 1),
    lambda service: service.diff_revisions("pesel", 1, 2),
]


@pytest.mark.parametrize("call", CALLS, ids=["view", "diff"])
@pytest.mark.parametrize("principal", [None, RequestPrincipal(email="u@x.org", role=USER)])
def test_non_admin_reads_nothing(
    repo: Repository,
    call: Callable[[ProcedureService], object],
    principal: RequestPrincipal | None,
) -> None:
    """Scenario: a non-admin cannot read a revision."""
    with principal_context(principal), pytest.raises(PrincipalRequiredError):
        call(ProcedureService(repo))
    assert repo.calls == []


def test_admin_views_an_old_revision(repo: Repository) -> None:
    with principal_context(ADMIN_PRINCIPAL):
        assert ProcedureService(repo).get_revision("pesel", 1) == repo.items[1]


@pytest.mark.parametrize(
    ("slug", "revision", "store_calls"),
    [("pesel", 9, 1), ("pesel", 0, 1), ("other", 1, 1), ("Bad Slug", 1, 0)],
)
def test_unknown_revision_is_not_found(
    repo: Repository, slug: str, revision: int, store_calls: int
) -> None:
    with principal_context(ADMIN_PRINCIPAL), pytest.raises(ProcedureNotFoundError) as info:
        ProcedureService(repo).get_revision(slug, revision)
    assert slug not in str(info.value)
    assert len(repo.calls) == store_calls


def test_diff_shows_only_the_changed_step(repo: Repository) -> None:
    with principal_context(ADMIN_PRINCIPAL):
        diff = ProcedureService(repo).diff_revisions("pesel", 1, 2)
    lines = diff.splitlines()
    assert lines[:2] == ["--- revision 1", "+++ revision 2"]
    changed = [line for line in lines[2:] if line[0] in "+-"]
    assert changed == ["-  text: One.", "+  text: One, changed."]


def test_diff_of_equal_content_is_empty(repo: Repository) -> None:
    with principal_context(ADMIN_PRINCIPAL):
        assert ProcedureService(repo).diff_revisions("pesel", 1, 3) == ""


def test_diff_needs_two_different_revisions(repo: Repository) -> None:
    with principal_context(ADMIN_PRINCIPAL), pytest.raises(ValueError, match="different"):
        ProcedureService(repo).diff_revisions("pesel", 2, 2)
    assert repo.calls == []


def test_diff_with_an_unknown_revision_is_not_found(repo: Repository) -> None:
    with principal_context(ADMIN_PRINCIPAL), pytest.raises(ProcedureNotFoundError):
        ProcedureService(repo).diff_revisions("pesel", 1, 9)


def test_store_error_propagates(repo: Repository) -> None:
    repo.error = ProcedureStoreError("down")
    with principal_context(ADMIN_PRINCIPAL), pytest.raises(ProcedureStoreError):
        ProcedureService(repo).get_revision("pesel", 1)


def test_yaml_can_be_imported_again() -> None:
    """An admin restores an old revision with the text that the page shows."""
    detail = _detail(4, "One.", LONG)
    text = revision_yaml(detail)
    assert LONG in text  # one line, Polish letters kept
    again = parse_procedure_yaml(text, date(2026, 12, 1))
    assert again.content() == detail.procedure.content()

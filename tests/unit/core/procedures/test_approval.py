"""Approval of a draft: who may approve, what is refused, and the list of drafts."""

from datetime import UTC, date, datetime

import pytest
from fakes.procedures import RepositoryStub

from core.procedures import (
    ApprovalRefusedError,
    PendingDraft,
    Procedure,
    ProcedureNotFoundError,
    ProcedureService,
    ProcedureStoreError,
    RevisionDetail,
    RevisionInfo,
    RevisionState,
    Step,
)
from core.procedures import service as service_module
from core.procedures.service import MAX_REVISIONS, may_approve
from core.security import ADMIN, USER, PrincipalRequiredError, RequestPrincipal, principal_context

WHEN = datetime(2026, 11, 1, tzinfo=UTC)
UPLOADER = RequestPrincipal(email="up@x.org", role=ADMIN)
SECOND_ADMIN = RequestPrincipal(email="b@x.org", role=ADMIN)
READER = RequestPrincipal(email="u@x.org", role=USER)


def _procedure() -> Procedure:
    step = Step(
        key="one",
        text="One.",
        source_url="https://example.gov.pl/a",
        last_checked=date(2026, 11, 1),
        verify_with_office="Ask.",
    )
    return Procedure(schema_version=1, slug="pesel", title="PESEL", steps=(step,))


class Repository(RepositoryStub):
    """Holds one draft: revision 2 of "pesel", uploaded by ``UPLOADER``."""

    def __init__(self) -> None:
        self.approvals: list[tuple[str, int, str]] = []
        self.error: Exception | None = None
        self.gone = False
        self.limits: list[int] = []

    def get_revision(self, slug: str, revision: int) -> RevisionDetail | None:
        if (slug, revision) != ("pesel", 2):
            return None
        return RevisionDetail(
            revision=2,
            actor=UPLOADER.email,
            created_at=WHEN,
            state=RevisionState.DRAFT,
            procedure=_procedure(),
        )

    def approve(self, slug: str, revision: int, approver: str) -> RevisionInfo | None:
        if self.error is not None:
            raise self.error
        if self.gone:
            return None
        self.approvals.append((slug, revision, approver))
        return RevisionInfo(
            revision=revision,
            actor=UPLOADER.email,
            created_at=WHEN,
            state=RevisionState.APPROVED,
            approved_by=approver,
            approved_at=WHEN,
        )

    def list_drafts(self, limit: int) -> list[PendingDraft]:
        self.limits.append(limit)
        return []


@pytest.fixture
def repo() -> Repository:
    return Repository()


@pytest.mark.parametrize("approver", [UPLOADER, SECOND_ADMIN], ids=["uploader", "second"])
def test_any_admin_approves(repo: Repository, approver: RequestPrincipal) -> None:
    """Scenario: an approval makes the draft current."""
    with principal_context(approver):
        approved = ProcedureService(repo).approve_revision("pesel", 2)
    assert (approved.state, approved.approved_by) == (RevisionState.APPROVED, approver.email)
    assert repo.approvals == [("pesel", 2, approver.email)]


@pytest.mark.parametrize("principal", [None, READER], ids=["none", "user"])
def test_non_admin_cannot_approve_or_list(
    repo: Repository, principal: RequestPrincipal | None
) -> None:
    """Scenario: a non-admin cannot approve."""
    service = ProcedureService(repo)
    with principal_context(principal):
        with pytest.raises(PrincipalRequiredError):
            service.approve_revision("pesel", 2)
        with pytest.raises(PrincipalRequiredError):
            service.list_drafts()
    assert repo.approvals == []
    assert repo.limits == []


def test_the_rule_is_the_only_gate_for_an_admin(
    repo: Repository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second-admin rule needs a change of ``may_approve`` only: it gets both people."""

    def second_admin(approver: RequestPrincipal, uploaded_by: str) -> bool:
        return may_approve(approver, uploaded_by) and approver.email != uploaded_by

    monkeypatch.setattr(service_module, "may_approve", second_admin)
    with principal_context(UPLOADER), pytest.raises(ApprovalRefusedError):
        ProcedureService(repo).approve_revision("pesel", 2)
    assert repo.approvals == []
    with principal_context(SECOND_ADMIN):
        ProcedureService(repo).approve_revision("pesel", 2)
    assert len(repo.approvals) == 1


def test_a_user_may_not_approve_by_the_rule() -> None:
    assert may_approve(READER, UPLOADER.email) is False


@pytest.mark.parametrize(("slug", "revision"), [("pesel", 9), ("other", 2), ("Bad Slug", 2)])
def test_unknown_revision_is_not_found(repo: Repository, slug: str, revision: int) -> None:
    with principal_context(SECOND_ADMIN), pytest.raises(ProcedureNotFoundError):
        ProcedureService(repo).approve_revision(slug, revision)
    assert repo.approvals == []


def test_a_revision_that_vanishes_is_not_found(repo: Repository) -> None:
    repo.gone = True
    with principal_context(SECOND_ADMIN), pytest.raises(ProcedureNotFoundError):
        ProcedureService(repo).approve_revision("pesel", 2)


def test_store_error_propagates(repo: Repository) -> None:
    repo.error = ProcedureStoreError("down")
    with principal_context(SECOND_ADMIN), pytest.raises(ProcedureStoreError):
        ProcedureService(repo).approve_revision("pesel", 2)


def test_admin_lists_a_capped_number_of_drafts(repo: Repository) -> None:
    with principal_context(SECOND_ADMIN):
        assert ProcedureService(repo).list_drafts() == []
    assert repo.limits == [MAX_REVISIONS]

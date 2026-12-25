"""ProcedureService.list_revisions and import_procedure_bytes (T2). No database."""

from datetime import UTC, date, datetime

import pytest
from fakes.procedures import RepositoryStub

from core.procedures import (
    MAX_YAML_BYTES,
    ImportResult,
    Procedure,
    ProcedureService,
    ProcedureSummary,
    ProcedureValidationError,
    RevisionInfo,
    RevisionState,
)
from core.procedures.service import MAX_REVISIONS
from core.security import ADMIN, USER, PrincipalRequiredError, RequestPrincipal, principal_context

TODAY = date(2026, 11, 27)

VALID = b"""\
schema_version: 1
slug: pesel
title: Title of pesel
steps:
  - key: get-form
    text: Get the form.
    source_url: https://example.gov.pl/form
    last_checked: 2026-11-01
    verify_with_office: Ask the office if the form is current.
"""


class FakeRepository(RepositoryStub):
    """Port double that records every call."""

    def __init__(self) -> None:
        self.saved: list[tuple[Procedure, str]] = []
        self.flags: list[bool] = []
        self.approvals: list[bool] = []
        self.revision_calls: list[tuple[str, int]] = []
        self.result = ImportResult(
            slug="pesel", revision=3, state=RevisionState.DRAFT, changed=True
        )

    @property
    def calls(self) -> int:
        return len(self.saved) + len(self.revision_calls)

    def save(
        self,
        procedure: Procedure,
        actor: str,
        *,
        only_if_owner: bool = False,
        approved: bool = False,
    ) -> ImportResult:
        self.flags.append(only_if_owner)
        self.approvals.append(approved)
        self.saved.append((procedure, actor))
        return self.result

    def list_revisions(self, slug: str, limit: int) -> list[RevisionInfo]:
        self.revision_calls.append((slug, limit))
        return [
            RevisionInfo(
                revision=1, actor="a@x.org", created_at=datetime.now(UTC), state=RevisionState.DRAFT
            )
        ]

    def get(self, slug: str) -> Procedure | None:
        return None

    def list(self) -> list[ProcedureSummary]:
        return []


def _service(repo: FakeRepository) -> ProcedureService:
    return ProcedureService(repo, today=lambda: TODAY)


def _admin() -> RequestPrincipal:
    return RequestPrincipal(email="a@x.org", role=ADMIN)


def test_no_principal_is_refused_first() -> None:
    repo = FakeRepository()
    with pytest.raises(PrincipalRequiredError):
        _service(repo).import_procedure_bytes(VALID)
    with pytest.raises(PrincipalRequiredError):
        _service(repo).list_revisions("pesel")
    assert repo.calls == 0


def test_non_admin_is_refused_first() -> None:
    repo = FakeRepository()
    with principal_context(RequestPrincipal(email="u@x.org", role=USER)):
        with pytest.raises(PrincipalRequiredError):
            _service(repo).import_procedure_bytes(VALID)
        with pytest.raises(PrincipalRequiredError):
            _service(repo).list_revisions("pesel")
    assert repo.calls == 0


def test_history_is_capped() -> None:
    repo = FakeRepository()
    with principal_context(_admin()):
        result = _service(repo).list_revisions("pesel")
    assert MAX_REVISIONS == 100
    assert repo.revision_calls == [("pesel", 100)]
    assert len(result) == 1


def test_bad_slug_gives_empty_history() -> None:
    repo = FakeRepository()
    with principal_context(_admin()):
        assert _service(repo).list_revisions("Bad Slug!") == []
    assert repo.calls == 0


def test_bytes_over_the_limit() -> None:
    repo = FakeRepository()
    data = b"SECRETMARK" * (MAX_YAML_BYTES // 10 + 1)
    assert len(data) > MAX_YAML_BYTES
    with principal_context(_admin()), pytest.raises(ProcedureValidationError) as exc:
        _service(repo).import_procedure_bytes(data, source="big.yaml")
    assert exc.value.step_key is None
    assert "big.yaml" in str(exc.value)
    assert "SECRETMARK" not in str(exc.value)
    assert repo.calls == 0


def _padded(size: int) -> bytes:
    """VALID preceded by one comment line so the total is exactly ``size`` bytes."""
    return b"#" * (size - len(VALID) - 1) + b"\n" + VALID


def test_bytes_at_exactly_the_limit_are_accepted() -> None:
    """QA-020: 262144 bytes is accepted, one more is too large."""
    repo = FakeRepository()
    data = _padded(MAX_YAML_BYTES)
    assert len(data) == MAX_YAML_BYTES
    with principal_context(_admin()):
        result = _service(repo).import_procedure_bytes(data)
    assert result == repo.result
    assert len(repo.saved) == 1


def test_one_byte_over_the_limit_is_too_large() -> None:
    repo = FakeRepository()
    data = _padded(MAX_YAML_BYTES + 1)
    assert len(data) == MAX_YAML_BYTES + 1
    with principal_context(_admin()), pytest.raises(ProcedureValidationError) as exc:
        _service(repo).import_procedure_bytes(data)
    assert "too large" in exc.value.reason
    assert repo.calls == 0


def test_oversize_without_admin_is_refused_by_principal_first() -> None:
    repo = FakeRepository()
    with pytest.raises(PrincipalRequiredError):
        _service(repo).import_procedure_bytes(b"x" * (MAX_YAML_BYTES + 1))
    user = RequestPrincipal(email="u@x.org", role=USER)
    with principal_context(user), pytest.raises(PrincipalRequiredError):
        _service(repo).import_procedure_bytes(b"x" * (MAX_YAML_BYTES + 1))
    assert repo.calls == 0


def test_oversize_non_utf8_reports_size_before_decode() -> None:
    repo = FakeRepository()
    with principal_context(_admin()), pytest.raises(ProcedureValidationError) as exc:
        _service(repo).import_procedure_bytes(b"\xff" * (MAX_YAML_BYTES + 1))
    assert "too large" in exc.value.reason
    assert repo.calls == 0


def test_non_utf8_bytes() -> None:
    repo = FakeRepository()
    with principal_context(_admin()), pytest.raises(ProcedureValidationError) as exc:
        _service(repo).import_procedure_bytes(b"\xff\xfe\x00")
    assert exc.value.step_key is None
    assert "xff" not in str(exc.value).lower()
    assert repo.calls == 0


def test_empty_bytes() -> None:
    repo = FakeRepository()
    with principal_context(_admin()), pytest.raises(ProcedureValidationError, match="top level"):
        _service(repo).import_procedure_bytes(b"")
    assert repo.calls == 0


def test_valid_bytes_are_saved_as_admin() -> None:
    repo = FakeRepository()
    with principal_context(_admin()):
        result = _service(repo).import_procedure_bytes(VALID)
    assert result == repo.result
    assert [actor for _, actor in repo.saved] == ["a@x.org"]


def test_package_exports() -> None:
    import core.procedures as pkg

    assert "RevisionInfo" in pkg.__all__
    assert "MAX_YAML_BYTES" in pkg.__all__

"""ProcedureService with an in-memory fake repository (T2). No database."""

from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from fakes.procedures import RepositoryStub

from core.answers import (
    MAX_CITATIONS,
    MAX_DOCUMENT_ID_LENGTH,
    MAX_PROCEDURE_SLUG_LENGTH,
    MAX_QUOTE_LENGTH,
)
from core.citations import Answer, ScoredHit, decide
from core.procedures import (
    ImportResult,
    Procedure,
    ProcedureRepository,
    ProcedureService,
    ProcedureStoreError,
    ProcedureSummary,
    ProcedureValidationError,
)
from core.procedures.models import (
    MAX_SLUG_CHARS,
    MAX_STEP_KEY_CHARS,
    MAX_STEP_TEXT_CHARS,
    MAX_STEPS,
    RevisionInfo,
    RevisionState,
)
from core.procedures.parse import parse_procedure_yaml
from core.security import ADMIN, USER, PrincipalRequiredError, RequestPrincipal, principal_context

TODAY = date(2026, 11, 27)
NOW = datetime(2026, 11, 27, tzinfo=UTC)

STEP = """\
  - key: get-form
    text: Get the form.
    source_url: {url}
    last_checked: 2026-11-01
    verify_with_office: Ask the office if the form is current.
"""


def _yaml(slug: str = "pesel", url: str = "https://example.gov.pl/form") -> str:
    return f"schema_version: 1\nslug: {slug}\ntitle: Title of {slug}\nsteps:\n" + STEP.format(
        url=url
    )


class FakeRepository(RepositoryStub):
    """In-memory port double that records every call."""

    def __init__(self, *, changed: bool = True, error: Exception | None = None) -> None:
        self.changed = changed
        self.error = error
        self.saved: list[tuple[Procedure, str]] = []
        self.flags: list[bool] = []
        self.approvals: list[bool] = []
        self.get_calls: list[str] = []
        self.items: dict[str, Procedure] = {}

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
        if self.error is not None:
            raise self.error
        self.saved.append((procedure, actor))
        if approved:  # readers never get a draft
            self.items[procedure.slug] = procedure
        return ImportResult(
            slug=procedure.slug,
            revision=len(self.saved),
            state=RevisionState.APPROVED if approved else RevisionState.DRAFT,
            changed=self.changed,
        )

    def list_revisions(self, slug: str, limit: int) -> list[RevisionInfo]:
        return []

    def get(self, slug: str) -> Procedure | None:
        self.get_calls.append(slug)
        return self.items.get(slug)

    def list(self) -> list[ProcedureSummary]:
        """Sorted by slug, as the port requires."""
        items = sorted(self.items.values(), key=lambda p: p.slug)
        return [
            ProcedureSummary(slug=p.slug, title=p.title, revision=1, updated_at=NOW) for p in items
        ]


def _service(repo: FakeRepository) -> ProcedureService:
    return ProcedureService(repo, today=lambda: TODAY)


def _admin(email: str = "a@x.org") -> RequestPrincipal:
    return RequestPrincipal(email=email, role=ADMIN)


def test_fake_follows_the_port() -> None:
    repo: ProcedureRepository = FakeRepository()
    assert isinstance(repo, FakeRepository)


def test_only_if_owner_flag_reaches_save_and_bytes_import_does_not_set_it() -> None:
    """Scenario: service flag."""
    repo = FakeRepository()
    service = ProcedureService(repo, today=lambda: TODAY)
    with principal_context(_admin()):
        service.import_procedure(_yaml(), only_if_owner=True)
        service.import_procedure_bytes(_yaml().encode("utf-8"))
    assert repo.flags == [True, False]


def test_an_import_is_a_draft_unless_approved_is_asked() -> None:
    """Scenario: an upload creates a draft."""
    repo = FakeRepository()
    service = _service(repo)
    with principal_context(_admin()):
        assert service.import_procedure_bytes(_yaml().encode("utf-8")).state is RevisionState.DRAFT
        service.import_procedure(_yaml())
        service.import_procedure(_yaml(), approved=True)
    assert repo.approvals == [False, False, True]


def test_qa_025_actor_comes_from_the_principal_even_with_the_flag() -> None:
    repo = FakeRepository()
    with principal_context(_admin("admin@example.com")):
        _service(repo).import_procedure(_yaml(), only_if_owner=True)
    assert repo.flags == [True]
    assert repo.saved[0][1] == "admin@example.com"


def test_non_admin_import_is_refused_before_save() -> None:
    repo = FakeRepository()
    user = RequestPrincipal(email="u@x.org", role=USER)
    with principal_context(user), pytest.raises(PrincipalRequiredError):
        _service(repo).import_procedure(_yaml())
    assert repo.saved == []


def test_no_principal_import_is_refused_before_save() -> None:
    repo = FakeRepository()
    with principal_context(None), pytest.raises(PrincipalRequiredError):
        _service(repo).import_procedure(_yaml())
    assert repo.saved == []


def test_admin_import_saves_once_with_actor() -> None:
    repo = FakeRepository()
    with principal_context(_admin(" a@x.org ")):
        result = _service(repo).import_procedure(_yaml())
    assert len(repo.saved) == 1
    procedure, actor = repo.saved[0]
    assert actor == "a@x.org"
    assert procedure.slug == "pesel"
    assert result == ImportResult(slug="pesel", revision=1, state=RevisionState.DRAFT, changed=True)


def test_identical_content_returns_unchanged() -> None:
    repo = FakeRepository(changed=False)
    with principal_context(_admin()):
        result = _service(repo).import_procedure(_yaml())
    assert result.changed is False


def test_bad_input_writes_nothing() -> None:
    repo = FakeRepository()
    with principal_context(_admin()), pytest.raises(ProcedureValidationError) as info:
        _service(repo).import_procedure(_yaml(url='""'))
    assert info.value.step_key == "get-form"
    assert info.value.source == "upload"
    assert repo.saved == []


def test_qa_022_unclosed_yaml_text_is_rejected_and_nothing_is_saved() -> None:
    repo = FakeRepository()
    with principal_context(_admin()), pytest.raises(ProcedureValidationError):
        _service(repo).import_procedure("slug: [unclosed")
    assert repo.saved == []
    assert repo.flags == []


def test_qa_023_upload_bytes_write_over_a_seed_revision() -> None:
    repo = FakeRepository()
    with principal_context(RequestPrincipal(email="system:seed", role=ADMIN)):
        _service(repo).import_procedure(_yaml(url="https://example.gov.pl/old"))
    with principal_context(_admin("admin@example.com")):
        result = _service(repo).import_procedure_bytes(
            _yaml(url="https://example.gov.pl/new").encode("utf-8")
        )
    assert result.changed is True
    assert [actor for _p, actor in repo.saved] == ["system:seed", "admin@example.com"]
    assert repo.flags == [False, False]


def test_import_error_names_the_given_source() -> None:
    repo = FakeRepository()
    with principal_context(_admin()), pytest.raises(ProcedureValidationError) as info:
        _service(repo).import_procedure(_yaml(url='""'), source="pesel.yaml")
    assert info.value.source == "pesel.yaml"
    assert "pesel.yaml" in str(info.value)
    assert repo.saved == []


def test_future_date_uses_injected_clock() -> None:
    repo = FakeRepository()
    service = ProcedureService(repo, today=lambda: date(2026, 10, 1))
    with principal_context(_admin()), pytest.raises(ProcedureValidationError):
        service.import_procedure(_yaml())
    assert repo.saved == []


def test_default_clock_accepts_past_date() -> None:
    repo = FakeRepository()
    with principal_context(_admin()):
        result = ProcedureService(repo).import_procedure(_yaml())
    assert result.slug == "pesel"


def test_unknown_or_malformed_slug_returns_none() -> None:
    repo = FakeRepository()
    service = _service(repo)
    assert service.get_procedure("nope") is None
    assert service.get_procedure("Bad Slug!") is None
    assert repo.get_calls == ["nope"]


def test_qa_032_non_admin_with_invalid_yaml_gets_the_refusal_first() -> None:
    repo = FakeRepository()
    user = RequestPrincipal(email="u@x.org", role=USER)
    with principal_context(user), pytest.raises(PrincipalRequiredError):
        _service(repo).import_procedure(_yaml(url='""'))
    assert repo.saved == []


@pytest.mark.parametrize("slug", ["", "a" * 10000, "pesel-", "PESEL; DROP TABLE procedure"])
def test_qa_061_062_063_malformed_slugs_return_none(slug: str) -> None:
    repo = FakeRepository()
    assert _service(repo).get_procedure(slug) is None
    assert repo.saved == []


def test_known_slug_returns_procedure() -> None:
    repo = FakeRepository()
    service = _service(repo)
    with principal_context(_admin()):
        service.import_procedure(_yaml(), approved=True)
    found = service.get_procedure("pesel")
    assert found is not None
    assert found.slug == "pesel"


def test_list_returns_the_repository_order() -> None:
    """The port sorts by slug; the service passes the list through unchanged."""
    repo = FakeRepository()
    expected = [
        ProcedureSummary(slug="b", title="B", revision=1, updated_at=NOW),
        ProcedureSummary(slug="a", title="A", revision=2, updated_at=NOW),
    ]
    repo.list = lambda: expected  # type: ignore[method-assign]
    assert _service(repo).list_procedures() == expected


def test_list_is_sorted_by_slug() -> None:
    repo = FakeRepository()
    service = _service(repo)
    with principal_context(_admin()):
        service.import_procedure(_yaml("tax-id"), approved=True)
        service.import_procedure(_yaml("pesel"), approved=True)
    assert [s.slug for s in service.list_procedures()] == ["pesel", "tax-id"]


def test_list_is_empty_without_procedures() -> None:
    assert _service(FakeRepository()).list_procedures() == []


def test_store_error_propagates_with_cause() -> None:
    lower = OSError("connection lost")
    try:
        raise ProcedureStoreError("procedure store failed") from lower
    except ProcedureStoreError as exc:
        error = exc
    repo = FakeRepository(error=error)
    with principal_context(_admin()), pytest.raises(ProcedureStoreError) as info:
        _service(repo).import_procedure(_yaml())
    assert info.value.__cause__ is lower


SEEDS = sorted((Path(__file__).parents[4] / "data" / "procedures").glob("*.yaml"))


def _steps_yaml(keys: list[str], text: str = "Step text.") -> str:
    steps = "".join(
        f"  - key: {key}\n    text: {text}\n    source_url: https://example.gov.pl/form\n"
        "    last_checked: 2026-11-01\n    verify_with_office: Ask the office.\n"
        for key in keys
    )
    return "schema_version: 1\nslug: caps\ntitle: Caps\nsteps:\n" + steps


def _import(repo: FakeRepository, text: str) -> ImportResult:
    with principal_context(_admin()):
        return _service(repo).import_procedure(text)


def test_import_accepts_100_steps_and_refuses_101() -> None:
    repo = FakeRepository()
    _import(repo, _steps_yaml([f"step-{i}" for i in range(MAX_STEPS)]))
    assert len(repo.saved) == 1
    with pytest.raises(ProcedureValidationError) as info:
        _import(repo, _steps_yaml([f"step-{i}" for i in range(MAX_STEPS + 1)]))
    assert info.value.reason == "too many steps: over 100"
    assert info.value.step_key is None


def test_import_accepts_4000_text_chars_and_refuses_4001() -> None:
    repo = FakeRepository()
    _import(repo, _steps_yaml(["one"], "a" * 4000))
    assert len(repo.saved) == 1
    with pytest.raises(ProcedureValidationError) as info:
        _import(repo, _steps_yaml(["one"], "a" * 4001))
    assert info.value.reason == "step text is too long: over 4000 characters"
    assert info.value.step_key == "one"
    assert "aaaa" not in str(info.value)


def test_import_accepts_4000_text_pl_chars_and_refuses_4001() -> None:
    """A Polish text is saved as a citation quote too, so it has the same cap."""
    repo = FakeRepository()
    base = _steps_yaml(["one"]).replace("schema_version: 1", "schema_version: 2")
    _import(repo, base + f"    text_pl: {'a' * 4000}\n")
    assert len(repo.saved) == 1
    with pytest.raises(ProcedureValidationError) as info:
        _import(repo, base + f"    text_pl: {'a' * 4001}\n")
    assert info.value.reason == "step text_pl is too long: over 4000 characters"
    assert info.value.step_key == "one"
    assert "aaaa" not in str(info.value)


def test_import_accepts_64_key_chars_and_refuses_65() -> None:
    repo = FakeRepository()
    _import(repo, _steps_yaml(["a" * 64]))
    assert len(repo.saved) == 1
    with pytest.raises(ProcedureValidationError) as info:
        _import(repo, _steps_yaml(["a" * 65]))
    assert info.value.reason == "step key is too long: over 64 characters"
    assert info.value.step_key == "a" * 65


def test_import_accepts_128_slug_chars_and_refuses_129() -> None:
    repo = FakeRepository()
    _import(repo, _yaml(slug="a" * 128))
    assert len(repo.saved) == 1
    with pytest.raises(ProcedureValidationError) as info:
        _import(repo, _yaml(slug="a" * 129))
    assert info.value.reason == "slug is too long: over 128 characters"
    assert info.value.step_key is None


def test_refusal_stores_nothing() -> None:
    repo = FakeRepository()
    for text in (
        _steps_yaml([f"step-{i}" for i in range(101)]),
        _steps_yaml(["one"], "a" * 4001),
        _steps_yaml(["a" * 65]),
    ):
        with pytest.raises(ProcedureValidationError):
            _import(repo, text)
    assert repo.saved == []
    assert repo.flags == []


def test_longest_seed_imports() -> None:
    longest = max(
        SEEDS, key=lambda path: len(parse_procedure_yaml(path.read_text("utf-8"), TODAY).steps)
    )
    repo = FakeRepository()
    _import(repo, longest.read_text("utf-8"))
    assert len(repo.saved) == 1


def test_import_caps_equal_answer_caps() -> None:
    assert MAX_STEPS == MAX_CITATIONS
    assert MAX_STEP_TEXT_CHARS == MAX_QUOTE_LENGTH
    assert MAX_STEP_KEY_CHARS == MAX_DOCUMENT_ID_LENGTH
    assert MAX_SLUG_CHARS == MAX_PROCEDURE_SLUG_LENGTH


@pytest.mark.parametrize("path", SEEDS, ids=lambda path: path.name)
def test_seed_step_urls_pass_decide(path: Path) -> None:
    steps = parse_procedure_yaml(path.read_text("utf-8"), TODAY).steps
    hits = [
        ScoredHit(
            source_url=step.source_url,
            quote=step.text,
            retrieval_score=1.0,
            rerank_score=None,
            document_id=step.key,
        )
        for step in steps
    ]
    answer = decide(hits, 0.5)
    assert isinstance(answer, Answer)
    assert len(answer.citations) == len(steps)

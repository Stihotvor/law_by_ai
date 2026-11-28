"""Answer service rules, tested with a fake store (no database)."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from core.answers import (
    AnswerService,
    AnswerStoreError,
    StoredAnswer,
)
from core.citations import Answer, Citation, NoReliableAnswer
from core.security import (
    PrincipalRequiredError,
    RequestPrincipal,
    principal_context,
    tenant_context,
)

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _cit(fields: dict[str, str | None]) -> Citation:
    base: dict[str, str | None] = {"source_url": "https://x.pl/a", "quote": "q"}
    base.update(fields)
    return Citation(
        source_url=base["source_url"] or "",
        quote=base["quote"] or "",
        confidence=0.9,
        law=base.get("law"),
        article=base.get("article"),
        paragraph=base.get("paragraph"),
    )


def _answer(n: int = 1, fields: dict[str, str | None] | None = None) -> Answer:
    return Answer(tuple(_cit(fields or {}) for _ in range(n)), 0.9, "notice")


class FakeStore:
    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []

    def save(self, user_id: str, question: str, result: Answer | NoReliableAnswer) -> StoredAnswer:
        self.calls.append(("save", user_id))
        return StoredAnswer(uuid4(), user_id, question, result, NOW)

    def get(self, answer_id: UUID, user_id: str) -> StoredAnswer | None:
        self.calls.append(("get", user_id))
        return None

    def list_for_user(
        self, user_id: str, limit: int, before: datetime | None
    ) -> list[StoredAnswer]:
        self.calls.append(("list", limit, before))
        return []

    def erase_user(self, user_id: str) -> int:
        self.calls.append(("erase_user", user_id))
        return 2

    def erase_tenant(self) -> int:
        self.calls.append(("erase_tenant",))
        return 3

    def purge_expired(self, retention_days: int, batch: int) -> int:
        self.calls.append(("purge", retention_days, batch))
        return 4


@pytest.fixture
def store() -> FakeStore:
    return FakeStore()


@pytest.fixture
def svc(store: FakeStore) -> AnswerService:
    return AnswerService(store)


ADMIN_P = RequestPrincipal(email="a@x.pl", role="admin")
USER_P = RequestPrincipal(email="u@x.pl", role="user")


def test_error_holds_only_operation_and_sqlstate() -> None:
    err = AnswerStoreError("save", "23503")
    assert (err.operation, err.sqlstate) == ("save", "23503")
    assert str(err) == "answer store failed: operation=save sqlstate=23503"
    assert AnswerStoreError("get").sqlstate is None


def test_save_ok_for_answer_and_refusal(svc: AnswerService, store: FakeStore) -> None:
    with tenant_context("t1"):
        stored = svc.save("u1", "why?", _answer())
        refusal = svc.save("u1", "why?", NoReliableAnswer((), "n"))
    assert stored.user_id == "u1"
    assert refusal.result == NoReliableAnswer((), "n")
    assert len(store.calls) == 2


def test_save_without_tenant(svc: AnswerService, store: FakeStore) -> None:
    with pytest.raises(PrincipalRequiredError):
        svc.save("u1", "why?", _answer())
    assert store.calls == []


@pytest.mark.parametrize("question", ["", "   \n", "x" * 4001])
def test_save_bad_question(svc: AnswerService, store: FakeStore, question: str) -> None:
    with tenant_context("t1"), pytest.raises(ValueError, match="question"):
        svc.save("u1", question, _answer())
    assert store.calls == []


def test_save_question_at_cap(svc: AnswerService) -> None:
    with tenant_context("t1"):
        svc.save("u1", "x" * 4000, _answer())


@pytest.mark.parametrize(
    ("kw", "field"),
    [
        ({"quote": "x" * 4001}, "quote"),
        ({"quote": " "}, "quote"),
        ({"source_url": ""}, "source_url"),
        ({"source_url": "https://x.pl/" + "a" * 1024}, "source_url"),
        ({"law": "x" * 201}, "law"),
        ({"article": "x" * 201}, "article"),
        ({"paragraph": "x" * 201}, "paragraph"),
    ],
)
def test_save_bad_citation_field(
    svc: AnswerService, store: FakeStore, kw: dict[str, str | None], field: str
) -> None:
    with tenant_context("t1"), pytest.raises(ValueError, match=field):
        svc.save("u1", "q", _answer(fields=kw))
    assert store.calls == []


def test_save_citation_fields_at_cap(svc: AnswerService) -> None:
    ok = _answer(fields={"quote": "x" * 4000, "law": "l" * 200, "article": "a" * 200})
    with tenant_context("t1"):
        svc.save("u1", "q", ok)


def test_save_notice_caps(svc: AnswerService) -> None:
    with tenant_context("t1"):
        svc.save("u1", "q", Answer(_answer().citations, 0.9, "n" * 2000))
        with pytest.raises(ValueError, match="notice"):
            svc.save("u1", "q", Answer(_answer().citations, 0.9, "n" * 2001))
        with pytest.raises(ValueError, match="notice"):
            svc.save("u1", "q", NoReliableAnswer((), " "))


def test_save_empty_answer(svc: AnswerService) -> None:
    with tenant_context("t1"), pytest.raises(ValueError, match="at least one"):
        svc.save("u1", "q", Answer((), 0.9, "n"))


def test_save_citation_count_limit(svc: AnswerService) -> None:
    with tenant_context("t1"):
        svc.save("u1", "q", _answer(100))
        with pytest.raises(ValueError, match="100"):
            svc.save("u1", "q", _answer(101))
        with pytest.raises(ValueError, match="100"):
            svc.save("u1", "q", NoReliableAnswer(_answer(101).citations, "n"))


def test_get_passes_through(svc: AnswerService, store: FakeStore) -> None:
    assert svc.get(uuid4(), "u1") is None
    assert store.calls == [("get", "u1")]


@pytest.mark.parametrize("limit", [0, -1, 101])
def test_list_limit_out_of_range(svc: AnswerService, store: FakeStore, limit: int) -> None:
    with pytest.raises(ValueError, match="limit"):
        svc.list_for_user("u1", limit)
    assert store.calls == []


def test_list_defaults_and_bounds(svc: AnswerService, store: FakeStore) -> None:
    svc.list_for_user("u1")
    svc.list_for_user("u1", 1, NOW)
    svc.list_for_user("u1", 100)
    assert store.calls == [("list", 20, None), ("list", 1, NOW), ("list", 100, None)]


@pytest.mark.parametrize("method", ["erase_user", "erase_tenant"])
def test_erase_needs_admin(svc: AnswerService, store: FakeStore, method: str) -> None:
    args = ("u1",) if method == "erase_user" else ()
    with tenant_context("t1"):
        with pytest.raises(PrincipalRequiredError):
            getattr(svc, method)(*args)
        with principal_context(USER_P), pytest.raises(PrincipalRequiredError):
            getattr(svc, method)(*args)
    assert store.calls == []


@pytest.mark.parametrize("method", ["erase_user", "erase_tenant"])
def test_erase_needs_tenant(svc: AnswerService, store: FakeStore, method: str) -> None:
    args = ("u1",) if method == "erase_user" else ()
    with principal_context(ADMIN_P), pytest.raises(PrincipalRequiredError):
        getattr(svc, method)(*args)
    assert store.calls == []


def test_erase_by_admin(svc: AnswerService) -> None:
    with tenant_context("t1"), principal_context(ADMIN_P):
        assert svc.erase_user("u1") == 2
        assert svc.erase_tenant() == 3


@pytest.mark.parametrize("days", [29, 3651, 0])
def test_purge_retention_range(svc: AnswerService, store: FakeStore, days: int) -> None:
    with pytest.raises(ValueError, match="retention_days"):
        svc.purge_expired(days)
    assert store.calls == []


@pytest.mark.parametrize("batch", [0, 10001])
def test_purge_batch_range(svc: AnswerService, store: FakeStore, batch: int) -> None:
    with pytest.raises(ValueError, match="batch"):
        svc.purge_expired(30, batch)
    assert store.calls == []


def test_purge_ok_needs_no_tenant(svc: AnswerService, store: FakeStore) -> None:
    assert svc.purge_expired(30) == 4
    assert svc.purge_expired(3650, 10000) == 4
    assert svc.purge_expired(90, 1) == 4
    assert store.calls == [("purge", 30, 1000), ("purge", 3650, 10000), ("purge", 90, 1)]

"""Pure parts and call order of scripts/seed_demo.py (a fake store, no database)."""

from __future__ import annotations

import importlib.util
import secrets
import uuid
from dataclasses import replace
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from core.content_hash import text_digest
from core.security import ADMIN, USER, get_current_tenant, get_principal
from plugins.relational_db.postgres import StoreDocumentRejectedError

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "seed_demo.py"
ADMIN_EMAIL = "admin@example.com"
TENANT = "tenant-1"
FIRST_PW = secrets.token_urlsafe(18)
OTHER_PW = secrets.token_urlsafe(18)


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("seed_demo", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


seed = _load()


class FakeStore:
    """Records what the seed does. Documents keep status like the real store."""

    def __init__(self, admin: dict[str, Any] | None = None) -> None:
        self.admin = admin
        self.users: dict[str, dict[str, Any]] = {}
        self.documents: dict[str, dict[str, Any]] = {}
        self.status: dict[str, str] = {}
        self.save_contexts: list[tuple[str | None, str | None]] = []
        self.user_tenants: list[str | None] = []
        self.rejected: set[str] = set()
        self.fail_save = False

    def get_login_user(self, email: str) -> dict[str, Any] | None:
        return self.admin if email == ADMIN_EMAIL else self.users.get(email)

    def create_user(
        self, *, email: str, password: str, role: str, tenant_id: str, name: str = ""
    ) -> dict[str, Any]:
        self.user_tenants.append(get_current_tenant())
        row = {"email": email, "password": password, "role": role, "tenant_id": tenant_id}
        self.users[email] = row
        return row

    def save_document(self, document: dict[str, Any], tenant_id: str | None = None) -> str:
        if document["source_url"] in self.rejected:
            raise StoreDocumentRejectedError(document["id"])
        if self.fail_save:
            raise RuntimeError("database down")
        principal = get_principal()
        self.save_contexts.append((get_current_tenant(), principal.email if principal else None))
        self.documents[document["id"]] = document
        self.status.setdefault(document["id"], "needs_review")
        return document["id"]

    def approve(self, document_id: str, *, expected_hash: str) -> None:
        assert expected_hash == text_digest(self.documents[document_id]["content"])
        self.status[document_id] = "approved"


def _admin(**over: Any) -> dict[str, Any]:
    return {"role": ADMIN, "is_active": True, "tenant_id": TENANT, **over}


def test_demo_documents_meet_the_demo_rules() -> None:
    seed.check_documents()
    docs = seed.DEMO_DOCUMENTS
    assert len(docs) == 8
    assert sum(not d.approved for d in docs) >= 3
    assert len({d.source_url for d in docs}) == len(docs)
    # A citation drops any other address, and the search then gives no answer.
    assert all(d.source_url.startswith("https://example.com/demo/") for d in docs)


def test_document_ids_are_fixed_and_unique() -> None:
    ids = [seed.document_id(d.slug) for d in seed.DEMO_DOCUMENTS]
    assert len(set(ids)) == len(ids)
    assert ids == [seed.document_id(d.slug) for d in seed.DEMO_DOCUMENTS]
    assert all(uuid.UUID(i) for i in ids)


def test_read_password_returns_a_valid_value() -> None:
    assert seed.read_password({seed.CREDENTIAL_VAR: FIRST_PW}) == FIRST_PW


@pytest.mark.parametrize("value", [None, "", "short", "x" * 73])
def test_read_password_rejects_missing_or_bad_values(value: str | None) -> None:
    environ = {} if value is None else {seed.CREDENTIAL_VAR: value}
    with pytest.raises(seed.SeedError) as err:
        seed.read_password(environ)
    assert seed.CREDENTIAL_VAR in str(err.value)
    if value:
        assert value not in str(err.value)


@pytest.mark.parametrize(
    "change",
    [
        lambda d: [d[0], replace(d[1], slug=d[0].slug), *d[2:]],
        lambda d: [replace(d[0], source="Residence guide"), *d[1:]],
        lambda d: [replace(x, approved=True) for x in d],
        lambda d: [replace(d[0], source_url="demo://x"), *d[1:]],
    ],
    ids=["duplicate-slug", "no-demo-marker", "too-few-needs-review", "no-public-link"],
)
def test_check_documents_rejects_bad_sets(change: Any) -> None:
    with pytest.raises(seed.SeedError):
        seed.check_documents(tuple(change(list(seed.DEMO_DOCUMENTS))))


@pytest.mark.parametrize(
    "admin",
    [None, _admin(role=USER), _admin(is_active=False)],
    ids=["missing", "not-admin", "inactive"],
)
def test_run_needs_an_active_admin(admin: dict[str, Any] | None) -> None:
    store = FakeStore(admin)
    with pytest.raises(seed.SeedError) as err:
        seed.run(store, ADMIN_EMAIL, FIRST_PW)
    assert FIRST_PW not in str(err.value)
    assert store.documents == {}
    assert store.users == {}


def test_run_creates_user_in_admin_tenant_and_shared_documents() -> None:
    store = FakeStore(_admin())
    created, count = seed.run(store, ADMIN_EMAIL, FIRST_PW)
    assert (created, count) == (True, 8)
    assert store.users[seed.DEMO_EMAIL]["role"] == USER
    assert store.users[seed.DEMO_EMAIL]["tenant_id"] == TENANT
    assert store.user_tenants
    assert set(store.user_tenants) == {TENANT}
    # No tenant context while saving (shared rows), admin principal set for approve.
    assert set(store.save_contexts) == {(None, ADMIN_EMAIL)}
    approved = {d for d, s in store.status.items() if s == "approved"}
    assert approved == {seed.document_id(d.slug) for d in seed.DEMO_DOCUMENTS if d.approved}


def test_run_twice_changes_nothing() -> None:
    store = FakeStore(_admin())
    seed.run(store, ADMIN_EMAIL, FIRST_PW)
    before = (dict(store.users), dict(store.status), len(store.documents))
    created, _ = seed.run(store, ADMIN_EMAIL, OTHER_PW)
    assert created is False
    assert (store.users, store.status, len(store.documents)) == before
    assert store.users[seed.DEMO_EMAIL]["password"] == FIRST_PW


def test_run_looks_up_the_configured_admin() -> None:
    with pytest.raises(seed.SeedError):
        seed.run(FakeStore(_admin()), "other@example.com", FIRST_PW)


@pytest.mark.parametrize("role", [ADMIN, "other"])
def test_demo_email_owned_by_another_role_fails_before_any_write(role: str) -> None:
    store = FakeStore(_admin())
    store.users[seed.DEMO_EMAIL] = {"role": role, "tenant_id": TENANT}
    with pytest.raises(seed.SeedError) as err:
        seed.run(store, ADMIN_EMAIL, FIRST_PW)
    assert seed.DEMO_EMAIL in str(err.value)
    assert store.documents == {}


def test_demo_email_owned_by_another_tenant_fails_before_any_write() -> None:
    store = FakeStore(_admin())
    store.users[seed.DEMO_EMAIL] = {"role": USER, "tenant_id": "other-tenant"}
    with pytest.raises(seed.SeedError) as err:
        seed.run(store, ADMIN_EMAIL, FIRST_PW)
    assert "another tenant" in str(err.value)
    assert store.documents == {}


def test_rejected_document_stays_rejected() -> None:
    store = FakeStore(_admin())
    skipped = seed.DEMO_DOCUMENTS[0]
    store.rejected.add(skipped.source_url)
    _, count = seed.run(store, ADMIN_EMAIL, FIRST_PW)
    assert count == 7
    assert seed.document_id(skipped.slug) not in store.documents


def test_failed_documents_do_not_use_up_the_password() -> None:
    store = FakeStore(_admin())
    store.fail_save = True
    with pytest.raises(RuntimeError):
        seed.run(store, ADMIN_EMAIL, FIRST_PW)
    assert store.users == {}


class _Closable(FakeStore):
    closed = False

    def close(self) -> None:
        self.closed = True


class _Settings:
    init_admin_email = ADMIN_EMAIL


def _patch_main(monkeypatch: pytest.MonkeyPatch, store: _Closable) -> None:
    monkeypatch.setattr(seed, "PostgreSQLStore", lambda: store)
    monkeypatch.setattr(seed, "get_settings", _Settings)
    monkeypatch.setenv(seed.ENABLE_VAR, "1")
    monkeypatch.setenv(seed.CREDENTIAL_VAR, FIRST_PW)


def test_main_creates_the_user_and_prints_no_password(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    store = _Closable(_admin())
    _patch_main(monkeypatch, store)
    assert seed.main() == 0
    first = capsys.readouterr()
    assert "documents=8" in first.out
    assert "demo user created" in first.out
    assert FIRST_PW not in first.out + first.err
    assert store.users[seed.DEMO_EMAIL]["password"] == FIRST_PW
    assert store.closed
    assert seed.main() == 0
    second = capsys.readouterr()
    assert "exists; password unchanged" in second.out
    assert FIRST_PW not in second.out + second.err


@pytest.mark.parametrize("value", [None, "short"])
def test_main_refuses_a_missing_or_weak_password_before_any_write(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], value: str | None
) -> None:
    store = _Closable(_admin())
    _patch_main(monkeypatch, store)
    if value is None:
        monkeypatch.delenv(seed.CREDENTIAL_VAR)
    else:
        monkeypatch.setenv(seed.CREDENTIAL_VAR, value)
    assert seed.main() == 1
    assert seed.CREDENTIAL_VAR in capsys.readouterr().err
    assert store.users == {}
    assert store.documents == {}


def test_main_reports_a_missing_admin_without_secrets(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _patch_main(monkeypatch, _Closable(None))
    assert seed.main() == 1
    captured = capsys.readouterr()
    assert "no active admin" in captured.err
    assert "password" not in captured.out


def test_main_prints_only_the_class_name_of_a_store_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    store = _Closable(_admin())
    store.fail_save = True
    _patch_main(monkeypatch, store)
    assert seed.main() == 1
    captured = capsys.readouterr()
    assert captured.err.strip() == "seed failed: RuntimeError"
    assert "database down" not in captured.err
    assert store.closed


@pytest.mark.parametrize("value", [None, "", "0", "yes"])
def test_main_refuses_without_the_demo_switch(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], value: str | None
) -> None:
    store = _Closable(_admin())
    _patch_main(monkeypatch, store)
    if value is None:
        monkeypatch.delenv(seed.ENABLE_VAR)
    else:
        monkeypatch.setenv(seed.ENABLE_VAR, value)
    assert seed.main() == 1
    assert seed.ENABLE_VAR in capsys.readouterr().err
    assert store.users == {}
    assert store.documents == {}


def test_rejected_save_is_not_counted_or_approved() -> None:
    store = FakeStore(_admin())
    skipped = seed.DEMO_DOCUMENTS[0]
    store.rejected.add(skipped.source_url)
    seed.ensure_documents(store, ADMIN_EMAIL)
    assert seed.document_id(skipped.slug) not in store.status

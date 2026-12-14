"""Unit checks of the failed_tasks revision: SQL text, grants and downgrade order."""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

REVISION_FILE = next(
    (Path(__file__).resolve().parents[2] / "migrations" / "versions").glob("*_failed_tasks.py")
)


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("failed_tasks_revision", REVISION_FILE)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Op:
    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, sql: str) -> None:
        self.statements.append(sql)

    def get_bind(self) -> None:  # pragma: no cover - prerequisites are patched
        raise AssertionError("no bind expected")


@pytest.fixture
def revision(monkeypatch: pytest.MonkeyPatch) -> tuple[ModuleType, _Op]:
    module = _load()
    fake = _Op()
    monkeypatch.setattr(module, "op", fake)
    monkeypatch.setattr(module, "_check_prerequisites", lambda: None)
    return module, fake


def test_chain_and_names() -> None:
    module = _load()
    assert module.down_revision == "845ec83746a4"
    assert module.revision == "b7d2e4f9a613"


def test_upgrade_creates_table_rls_grants_and_function(revision: tuple[ModuleType, _Op]) -> None:
    module, fake = revision
    module.upgrade()
    joined = "\n".join(fake.statements)
    assert "octet_length(args::text) <= 4096" in joined
    assert "'retries_exhausted', 'permanent'" in joined
    assert "FORCE ROW LEVEL SECURITY" in joined
    assert "FOR ALL" in joined
    assert "GRANT SELECT, INSERT ON public.failed_tasks TO lawbyai_app" in joined
    assert "GRANT UPDATE (state, retried_at) ON public.failed_tasks TO lawbyai_app" in joined
    assert "DELETE ON public.failed_tasks TO lawbyai_auth" in joined
    assert "DELETE ON public.failed_tasks TO lawbyai_app" not in joined
    order = [s for s in fake.statements if "purge_failed_tasks" in s]
    assert order[0].lstrip().startswith("CREATE FUNCTION")
    assert "REVOKE EXECUTE" in order[1]
    assert "GRANT EXECUTE" in order[2]
    assert "OWNER TO lawbyai_auth" in order[3]
    assert "SET lock_timeout = '5s'" in order[0]


def test_downgrade_drops_function_as_auth_role_then_table(
    revision: tuple[ModuleType, _Op],
) -> None:
    module, fake = revision
    module.downgrade()
    stmts = fake.statements
    role = stmts.index("SET LOCAL ROLE lawbyai_auth")
    drop_fn = next(i for i, s in enumerate(stmts) if s.startswith("DROP FUNCTION"))
    reset = stmts.index("RESET ROLE")
    drop_table = stmts.index("DROP TABLE public.failed_tasks")
    assert role < drop_fn < reset < drop_table

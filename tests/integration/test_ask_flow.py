"""Ask flow with production collaborators (ask-page T7).

The real ``PostgreSQLStore``, ``ProcedureService``, ``LexicalRetriever``, agent and
answer store (with RLS) run on a scratch database at head. Only the LLM network edge
is faked: an ``httpx.MockTransport`` that counts calls. Skipped if PostgreSQL is
unreachable.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from factories.scratch_db import ScratchDb, scratch_database, tenant_sql

from agents.bureaucracy_assistant import BureaucracyAssistantAgent
from agents.bureaucracy_assistant.lexical_retriever import LexicalRetriever
from agents.bureaucracy_assistant.types import Checklist
from config.settings import Settings, get_settings
from core.answers import AnswerStoreError, ProcedureRef, StoredAnswer
from core.citations import Answer, NoReliableAnswer
from core.llm.client import LLMClient
from core.procedures import ProcedureService
from core.security import ADMIN, RequestPrincipal, principal_context, tenant_context
from plugins.relational_db.answers import PostgresAnswerStore
from plugins.relational_db.postgres import PostgreSQLStore

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data" / "procedures"
ADMIN_EMAIL = "admin@example.com"
MIN_CONFIDENCE = 0.5
PESEL_QUESTION = "How do I get a PESEL as a non-EU citizen?"  # = SEED_QUESTIONS["pesel"]
ADVICE_QUESTION = "should I sue my employer"
LIST_LIMIT = 20

INSERT_TENANT = "INSERT INTO tenants (id, name) VALUES (:id, 'ask flow test')"
INSERT_USER = (
    "INSERT INTO users (id, tenant_id, email, password_hash, role, name, is_active) "
    "VALUES (:id, :tid, :email, 'h', 'user', '', true)"
)
COUNT = "SELECT count(*) FROM {table}"


@dataclass
class Flow:
    """The wired collaborators and one tenant with one user."""

    scratch: ScratchDb
    service: ProcedureService
    agent: BureaucracyAssistantAgent
    answers: PostgresAnswerStore
    calls: list[httpx.Request]
    tenant: str
    user: str

    def count(self, table: str) -> int:
        rows = tenant_sql(self.scratch.owner_url, self.tenant, COUNT.format(table=table))
        return int(rows[0][0])


def _alembic_config() -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return cfg


@pytest.fixture(scope="module")
def scratch() -> Iterator[ScratchDb]:
    """Throwaway database at head, so no other test leaves procedures behind."""
    with scratch_database("askflow") as db, pytest.MonkeyPatch.context() as mp:
        mp.setenv("POSTGRES_URL", db.app_url)
        mp.setenv("POSTGRES_OWNER_URL", db.owner_url)
        get_settings.cache_clear()
        command.upgrade(_alembic_config(), "head")
        yield db
        get_settings.cache_clear()


@pytest.fixture(scope="module")
def pg(scratch: ScratchDb) -> Iterator[PostgreSQLStore]:
    store = PostgreSQLStore()
    store.initialize()
    try:
        yield store
    finally:
        store.close()


@pytest.fixture(scope="module")
def seeded(pg: PostgreSQLStore) -> ProcedureService:
    """The 3 seed procedures, imported as an admin. A second import is a no-op."""
    service = ProcedureService(pg.procedure_repository())
    with principal_context(RequestPrincipal(ADMIN_EMAIL, ADMIN)):
        for path in sorted(DATA_DIR.glob("*.yaml")):
            service.import_procedure(
                path.read_text(encoding="utf-8"), source=path.name, approved=True
            )
    return service


def _make_tenant(scratch: ScratchDb) -> tuple[str, str]:
    tenant = f"t-{uuid.uuid4().hex[:10]}"
    user = f"u-{uuid.uuid4().hex[:10]}"
    tenant_sql(scratch.owner_url, tenant, INSERT_TENANT, id=tenant)
    tenant_sql(scratch.owner_url, tenant, INSERT_USER, id=user, tid=tenant, email=f"{user}@x.pl")
    return tenant, user


@pytest.fixture
def flow(scratch: ScratchDb, pg: PostgreSQLStore, seeded: ProcedureService) -> Iterator[Flow]:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        body = {"choices": [{"message": {"role": "assistant", "content": "pesel"}}]}
        return httpx.Response(200, json=body)

    tenant, user = _make_tenant(scratch)
    with LLMClient(Settings(), transport=httpx.MockTransport(handler)) as llm:
        agent = BureaucracyAssistantAgent(LexicalRetriever(seeded), seeded, llm, MIN_CONFIDENCE)
        with tenant_context(tenant):
            yield Flow(scratch, seeded, agent, pg.answer_store(), calls, tenant, user)


def _ask(flow: Flow, question: str) -> Checklist | NoReliableAnswer:
    return flow.agent.answer(question)


def _save(flow: Flow, question: str) -> tuple[StoredAnswer, Checklist | NoReliableAnswer]:
    result = _ask(flow, question)
    procedure = (
        ProcedureRef(result.slug, result.revision)
        if isinstance(result, Checklist) and result.revision is not None
        else None
    )
    saved = flow.answers.save(
        flow.user,
        question,
        result.answer if isinstance(result, Checklist) else result,
        procedure=procedure,
    )
    return saved, result


def test_seed_question_saves_answer_with_one_citation_per_step(flow: Flow) -> None:
    saved, result = _save(flow, PESEL_QUESTION)
    assert isinstance(result, Checklist)
    assert result.slug == "pesel"  # first, so a shared-table change names its cause
    assert result.revision is not None
    stored = flow.answers.get(saved.id, flow.user)
    assert stored is not None
    assert isinstance(stored.result, Answer)
    pesel = flow.service.get_procedure("pesel")
    assert pesel is not None
    keys = [step.key for step in pesel.steps]
    assert len(stored.result.citations) == len(keys)
    assert [c.document_id for c in stored.result.citations] == keys
    assert stored.procedure == ProcedureRef("pesel", result.revision)
    listed = flow.answers.list_for_user(flow.user, LIST_LIMIT)
    assert listed[0].procedure == ProcedureRef("pesel", result.revision)
    assert flow.count("answer") == 1
    assert flow.count("citation") == len(keys)
    assert flow.calls == []


def test_advice_question_saves_no_reliable_answer(flow: Flow) -> None:
    saved, result = _save(flow, ADVICE_QUESTION)
    assert isinstance(result, NoReliableAnswer)
    stored = flow.answers.get(saved.id, flow.user)
    assert stored is not None
    assert isinstance(stored.result, NoReliableAnswer)
    assert stored.question == ADVICE_QUESTION
    assert flow.count("answer") == 1
    assert flow.count("citation") == len(stored.result.closest_sources)
    assert flow.calls == []


def test_list_for_user_returns_both_newest_first(flow: Flow) -> None:
    first, _ = _save(flow, PESEL_QUESTION)
    second, _ = _save(flow, ADVICE_QUESTION)
    listed = flow.answers.list_for_user(flow.user, LIST_LIMIT)
    assert [item.id for item in listed] == [second.id, first.id]
    assert [item.question for item in listed] == [ADVICE_QUESTION, PESEL_QUESTION]
    assert isinstance(listed[0].result, NoReliableAnswer)
    assert isinstance(listed[1].result, Answer)


def test_save_for_a_user_of_another_tenant_is_refused(flow: Flow) -> None:
    result = _ask(flow, PESEL_QUESTION)
    assert isinstance(result, Checklist)
    other, _ = _make_tenant(flow.scratch)
    with tenant_context(other), pytest.raises(AnswerStoreError):
        flow.answers.save(flow.user, PESEL_QUESTION, result.answer)
    assert flow.count("answer") == 0


@pytest.mark.parametrize(
    ("question", "slug", "language"),
    [
        ("How do I get a PESEL number?", "pesel", "en"),
        ("How do I get a PESEL number at the municipal office?", "pesel", "en"),
        ("How to apply for a PESEL number?", "pesel", "en"),
        ("Jak złożyć wniosek o zezwolenie na pobyt czasowy?", "residence-card", "pl"),
    ],
)
def test_live_findings_get_the_right_procedure_without_the_model(
    flow: Flow, question: str, slug: str, language: str
) -> None:
    """Regression: questions that failed in the browser."""
    result = _ask(flow, question)
    assert isinstance(result, Checklist)
    assert (result.slug, result.language) == (slug, language)
    assert flow.calls == []


def test_tie_with_no_model_configured_is_a_refusal(
    flow: Flow, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("LLM_MODEL", "LLM_MODEL_BUREAUCRACY_ASSISTANT"):
        monkeypatch.setenv(name, "")
    with LLMClient(Settings()) as llm:
        agent = BureaucracyAssistantAgent(
            LexicalRetriever(flow.service), flow.service, llm, MIN_CONFIDENCE
        )
        result = agent.answer("How do I get a PESEL if I have a residence card?")
    assert isinstance(result, NoReliableAnswer)

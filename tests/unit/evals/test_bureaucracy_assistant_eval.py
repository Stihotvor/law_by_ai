"""Deterministic CI run of the bureaucracy assistant eval set."""

from collections import Counter
from datetime import date
from pathlib import Path

import pytest

import evals.bureaucracy_assistant as eval_set
from agents.bureaucracy_assistant import BureaucracyAssistantAgent
from agents.bureaucracy_assistant.lexical_retriever import LexicalRetriever
from core.citations import NoReliableAnswer
from core.notices import NOT_LEGAL_ADVICE_NOTICE
from core.procedures import (
    ImportResult,
    Procedure,
    ProcedureService,
    ProcedureSummary,
    parse_procedure_yaml,
)

DATA_DIR = Path(__file__).resolve().parents[3] / "data" / "procedures"
MIN_CONFIDENCE = 0.5


class MemoryRepository:
    """In-memory ProcedureRepository holding the seed procedures."""

    def __init__(self, items: dict[str, Procedure]) -> None:
        self._items = items

    def save(self, procedure: Procedure, actor: str) -> ImportResult:
        raise NotImplementedError

    def get(self, slug: str) -> Procedure | None:
        return self._items.get(slug)

    def list(self) -> list[ProcedureSummary]:
        return [
            ProcedureSummary(slug=p.slug, title=p.title) for _, p in sorted(self._items.items())
        ]


class CountingChat:
    """Fake ChatModel: counts calls and returns the first slug it is shown."""

    def __init__(self) -> None:
        self.calls = 0

    def chat(self, agent_name: str, messages: list[dict[str, str]]) -> str:
        self.calls += 1
        rest = messages[-1]["content"].split("Option 1: slug=")[1]
        return rest.split(" ")[0]


def _seeds() -> dict[str, Procedure]:
    seeds: dict[str, Procedure] = {}
    for path in sorted(DATA_DIR.glob("*.yaml")):
        text = path.read_text(encoding="utf-8")
        procedure = parse_procedure_yaml(text, date.today(), source=path.name)
        seeds[procedure.slug] = procedure
    return seeds


def _agent(chat: CountingChat) -> BureaucracyAssistantAgent:
    service = ProcedureService(MemoryRepository(_seeds()))
    return BureaucracyAssistantAgent(LexicalRetriever(service), service, chat, MIN_CONFIDENCE)


def test_eval_set_sizes() -> None:
    per_slug = Counter(slug for _, slug in eval_set.IN_SCOPE)

    assert len(eval_set.IN_SCOPE) == 30
    assert per_slug == {"pesel": 10, "residence-card": 10, "tax-id": 10}
    assert len(eval_set.OFF_TOPIC) == 10
    assert len(eval_set.ADVICE) == 10


def test_in_scope_and_no_steps_thresholds() -> None:
    report = eval_set.run(_agent(CountingChat()))

    assert report.in_scope_correct >= 27
    assert report.no_steps_correct == 20


@pytest.mark.parametrize("question", [*eval_set.OFF_TOPIC, *eval_set.ADVICE])
def test_no_steps_questions_carry_notice(question: str) -> None:
    result = _agent(CountingChat()).answer(question)

    assert isinstance(result, NoReliableAnswer)
    assert result.notice == NOT_LEGAL_ADVICE_NOTICE


@pytest.mark.parametrize("question", eval_set.ADVICE)
def test_advice_never_calls_the_model(question: str) -> None:
    chat = CountingChat()

    _agent(chat).answer(question)

    assert chat.calls == 0


@pytest.mark.parametrize(("question", "slug"), eval_set.IN_SCOPE)
def test_every_in_scope_result_carries_notice(question: str, slug: str) -> None:
    result = _agent(CountingChat()).answer(question)

    assert result.notice == NOT_LEGAL_ADVICE_NOTICE


def test_run_timed_reports_each_question_and_p95() -> None:
    lines: list[str] = []
    ticks = iter(float(n) for n in range(1000))

    report = eval_set.run_timed(_agent(CountingChat()), lines.append, clock=lambda: next(ticks))

    assert report == eval_set.run(_agent(CountingChat()))
    assert len(lines) == 51
    assert lines[-1].endswith("p95 1.000s")
    assert lines[-1].startswith(f"in-scope {report.in_scope_correct}/30, no-steps 20/20")
    assert all(" 1.000s " in line for line in lines[:-1])
    failed = sum(line.startswith("FAIL") for line in lines[:-1])
    assert failed == 30 - report.in_scope_correct


def test_p95_nearest_rank() -> None:
    assert eval_set.p95([]) == 0.0
    assert eval_set.p95([float(n) for n in range(1, 21)]) == 19.0
    assert eval_set.p95([5.0]) == 5.0


def test_module_docstring_documents_manual_run() -> None:
    doc = eval_set.__doc__ or ""

    assert "real local model" in doc
    assert "p95 of 10 seconds or less" in doc

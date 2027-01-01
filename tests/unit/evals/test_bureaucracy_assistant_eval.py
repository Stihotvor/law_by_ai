"""Deterministic CI run of the bureaucracy assistant eval set."""

from collections import Counter

import pytest
from fakes.procedures import InMemoryProcedureRepository, load_seed_procedures

import evals.bureaucracy_assistant as eval_set
from agents.bureaucracy_assistant import BureaucracyAssistantAgent, Checklist
from agents.bureaucracy_assistant.lexical_retriever import LexicalRetriever
from core.citations import NoReliableAnswer
from core.notices import NOT_LEGAL_ADVICE_NOTICE
from core.procedures import ProcedureService

MIN_CONFIDENCE = 0.5


class CountingChat:
    """Fake ChatModel: counts calls and returns the first slug it is shown."""

    def __init__(self) -> None:
        self.calls = 0

    def chat(self, agent_name: str, messages: list[dict[str, str]]) -> str:
        self.calls += 1
        rest = messages[-1]["content"].split("Option 1: slug=")[1]
        return rest.split(" ")[0]


def _agent(chat: CountingChat) -> BureaucracyAssistantAgent:
    service = ProcedureService(InMemoryProcedureRepository(load_seed_procedures()))
    return BureaucracyAssistantAgent(LexicalRetriever(service), service, chat, MIN_CONFIDENCE)


def test_eval_set_sizes() -> None:
    for cases in (eval_set.IN_SCOPE, eval_set.IN_SCOPE_PL, eval_set.IN_SCOPE_UK):
        assert Counter(slug for _, slug in cases) == {
            "pesel": 10,
            "residence-card": 10,
            "tax-id": 10,
        }
    assert len(eval_set.OFF_TOPIC) == 15
    assert len(eval_set.ADVICE) == 15


def test_in_scope_and_no_steps_thresholds() -> None:
    report = eval_set.run(_agent(CountingChat()))

    assert report.in_scope_correct >= 27
    assert report.in_scope_pl_correct >= 27
    assert report.in_scope_uk_correct >= 27
    assert report.no_steps_correct == 30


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


@pytest.mark.parametrize(
    ("question", "slug"), [*eval_set.IN_SCOPE, *eval_set.IN_SCOPE_PL, *eval_set.IN_SCOPE_UK]
)
def test_every_in_scope_result_carries_notice(question: str, slug: str) -> None:
    result = _agent(CountingChat()).answer(question)

    assert result.notice == NOT_LEGAL_ADVICE_NOTICE


@pytest.mark.parametrize(
    "question",
    ["Чи потрібен PESEL чи NIP?", "Що подати: песель чи НІП?", "PESEL чи податковий номер?"],
)
def test_ukrainian_pesel_or_nip_is_the_tax_id(question: str) -> None:
    result = _agent(CountingChat()).answer(question)

    assert isinstance(result, Checklist)
    assert result.slug == "tax-id"


def test_run_timed_reports_each_question_and_p95() -> None:
    lines: list[str] = []
    ticks = iter(float(n) for n in range(1000))

    report = eval_set.run_timed(_agent(CountingChat()), lines.append, clock=lambda: next(ticks))

    assert report == eval_set.run(_agent(CountingChat()))
    assert len(lines) == 121
    assert lines[-1].endswith("p95 1.000s")
    assert lines[-1].startswith(
        f"in-scope {report.in_scope_correct}/30, "
        f"in-scope Polish {report.in_scope_pl_correct}/30, "
        f"in-scope Ukrainian {report.in_scope_uk_correct}/30, no-steps 30/30"
    )
    assert all(" 1.000s " in line for line in lines[:-1])
    failed = sum(line.startswith("FAIL") for line in lines[:-1])
    assert failed == 90 - (
        report.in_scope_correct + report.in_scope_pl_correct + report.in_scope_uk_correct
    )


def test_p95_nearest_rank() -> None:
    assert eval_set.p95([]) == 0.0
    assert eval_set.p95([float(n) for n in range(1, 21)]) == 19.0
    assert eval_set.p95([5.0]) == 5.0


def test_module_docstring_documents_manual_run() -> None:
    doc = eval_set.__doc__ or ""

    assert "real local model" in doc
    assert "p95 of 10 seconds or less" in doc

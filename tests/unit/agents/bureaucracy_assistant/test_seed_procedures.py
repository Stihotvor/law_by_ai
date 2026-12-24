"""Guard: no seed procedure step may be dropped by ``core.citations.decide``."""

from datetime import date
from pathlib import Path

import pytest
from fakes.procedures import SEED_DIR, InMemoryProcedureRepository, load_seed_procedures

from agents.bureaucracy_assistant import BureaucracyAssistantAgent
from agents.bureaucracy_assistant.agent import CANDIDATE_LIMIT, NEAR_TIE_MARGIN
from agents.bureaucracy_assistant.lexical_retriever import LexicalRetriever
from agents.bureaucracy_assistant.types import Checklist
from core.answers import validate_answer
from core.citations import Answer, NoReliableAnswer, ScoredHit, decide
from core.procedures import Procedure, ProcedureService, parse_procedure_yaml

ROOT = Path(__file__).resolve().parents[4]
DRAFT_DIR = ROOT / "docs" / "design" / "polish-procedure-data" / "text-pl-draft"
REQUIRED_SLUGS = {"pesel", "residence-card", "tax-id"}
MIN_CONFIDENCE = 0.5
SEED_QUESTIONS: dict[str, str] = {
    "pesel": "How do I get a PESEL as a non-EU citizen?",
    "residence-card": "How do I get a residence card?",
    "tax-id": "How do I get a NIP?",
}


def _hits(procedure: Procedure) -> list[ScoredHit]:
    return [
        ScoredHit(
            source_url=step.source_url,
            quote=step.text,
            retrieval_score=1.0,
            rerank_score=None,
            document_id=step.key,
        )
        for step in procedure.steps
    ]


SEEDS = load_seed_procedures()


def test_seed_procedures_exist() -> None:
    assert set(SEEDS) >= REQUIRED_SLUGS


@pytest.mark.parametrize("slug", sorted(REQUIRED_SLUGS))
def test_no_seed_step_is_dropped_by_decide(slug: str) -> None:
    procedure = SEEDS[slug]

    result = decide(_hits(procedure), MIN_CONFIDENCE)

    assert isinstance(result, Answer)
    assert len(result.citations) == len(procedure.steps)


def test_long_url_is_caught() -> None:
    url = "https://example.gov.pl/" + "a" * (1025 - len("https://example.gov.pl/"))
    assert len(url) == 1025
    hit = ScoredHit(source_url=url, quote="q", retrieval_score=1.0, rerank_score=None)

    assert isinstance(decide([hit], MIN_CONFIDENCE), NoReliableAnswer)


class _FailingChat:
    """Chat fake that fails the test when called."""

    def chat(self, agent_name: str, messages: list[dict[str, str]]) -> str:
        pytest.fail("the model must not be called for a seed question")


def _service() -> ProcedureService:
    return ProcedureService(InMemoryProcedureRepository(dict(SEEDS)))


@pytest.mark.parametrize("slug", sorted(SEED_QUESTIONS))
def test_seed_question_has_no_near_tie(slug: str) -> None:
    found = LexicalRetriever(_service()).search(SEED_QUESTIONS[slug], limit=CANDIDATE_LIMIT)

    assert found[0].slug == slug
    assert found[0].score >= MIN_CONFIDENCE
    if len(found) > 1:
        gap = found[0].score - found[1].score
        assert found[1].score < MIN_CONFIDENCE or gap > NEAR_TIE_MARGIN


@pytest.mark.parametrize("slug", sorted(SEED_QUESTIONS))
def test_seed_question_maps_to_valid_answer(slug: str) -> None:
    service = _service()
    agent = BureaucracyAssistantAgent(
        LexicalRetriever(service), service, _FailingChat(), MIN_CONFIDENCE
    )
    question = SEED_QUESTIONS[slug]

    result = agent.answer(question)

    assert isinstance(result, Checklist)
    assert result.slug == slug
    validate_answer(question, result.answer)


@pytest.mark.parametrize("slug", sorted(REQUIRED_SLUGS))
def test_text_pl_draft_differs_from_the_seed_only_in_text_pl(slug: str) -> None:
    """The owner copies a reviewed draft over the seed, so nothing else may change."""
    draft_text = (DRAFT_DIR / f"{slug}.yaml").read_text(encoding="utf-8")
    draft = parse_procedure_yaml(draft_text, date.today(), source=slug)
    seed_text = (SEED_DIR / f"{slug}.yaml").read_text(encoding="utf-8")
    seed = parse_procedure_yaml(seed_text, date.today(), source=slug)

    assert draft_text.startswith("# UNREVIEWED DRAFT")
    assert all(step.text_pl for step in draft.steps)
    without = [s.model_copy(update={"text_pl": None}) for s in draft.steps]
    assert without == [s.model_copy(update={"text_pl": None}) for s in seed.steps]
    assert (draft.title, draft.aliases) == (seed.title, seed.aliases)

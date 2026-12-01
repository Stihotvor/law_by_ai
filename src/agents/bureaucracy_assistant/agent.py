"""The bureaucracy assistant: a cited, unconfirmed checklist, no LLM call yet."""

import re

from agents.bureaucracy_assistant.advice_guard import is_advice_request
from agents.bureaucracy_assistant.errors import (
    BureaucracyAssistantError,
    QuestionTooLongError,
)
from agents.bureaucracy_assistant.ports import ProcedureRetriever
from agents.bureaucracy_assistant.text import fold
from agents.bureaucracy_assistant.types import Candidate, Checklist, Step
from core.citations import Answer, NoReliableAnswer, ScoredHit, decide
from core.llm.ports import ChatModel
from core.notices import NOT_LEGAL_ADVICE_NOTICE
from core.procedures import Procedure, ProcedureService, ProcedureStoreError

MAX_QUESTION_LENGTH = 4000
CANDIDATE_LIMIT = 3
_CLOSEST_LIMIT = 3
_POLISH_LETTERS = frozenset("ąćęłńóśźż")
_POLISH_WORDS = frozenset(
    {"jak", "co", "czy", "gdzie", "kiedy", "ile", "jakie", "jaki", "mam", "moge", "chce"}
)
_WORD = re.compile(r"\w+")


def _is_polish(question: str) -> bool:
    if any(c in _POLISH_LETTERS for c in question.lower()):
        return True
    return any(word in _POLISH_WORDS for word in _WORD.findall(fold(question)))


def _refusal() -> NoReliableAnswer:
    return NoReliableAnswer((), NOT_LEGAL_ADVICE_NOTICE)


class BureaucracyAssistantAgent:
    """Turns a question into a checklist of curated, cited steps."""

    def __init__(
        self,
        retriever: ProcedureRetriever,
        service: ProcedureService,
        chat: ChatModel,
        min_confidence: float,
    ) -> None:
        self._retriever = retriever
        self._service = service
        self._chat = chat  # used by the near-tie step in T4b
        self._min_confidence = min_confidence

    def answer(self, question: str) -> Checklist | NoReliableAnswer:
        """Return a checklist, or a refusal when no reliable answer exists."""
        if len(question) > MAX_QUESTION_LENGTH:
            raise QuestionTooLongError(f"question is longer than {MAX_QUESTION_LENGTH} characters")
        if not question.strip() or is_advice_request(question):
            return _refusal()
        try:
            candidates = self._retriever.search(question, limit=CANDIDATE_LIMIT)
            procedure = self._load(candidates)
        except ProcedureStoreError as exc:
            raise BureaucracyAssistantError("procedure store failed") from exc
        if procedure is None:
            return _refusal()
        return self._decide(procedure, candidates[0], question)

    def _load(self, candidates: list[Candidate]) -> Procedure | None:
        if not candidates:
            return None
        return self._service.get_procedure(candidates[0].slug)

    def _decide(
        self, procedure: Procedure, candidate: Candidate, question: str
    ) -> Checklist | NoReliableAnswer:
        hits = [
            ScoredHit(
                source_url=step.source_url,
                quote=step.text,
                retrieval_score=candidate.score,
                rerank_score=None,
                document_id=step.key,
            )
            for step in procedure.steps
        ]
        result = decide(hits, self._min_confidence)
        if isinstance(result, NoReliableAnswer):
            return result
        if len(result.citations) < len(procedure.steps):
            return NoReliableAnswer(result.citations[:_CLOSEST_LIMIT], NOT_LEGAL_ADVICE_NOTICE)
        return self._checklist(procedure, result, question)

    @staticmethod
    def _checklist(procedure: Procedure, answer: Answer, question: str) -> Checklist:
        kept = {c.document_id for c in answer.citations}
        steps = tuple(
            Step(
                key=s.key,
                text=s.text,
                source_url=s.source_url,
                last_checked=s.last_checked,
                verify_with_office=s.verify_with_office,
            )
            for s in procedure.steps
            if s.key in kept
        )
        return Checklist(
            slug=procedure.slug,
            title=procedure.title,
            steps=steps,
            language="pl" if _is_polish(question) else "en",
            notice=NOT_LEGAL_ADVICE_NOTICE,
            runner_up=None,
        )

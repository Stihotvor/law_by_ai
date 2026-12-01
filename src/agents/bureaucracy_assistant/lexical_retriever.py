"""Default retriever: absolute lexical overlap over the procedure knowledge base."""

import re

from agents.bureaucracy_assistant.text import fold
from agents.bureaucracy_assistant.types import Candidate
from core.procedures import Procedure, ProcedureService

_TOKEN = re.compile(r"[^\W_]+")
# Weight m / (m + k): one matched term can never reach 0.5 (1 / 2.5 = 0.4).
_WEIGHT_OFFSET = 1.5

_ENGLISH_STOP = (
    "a an and are as at be by can do does for from get how i in is it my of on or "
    "the to what when where which who with you need want should"
)
_POLISH_STOP = (
    "jak co czy do dla i jest jestem mam moge musze na nie o od po sie to w we z za ze "
    "lub oraz gdzie kiedy ktory chce chcialbym potrzebuje trzeba"
)
_STOP_WORDS = frozenset(fold(w) for w in f"{_ENGLISH_STOP} {_POLISH_STOP}".split())


def _terms(text: str) -> set[str]:
    """Folded alphanumeric terms of `text` without stop words."""
    return {t for t in _TOKEN.findall(fold(text)) if t not in _STOP_WORDS}


def _procedure_terms(procedure: Procedure) -> set[str]:
    terms = _terms(procedure.title)
    for step in procedure.steps:
        terms |= _terms(step.text)
    return terms


def _score(question_terms: set[str], procedure_terms: set[str]) -> float:
    """Coverage of the question terms, damped when few terms matched."""
    matched = len(question_terms & procedure_terms)
    if matched == 0:
        return 0.0
    coverage = matched / len(question_terms)
    return min(coverage * matched / (matched + _WEIGHT_OFFSET), 1.0)


class LexicalRetriever:
    """Scores every procedure by the share of question terms it contains."""

    def __init__(self, service: ProcedureService) -> None:
        self._service = service

    def search(self, question: str, limit: int) -> list[Candidate]:
        """Return up to `limit` candidates, best score first, ties by slug."""
        question_terms = _terms(question)
        found: list[Candidate] = []
        for summary in self._service.list_procedures():
            procedure = self._service.get_procedure(summary.slug)
            if procedure is None:
                continue
            score = _score(question_terms, _procedure_terms(procedure))
            found.append(Candidate(slug=procedure.slug, title=procedure.title, score=score))
        found.sort(key=lambda c: (-c.score, c.slug))
        return found[:limit]

"""Default retriever: absolute lexical overlap over the procedure knowledge base."""

import re
from collections import Counter

from agents.bureaucracy_assistant.text import fold
from agents.bureaucracy_assistant.types import Candidate
from core.procedures import Procedure, ProcedureService

_TOKEN = re.compile(r"[^\W_]+")
# A term found in n procedures weighs 1 / n. Score = mass / (mass + k) over the matched
# terms: a term unique to one procedure passes 0.5 (1 / 1.8), a term shared by two or more
# stays below it (0.5 / 1.3), and the score stays below 1.0 and does not depend on the top hit.
_SATURATION = 0.8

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


def _score(question_terms: set[str], procedure_terms: set[str], doc_freq: Counter[str]) -> float:
    """Saturating sum of the rarity weights of the matched terms."""
    mass = sum(1 / doc_freq[term] for term in question_terms & procedure_terms)
    return mass / (mass + _SATURATION)


class LexicalRetriever:
    """Scores every procedure by the rarity-weighted question terms it contains."""

    def __init__(self, service: ProcedureService) -> None:
        self._service = service

    def search(self, question: str, limit: int) -> list[Candidate]:
        """Return up to `limit` candidates, best score first, ties by slug."""
        question_terms = _terms(question)
        procedures = self._load_procedures()
        term_sets = [_procedure_terms(p) for p in procedures]
        doc_freq = Counter(term for terms in term_sets for term in terms)
        found = [
            Candidate(slug=p.slug, title=p.title, score=_score(question_terms, terms, doc_freq))
            for p, terms in zip(procedures, term_sets, strict=True)
        ]
        found.sort(key=lambda c: (-c.score, c.slug))
        return found[:limit]

    def _load_procedures(self) -> list[Procedure]:
        loaded = (self._service.get_procedure(s.slug) for s in self._service.list_procedures())
        return [p for p in loaded if p is not None]

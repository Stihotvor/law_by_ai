"""Default retriever: absolute lexical overlap over the procedure knowledge base."""

import re
from collections import Counter

from agents.bureaucracy_assistant.text import fold
from agents.bureaucracy_assistant.types import Candidate
from core.procedures import Procedure, ProcedureService

_TOKEN = re.compile(r"[^\W_]+")
# Per matched term the weight is strength / n: n is the number of procedures that contain the
# term, strength is 0.5 + 0.5 / (t + 1) when the term is in a title with t terms (a short
# title names its terms more clearly) and 0.25 when it is only in step text.
# Score = mass / (mass + k) over the summed weights: it is 0.0 with no overlap, below 1.0,
# absolute, a term only in step text or shared by 3 procedures stays below 0.5, and a title
# term shared by 2 procedures passes only in the procedure with the shorter title.
_SATURATION = 0.29
_TITLE_BASE = 0.5
_STEP_STRENGTH = 0.25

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


class _Profile:
    """One procedure with its title terms and all its terms."""

    def __init__(self, procedure: Procedure) -> None:
        self.procedure = procedure
        self.title = _terms(procedure.title)
        self.terms = set(self.title)
        for step in procedure.steps:
            self.terms |= _terms(step.text)

    def strength(self, term: str) -> float:
        if term in self.title:
            return _TITLE_BASE + _TITLE_BASE / (len(self.title) + 1)
        return _STEP_STRENGTH


def _score(question_terms: set[str], profile: _Profile, doc_freq: Counter[str]) -> float:
    """Saturating sum of the rarity and title weights of the matched terms."""
    mass = sum(profile.strength(t) / doc_freq[t] for t in question_terms & profile.terms)
    return mass / (mass + _SATURATION)


class LexicalRetriever:
    """Scores every procedure by the rarity-weighted question terms it contains."""

    def __init__(self, service: ProcedureService) -> None:
        self._service = service

    def search(self, question: str, limit: int) -> list[Candidate]:
        """Return up to `limit` candidates, best score first, ties by slug."""
        question_terms = _terms(question)
        profiles = [_Profile(p) for p in self._load_procedures()]
        doc_freq = Counter(term for profile in profiles for term in profile.terms)
        found = [
            Candidate(
                slug=profile.procedure.slug,
                title=profile.procedure.title,
                score=_score(question_terms, profile, doc_freq),
                revision=profile.procedure.revision,
            )
            for profile in profiles
        ]
        found.sort(key=lambda c: (-c.score, c.slug))
        return found[:limit]

    def _load_procedures(self) -> list[Procedure]:
        loaded = (self._service.get_procedure(s.slug) for s in self._service.list_procedures())
        return [p for p in loaded if p is not None]

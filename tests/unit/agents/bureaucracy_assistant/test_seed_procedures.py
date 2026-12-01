"""Guard: no seed procedure step may be dropped by ``core.citations.decide``."""

from datetime import date
from pathlib import Path

import pytest

from core.citations import Answer, NoReliableAnswer, ScoredHit, decide
from core.procedures import Procedure, parse_procedure_yaml

DATA_DIR = Path(__file__).resolve().parents[4] / "data" / "procedures"
REQUIRED_SLUGS = {"pesel", "residence-card", "tax-id"}
MIN_CONFIDENCE = 0.5


def _load_seeds() -> dict[str, Procedure]:
    seeds: dict[str, Procedure] = {}
    for path in sorted(DATA_DIR.glob("*.yaml")):
        text = path.read_text(encoding="utf-8")
        procedure = parse_procedure_yaml(text, date.today(), source=path.name)
        seeds[procedure.slug] = procedure
    return seeds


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


SEEDS = _load_seeds()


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

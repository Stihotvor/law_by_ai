"""The unreviewed Polish drafts match the seed files, except for ``text_pl``.

Not in the bureaucracy assistant folder: the mutation run copies no ``docs/``.
"""

from datetime import date
from pathlib import Path

import pytest
from fakes.procedures import SEED_DIR

from core.procedures import parse_procedure_yaml

ROOT = Path(__file__).resolve().parents[4]
DRAFT_DIR = ROOT / "docs" / "design" / "polish-procedure-data" / "text-pl-draft"


@pytest.mark.parametrize("slug", ["pesel", "residence-card", "tax-id"])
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

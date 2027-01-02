"""Draft procedures wait for the owner: they must upload cleanly and never be seeded."""

from datetime import UTC, date, datetime
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import urlsplit

import pytest

from agents.bureaucracy_assistant.lexical_retriever import LexicalRetriever
from bootstrap.init_stack import PROCEDURES_DIR
from core.procedures import ProcedureService, ProcedureSummary, parse_procedure_yaml, shown
from core.procedures.service import check_caps

DRAFTS_DIR = PROCEDURES_DIR / "drafts"
DRAFTS = sorted(DRAFTS_DIR.glob("*.yaml"))
OFFICIAL_HOSTS = {
    "api.sejm.gov.pl",
    "eli.gov.pl",
    "mos.cudzoziemcy.gov.pl",
    "pacjent.gov.pl",
    "podatki.gov.pl",
    "warszawa19115.pl",
    "www.gov.pl",
    "www.mos.cudzoziemcy.gov.pl",
    "www.zus.pl",
}
SEEDED_SLUGS = {path.stem for path in PROCEDURES_DIR.glob("*.yaml")}


@pytest.mark.parametrize("path", DRAFTS, ids=lambda p: p.stem)
def test_draft_parses_and_cites_official_pages(path: Path) -> None:
    procedure = parse_procedure_yaml(path.read_text(encoding="utf-8"), date.today())
    check_caps(procedure, path.name)

    assert procedure.slug == path.stem
    assert procedure.slug not in SEEDED_SLUGS
    assert procedure.aliases
    assert {urlsplit(step.source_url).hostname for step in procedure.steps} <= OFFICIAL_HOSTS
    # Polish is the main version, and every draft keeps a full English translation.
    assert procedure.schema_version == 3
    assert shown(procedure, "en").note is None


def test_child_benefit_draft_exists() -> None:
    assert DRAFTS_DIR / "child-benefit.yaml" in DRAFTS


@pytest.mark.parametrize(
    "question",
    [
        "How do I get the child benefit?",
        "Jak złożyć wniosek o 800 plus?",
        "Komu przysługuje świadczenie wychowawcze?",
        "800+ for foreigners",
        "800plus",
    ],
)
def test_child_benefit_aliases_match_the_questions_people_ask(question: str) -> None:
    assert _child_benefit_score(question) > 0.5


@pytest.mark.parametrize(
    "question",
    [
        "zasiłek opiekuńczy na chore dziecko",
        "zasiłek rodzinny na dziecko",
        "dodatek z tytułu urodzenia dziecka",
    ],
)
def test_child_benefit_aliases_ignore_other_benefits(question: str) -> None:
    assert _child_benefit_score(question) == 0


@pytest.mark.parametrize(
    "question",
    [
        "How do I register a birth?",
        "birth registration for foreigners",
        "Where do I get a birth certificate?",
        "Jak wygląda zgłoszenie urodzenia dziecka?",
        "rejestracja urodzenia cudzoziemca",
    ],
)
def test_birth_registration_aliases_match_the_questions_people_ask(question: str) -> None:
    assert _score("birth-registration", question) > 0.5


@pytest.mark.parametrize(
    "question",
    ["How do I get the child benefit?", "numer PESEL", "dodatek z tytułu urodzenia dziecka"],
)
def test_birth_registration_aliases_ignore_other_matters(question: str) -> None:
    assert _score("birth-registration", question) == 0


@pytest.mark.parametrize(
    "question",
    [
        "How do I file my income tax return?",
        "When is the PIT return due?",
        "Jak zrobić rozliczenie PIT?",
        "Do kiedy złożyć zeznanie podatkowe PIT?",
        "How does Your e-PIT work?",
        "When do I file my tax return?",
        "How do I submit a tax return?",
        "I am filing a tax return, where do I start?",
        "When is my tax return due?",
        "What is the tax-return deadline?",
        "When is the VAT and the PIT return due?",
    ],
)
def test_pit_return_aliases_match_the_questions_people_ask(question: str) -> None:
    assert _score("pit-return", question) > 0.5


@pytest.mark.parametrize(
    "question",
    [
        "How do I get the child benefit?",
        "numer PESEL",
        "How do I register a birth?",
        "podatek od nieruchomości",
        "roczne rozliczenie podatku VAT",
        "How do I file my VAT tax return?",
        "What is the VAT tax return deadline?",
        "When do I file a value added tax return?",
        "Is tax due when I return to Poland?",
        "Do I file tax if I return to Poland?",
        "When do I file a CIT tax return?",
        "When do I file a PCC tax return?",
        "When do I file an excise tax return?",
        "When do I file a corporate tax return?",
        "When do I file a corporation tax return?",
        "When do I file a tax return for my company?",
        "When do companies file a tax return?",
        "When do I file a tax return for a gift?",
        "When do I file a tax return for gifts?",
        "When do I file a tax return for a donation?",
        "When do I file a tax return for donations?",
        "When do I file an inheritance tax return?",
        "When do I file a tax return on inheritances?",
        "I inherited a flat, when do I file a tax return?",
        "I am inheriting money, when do I file a tax return?",
        "When do I file a real estate tax return?",
        "When do I file a property tax return?",
        "When do I file a tax return for properties?",
        "When do I file a corporate income tax return?",
        "When does a company file an income tax return?",
        "When is the CIT income tax return deadline?",
    ],
)
def test_pit_return_aliases_ignore_other_matters(question: str) -> None:
    assert _score("pit-return", question) == 0


def _child_benefit_score(question: str) -> float:
    return _score("child-benefit", question)


def _score(slug: str, question: str) -> float:
    draft = parse_procedure_yaml(
        (DRAFTS_DIR / f"{slug}.yaml").read_text(encoding="utf-8"), date.today()
    )
    service = Mock(spec=ProcedureService)
    service.list_procedures.return_value = [
        ProcedureSummary(
            slug=draft.slug,
            title=draft.title,
            revision=1,
            updated_at=datetime.now(UTC),
            aliases=draft.aliases,
        )
    ]

    return LexicalRetriever(service).search(question, 1)[0].score


def _steps(slug: str) -> dict[str, tuple[str, str]]:
    text = (DRAFTS_DIR / f"{slug}.yaml").read_text(encoding="utf-8")
    procedure = parse_procedure_yaml(text, date.today())

    view = shown(procedure, "en")
    return {step.key: (step.text, step.source_url) for step in view.steps}


def test_child_benefit_work_condition_says_whom_it_excludes() -> None:
    steps = _steps("child-benefit")
    excluded = "does not apply to citizens of Poland, EU or EFTA states or the United Kingdom"

    assert excluded in steps["work-condition"][0]
    assert "work condition" in steps["foreigner-conditions"][0]
    assert "EU, EFTA and United Kingdom" in steps["foreigner-conditions"][0]
    assert "If the work condition applies to you" in steps["watch-for-suspension"][0]


def test_birth_registration_states_the_presumption_of_the_husbands_fatherhood() -> None:
    text, source = _steps("birth-registration")["husband-presumption"]

    assert "300 days" in text
    assert "separation" in text
    assert "second husband" in text
    assert "DU/2026/236" in source


def test_birth_registration_counts_three_months_from_the_fathers_declaration() -> None:
    text, source = _steps("birth-registration")["father-not-married"]

    assert "within 3 months from the day of the father's declaration" in text
    assert urlsplit(source).hostname == "www.gov.pl"


def test_birth_registration_states_the_age_rules_for_recognition() -> None:
    text, _ = _steps("birth-registration")["paternity-under-18"]

    assert "16" in text
    assert "guardianship court" in text


def test_birth_registration_gives_the_eu_filing_deadline() -> None:
    text, _ = _steps("birth-registration")["residence-eu-citizens"]

    assert "the day after 3 months from the date of entry" in text


def test_birth_registration_has_no_reviewer_wording() -> None:
    texts = " ".join(text for text, _ in _steps("birth-registration").values())

    assert "gov.pl" not in texts
    assert "Warsaw" not in texts

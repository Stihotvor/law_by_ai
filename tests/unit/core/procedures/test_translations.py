"""Schema version 3: a Polish main version with translations (ADR-0021)."""

from datetime import date

import pytest

from core.procedures import (
    Procedure,
    ProcedureValidationError,
    parse_procedure_yaml,
    shown,
    title_in,
)
from core.procedures.service import check_caps

TODAY = date(2027, 1, 2)
V3 = """\
schema_version: 3
slug: pesel
title: Numer PESEL
translations:
  en:
    title: PESEL number
steps:
  - key: one
    text: Pierwszy krok.
    verify_with_office: Sprawdź w urzędzie.
    translations:
      en:
        text: First step.
        verify_with_office: Check with the office.
    source_url: https://www.gov.pl/web/pesel
    last_checked: 2027-01-02
  - key: two
    text: Drugi krok.
    verify_with_office: Zapytaj w urzędzie.
    source_url: https://www.gov.pl/web/pesel
    last_checked: 2027-01-02
"""
V2 = """\
schema_version: 2
slug: pesel
title: PESEL number
steps:
  - key: one
    text: First step.
    text_pl: Pierwszy krok.
    verify_with_office: Check with the office.
    source_url: https://www.gov.pl/web/pesel
    last_checked: 2027-01-02
"""


def _parse(text: str) -> Procedure:
    return parse_procedure_yaml(text, TODAY)


def _reason(text: str) -> str:
    with pytest.raises(ProcedureValidationError) as caught:
        _parse(text)
    return caught.value.reason


def test_polish_reader_gets_the_main_version() -> None:
    view = shown(_parse(V3), "pl")

    assert view.title == "Numer PESEL"
    assert [s.text for s in view.steps] == ["Pierwszy krok.", "Drugi krok."]
    assert view.steps[0].verify_with_office == "Sprawdź w urzędzie."
    assert view.note is None


def test_english_reader_gets_the_translation_and_polish_for_what_is_missing() -> None:
    view = shown(_parse(V3), "en")

    assert view.title == "PESEL number"
    assert [s.text for s in view.steps] == ["First step.", "Drugi krok."]
    assert view.steps[0].verify_with_office == "Check with the office."
    assert view.steps[1].verify_with_office == "Zapytaj w urzędzie."
    assert view.note is not None
    assert "Polish" in view.note


@pytest.mark.parametrize("language", ["uk", "en"])
def test_language_without_translation_shows_polish_with_a_note(language: str) -> None:
    text = V3.replace("\n      en:\n", "\n      uk:\n") if language == "en" else V3
    view = shown(_parse(text), language)  # type: ignore[arg-type]

    assert view.steps[0].text == "Pierwszy krok."
    assert view.note is not None


def test_old_revision_keeps_english_main_and_polish_text_pl() -> None:
    procedure = _parse(V2)

    assert shown(procedure, "en").steps[0].text == "First step."
    assert shown(procedure, "en").note is None
    assert shown(procedure, "pl").steps[0].text == "Pierwszy krok."


@pytest.mark.parametrize("language", ["pl", "uk"])
def test_old_revision_says_that_some_of_it_is_english(language: str) -> None:
    """The title and the office note of versions 1 and 2 are English only."""
    note = shown(_parse(V2), language).note  # type: ignore[arg-type]

    assert note is not None
    assert "English" in note


def test_old_revision_without_polish_shows_english_with_a_note() -> None:
    view = shown(_parse(V2.replace("    text_pl: Pierwszy krok.\n", "")), "pl")

    assert view.steps[0].text == "First step."
    assert view.note is not None
    assert "English" in view.note


def test_title_in_falls_back_to_the_main_title() -> None:
    procedure = _parse(V3)

    assert title_in(procedure.title, procedure.translations, "en") == "PESEL number"
    assert title_in(procedure.title, procedure.translations, "uk") == "Numer PESEL"
    assert title_in(procedure.title, procedure.translations, "pl") == "Numer PESEL"


def test_version_3_refuses_text_pl() -> None:
    text = V3.replace("    text: Drugi krok.\n", "    text: Drugi krok.\n    text_pl: Drugi.\n")

    assert "text_pl_not_in_version_3" in _reason(text)


@pytest.mark.parametrize("header_only", [True, False], ids=["title", "step"])
def test_version_2_refuses_translations(header_only: bool) -> None:
    extra = "translations:\n  en:\n    title: T\n"
    step = "    translations:\n      en:\n        text: T\n"
    text = V2.replace("steps:\n", extra + "steps:\n") if header_only else V2 + step

    assert "translations_need_version_3" in _reason(text)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("  en:\n    title:", "  de:\n    title:"),
        ("        text: First step.\n", "        text: '  '\n"),
        ("    title: PESEL number\n", "    title: '  '\n"),
        (
            "      en:\n        text: First step.\n"
            "        verify_with_office: Check with the office.\n",
            "      en: {}\n",
        ),
    ],
    ids=["unknown-language", "blank-text", "blank-title", "empty-translation"],
)
def test_bad_translation_is_rejected(old: str, new: str) -> None:
    assert old in V3
    with pytest.raises(ProcedureValidationError):
        _parse(V3.replace(old, new))


def test_too_long_translation_is_refused() -> None:
    procedure = _parse(V3.replace("First step.", "x" * 4001))

    with pytest.raises(ProcedureValidationError) as caught:
        check_caps(procedure, "file")

    assert caught.value.step_key == "one"


def test_content_of_version_3_has_translations_and_no_text_pl() -> None:
    content = _parse(V3).content()

    assert content["translations"]["en"]["title"] == "PESEL number"
    assert all("text_pl" not in step for step in content["steps"])
    assert Procedure.model_validate(content).content() == content


def test_content_of_version_2_has_no_translations() -> None:
    content = _parse(V2).content()

    assert "translations" not in content
    assert all("translations" not in step for step in content["steps"])

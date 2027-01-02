"""The text of a procedure in the language of a reader (ADR-0021). Pure.

Version 3 holds Polish as the main text and translations beside it. Versions 1 and 2 hold
English as the main text and Polish in ``text_pl``.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Literal

from .models import Procedure, Step, TitleTranslation, TranslationLanguage

Language = Literal["pl", "en", "uk"]

POLISH_SHOWN_NOTE = "Part of this procedure is not translated yet. The Polish text is shown for it."
ENGLISH_SHOWN_NOTE = (
    "Part of this procedure has no Polish text yet. The English text is shown for it."
)


@dataclass(frozen=True)
class ShownStep:
    """One step as a reader sees it."""

    key: str
    text: str
    source_url: str
    last_checked: date
    verify_with_office: str


@dataclass(frozen=True)
class ShownProcedure:
    """``note`` is set when part of the text is not in the language that was asked for."""

    title: str
    steps: tuple[ShownStep, ...]
    note: str | None


def title_in(
    title: str,
    translations: Mapping[TranslationLanguage, TitleTranslation],
    language: Language,
) -> str:
    """Return the translated title, else the main one."""
    found = None if language == "pl" else translations.get(language)
    return title if found is None else found.title


def _polish_main(step: Step, language: Language) -> tuple[str, str, bool]:
    """Version 3: return text, office note and whether a Polish field stands in."""
    if language == "pl":
        return step.text, step.verify_with_office, False
    found = step.translations.get(language)
    text = None if found is None else found.text
    note = None if found is None else found.verify_with_office
    return (
        text or step.text,
        note or step.verify_with_office,
        text is None or note is None,
    )


def _english_main(step: Step, language: Language) -> tuple[str, str, bool]:
    """Versions 1 and 2: the office note exists in English only."""
    if language != "pl":
        return step.text, step.verify_with_office, False
    return step.text_pl or step.text, step.verify_with_office, step.text_pl is None


def shown(procedure: Procedure, language: Language) -> ShownProcedure:
    """Return *procedure* in *language*, with the main text where a translation is missing."""
    polish_main = procedure.schema_version >= 3
    pick = _polish_main if polish_main else _english_main
    steps: list[ShownStep] = []
    fell_back = polish_main and language != "pl" and language not in procedure.translations
    for step in procedure.steps:
        text, office, missing = pick(step, language)
        fell_back = fell_back or missing
        steps.append(ShownStep(step.key, text, step.source_url, step.last_checked, office))
    # An old revision has no Ukrainian text at all, so its English is not noted as Polish.
    note = POLISH_SHOWN_NOTE if polish_main else ENGLISH_SHOWN_NOTE
    return ShownProcedure(
        title=title_in(procedure.title, procedure.translations, language),
        steps=tuple(steps),
        note=note if fell_back else None,
    )

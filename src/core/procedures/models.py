"""Frozen procedure models (schema version pinned by a unit test)."""

import re
from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, Self, cast
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

# The newest accepted version. Older files stay valid; they cannot carry the newer fields.
SCHEMA_VERSION = 3

KEBAB_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"

KebabStr = Annotated[str, StringConstraints(pattern=KEBAB_PATTERN)]


def _check_not_blank(value: str) -> str:
    if not value.strip():
        raise PydanticCustomError("blank_string", "value must not be blank")
    return value


NonEmptyStr = Annotated[str, AfterValidator(_check_not_blank)]


MAX_URL_CHARS = 2048
# Import caps: a procedure is saved as an answer with one citation per step, so
# these must match the answer caps in core.answers or it could never be saved.
MAX_STEPS = 100  # must match MAX_CITATIONS (core.answers)
MAX_STEP_TEXT_CHARS = 4000  # must match MAX_QUOTE_LENGTH (core.answers)
MAX_STEP_KEY_CHARS = 64  # must match MAX_DOCUMENT_ID_LENGTH (core.answers)
MAX_SLUG_CHARS = 128  # must match MAX_PROCEDURE_SLUG_LENGTH (core.answers)

MAX_ALIASES = 50  # must match CHECK ck_procedure_aliases_max

# Printable ASCII without space and backslash: no whitespace, control or non-ASCII.
_URL_CHARS = re.compile(r"[\x21-\x5b\x5d-\x7e]+")


def _check_source_url(value: str) -> str:
    """Syntax check only: length, characters, https, a host, no credentials. No network."""
    if len(value) > MAX_URL_CHARS:
        raise PydanticCustomError("url_length", "source_url is too long")
    if not _URL_CHARS.fullmatch(value):
        raise PydanticCustomError("url_chars", "source_url holds a forbidden character")
    parts = urlsplit(value)
    if parts.scheme != "https":
        raise PydanticCustomError("url_scheme", "source_url must use https")
    if not parts.hostname:
        raise PydanticCustomError("url_host", "source_url needs a host")
    if "@" in parts.netloc:
        raise PydanticCustomError("url_credentials", "source_url must not hold credentials")
    return value


def _check_alias(value: str) -> str:
    """No control character: the database CHECK joins aliases with one to find blank items."""
    if not value.isprintable():
        raise PydanticCustomError("alias_chars", "alias holds a forbidden character")
    return value


Alias = Annotated[NonEmptyStr, AfterValidator(_check_alias)]

HttpsUrl = Annotated[str, AfterValidator(_check_source_url)]

_FROZEN = ConfigDict(frozen=True, extra="forbid")


TranslationLanguage = Literal["en", "uk"]


class TitleTranslation(BaseModel):
    """The title in one language."""

    model_config = _FROZEN

    title: NonEmptyStr


class StepTranslation(BaseModel):
    """The texts of one step in one language. A missing field shows the Polish one."""

    model_config = _FROZEN

    text: NonEmptyStr | None = None
    verify_with_office: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _holds_something(self) -> Self:
        if self.text is None and self.verify_with_office is None:
            raise PydanticCustomError("empty_translation", "a translation needs a field")
        return self


class Step(BaseModel):
    """One curated step. ``last_checked`` must not lie after ``context['today']``.

    From schema version 3 ``text`` and ``verify_with_office`` are Polish, and
    ``translations`` holds other languages. In versions 1 and 2 they are English, and
    ``text_pl`` is the Polish text (version 2), or ``None``.
    """

    model_config = _FROZEN

    key: KebabStr
    text: NonEmptyStr
    source_url: HttpsUrl
    last_checked: date
    verify_with_office: NonEmptyStr
    text_pl: NonEmptyStr | None = None
    translations: dict[TranslationLanguage, StepTranslation] = {}

    @field_validator("last_checked")
    @classmethod
    def _not_in_future(cls, value: date, info: ValidationInfo) -> date:
        context = cast("dict[str, object]", info.context or {})
        today = context.get("today")
        if isinstance(today, date) and value > today:
            raise PydanticCustomError("date_in_future", "last_checked lies in the future")
        return value


class Procedure(BaseModel):
    """A procedure with ordered steps. ``revision`` is set by the repository on read.

    ``aliases`` (schema version 2) are the phrases a question is matched against. A
    procedure with no alias is never matched by the assistant. From schema version 3
    ``title`` is Polish and ``translations`` holds other languages.
    """

    model_config = _FROZEN

    # The last value must equal SCHEMA_VERSION; a unit test pins both.
    schema_version: Literal[1, 2, 3]
    slug: KebabStr
    title: NonEmptyStr
    steps: Annotated[tuple[Step, ...], Field(min_length=1)]
    aliases: Annotated[tuple[Alias, ...], Field(max_length=MAX_ALIASES)] = ()
    revision: Annotated[int, Field(ge=1)] | None = None
    translations: dict[TranslationLanguage, TitleTranslation] = {}

    @field_validator("steps")
    @classmethod
    def _unique_keys(cls, steps: tuple[Step, ...]) -> tuple[Step, ...]:
        seen: set[str] = set()
        for step in steps:
            if step.key in seen:
                raise PydanticCustomError(
                    "duplicate_step_key", "duplicate step key", {"step_key": step.key}
                )
            seen.add(step.key)
        return steps

    @model_validator(mode="after")
    def _fields_match_the_version(self) -> Self:
        if self.schema_version == 1 and self.aliases:
            raise PydanticCustomError("aliases_need_version_2", "aliases need schema_version 2")
        if self.schema_version < 3 and self.translations:
            raise PydanticCustomError(
                "translations_need_version_3", "translations need schema_version 3"
            )
        for step in self.steps:
            self._check_step_version(step)
        return self

    def _check_step_version(self, step: Step) -> None:
        problem: tuple[str, str] | None = None
        if self.schema_version == 1 and step.text_pl is not None:
            problem = ("text_pl_needs_version_2", "text_pl needs schema_version 2")
        elif self.schema_version >= 3 and step.text_pl is not None:
            problem = ("text_pl_not_in_version_3", "schema_version 3 text is Polish already")
        elif self.schema_version < 3 and step.translations:
            problem = ("translations_need_version_3", "translations need schema_version 3")
        if problem is not None:
            raise PydanticCustomError(problem[0], problem[1], {"step_key": step.key})

    def content(self) -> dict[str, Any]:
        """Return the JSON content of a revision row, without ``revision``.

        An older version leaves the newer fields out, so it still equals the rows that
        were stored before those fields existed and a re-import changes nothing.
        """
        exclude: dict[str, Any] = {"revision": True}
        newer: set[str] = set()
        if self.schema_version == 1:
            exclude["aliases"] = True
            newer |= {"text_pl"}
        if self.schema_version < 3:
            exclude["translations"] = True
            newer |= {"translations"}
        else:
            newer |= {"text_pl"}
        exclude["steps"] = {"__all__": newer}
        return self.model_dump(mode="json", exclude=exclude)


class ProcedureSummary(BaseModel):
    """Slug, title, aliases, current revision and its time for listings."""

    model_config = _FROZEN

    slug: str
    title: str
    revision: int
    updated_at: datetime
    aliases: tuple[str, ...] = ()
    translations: dict[TranslationLanguage, TitleTranslation] = {}


class RevisionState(StrEnum):
    """Readers see approved revisions only. Values match CHECK ck_procedure_revision_state."""

    DRAFT = "draft"
    APPROVED = "approved"


class RevisionInfo(BaseModel):
    """One revision of a procedure: who saved it and who approved it. It holds no content.

    ``approved_by`` is ``None`` for a draft, and for a revision that was live before
    approvals existed.
    """

    model_config = _FROZEN

    revision: int
    actor: str
    created_at: datetime
    state: RevisionState
    approved_by: str | None = None
    approved_at: datetime | None = None


class RevisionDetail(RevisionInfo):
    """One revision with its content. ``procedure.revision`` equals ``revision``."""

    procedure: Procedure


class PendingDraft(RevisionInfo):
    """A draft that is newer than the approved revision of its procedure."""

    slug: str
    current_revision: int | None


class ImportResult(BaseModel):
    """Outcome of one import: the newest revision, its state, and whether it is new."""

    model_config = _FROZEN

    slug: str
    revision: int
    state: RevisionState
    changed: bool
    skipped: bool = False

    @model_validator(mode="after")
    def _skip_writes_nothing(self) -> Self:
        if self.skipped and self.changed:
            raise ValueError("a skipped import cannot have changed")
        return self

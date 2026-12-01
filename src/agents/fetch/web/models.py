"""Result models of the web fetcher: a fetched page or a skip result."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from agents.fetch.contracts import require_aware


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class WebPage(_Model):
    title: str
    text: str
    url: str = Field(min_length=1)
    fetched_at: datetime

    @field_validator("fetched_at")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        return require_aware(value)


class SkipResult(_Model):
    reason: str = Field(min_length=1)
    url: str

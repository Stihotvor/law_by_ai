"""Result models of the web fetcher: a fetched page or a skip result."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from agents.fetch.contracts import require_aware

SkipReason = Literal[
    "robots_disallowed", "robots_unavailable", "unsupported_content_type", "unsupported_encoding"
]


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


class WebSkip(_Model):
    reason: SkipReason
    url: str

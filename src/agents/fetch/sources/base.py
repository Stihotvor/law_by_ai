"""Legal source ABC and registry."""

from abc import ABC, abstractmethod
from typing import ClassVar

from agents.fetch.contracts import (
    DocumentFilter,
    DocumentMeta,
    DocumentPage,
    DocumentRef,
    FetchedDocument,
)
from agents.fetch.errors import InvalidReferenceError
from agents.fetch.registry import Registry
from agents.fetch.strategies.base import FetchStrategy


class LegalSource(ABC):
    name: ClassVar[str]
    base_url: ClassVar[str]
    strategy_name: ClassVar[str]
    allow_private_hosts: ClassVar[bool] = False

    def __init__(self, strategy: FetchStrategy) -> None:
        self.strategy = strategy

    @classmethod
    def id_from_url(cls, url: str) -> str:
        """Map a known public URL of a document to its id; no request is sent.

        A source with known URL forms overrides this. Raise InvalidReferenceError for a
        URL that is not a document of this source.
        """
        raise InvalidReferenceError("source accepts no document URL")

    @classmethod
    def to_external_id(cls, text: str) -> str:
        """Return the document id for user input: an id as given, or the id of a URL."""
        return cls.id_from_url(text) if "://" in text else text

    @abstractmethod
    def list_documents(self, flt: DocumentFilter) -> DocumentPage: ...

    @abstractmethod
    def get_document_meta(self, ref: DocumentRef) -> DocumentMeta: ...

    @abstractmethod
    def fetch_document(self, ref: DocumentRef) -> FetchedDocument:
        """Return raw bytes, no parsing, tenant_id None."""


def _validate_source(name: str, cls: object) -> None:
    if not (isinstance(cls, type) and issubclass(cls, LegalSource)):
        raise TypeError(f"{cls!r} is not a LegalSource subclass")
    if getattr(cls, "name", None) != name:
        raise TypeError(f"source name must equal registered name {name!r}")
    if not str(getattr(cls, "base_url", "")).startswith("https://"):
        raise TypeError(f"source {name!r}: base_url must start with https://")
    if not getattr(cls, "strategy_name", ""):
        raise TypeError(f"source {name!r}: strategy_name must be non-empty")


SOURCES: Registry[type[LegalSource]] = Registry("sources", _validate_source)

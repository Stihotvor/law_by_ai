"""Links between laws as PostgreSQL keeps them, and the law text they come from.

PostgreSQL is the source of truth of the graph (ADR-0019): these values are enough to
build the links again.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DocumentLink:
    """A link (``target_key``), or an unresolved reference (``reason``)."""

    source_key: str
    relationship: str
    target_key: str | None
    reason: str | None
    quote: str


@dataclass(frozen=True)
class IncomingLink:
    """A stored link seen from its target: whose document it comes from, without the text."""

    tenant_id: str | None
    document_id: str
    source_key: str
    relationship: str
    target_key: str


@dataclass(frozen=True)
class RelatedLaw:
    """A law linked with another one. ``document_id`` is ``None`` when it is not loaded."""

    law_key: str
    relationships: tuple[str, ...]
    document_id: str | None
    title: str | None


@dataclass(frozen=True)
class RelatedLaws:
    """The laws that one law refers to, and the laws that refer to it."""

    outgoing: tuple[RelatedLaw, ...]
    incoming: tuple[RelatedLaw, ...]


@dataclass(frozen=True)
class LawDocument:
    """An approved document that is a law: it has an ELI id. ``tenant_id=None`` is shared."""

    id: str
    tenant_id: str | None
    law_key: str
    source_url: str
    content: str

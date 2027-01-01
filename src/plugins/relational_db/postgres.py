"""PostgreSQL data store: legal-document CRUD + user/tenant models with RLS
(ADR-0003, ADR-0013, ADR-0014).

Direct PostgreSQL integration using SQLAlchemy 2.0 ORM (no plugin indirection,
ADR-0014). Schema is managed by Alembic migrations (issue #9) — see
``migrations/`` and ``docs/migrations.md``. Migrations run as the owner role;
:meth:`PostgreSQLStore.initialize` only checks that the database is at head.

- Document CRUD (issue #9): shared ``legal_document`` table. The queries filter by
  ``tenant_id``, and row level security applies the same rules in the database. Each call
  sets the tenant it resolved (:func:`core.security.tenant_context`).
- Document reject (issue #92): delete the row and write a ``rejected_document``
  audit row in one transaction, then notify an optional deletion hook.
- User/tenant management (issue #52 / ADR-0013): ``users`` and ``tenants`` tables
  with PostgreSQL row-level security keyed on the current tenant. The queries live
  in :class:`~plugins.relational_db.user_store.UserStoreMixin`.

RLS model: queries are scoped to the tenant stored in the ``app.current_tenant``
session setting (see :func:`apply_tenant_rls`), which is populated from the
``core.security.tenant`` contextvar when a transaction begins. The policies fail
closed: when the setting is empty, tenant-owned tables return no rows. Login,
which runs before a tenant is known, calls the ``auth_lookup_user`` function.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Select,
    and_,
    create_engine,
    delete,
    event,
    exists,
    func,
    literal_column,
    or_,
    select,
    text,
)
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError
from sqlalchemy.sql import ColumnElement

from config.settings import PoolConfig, get_settings
from core.content_hash import content_hash
from core.document_versions import VersionRepository
from core.documents import (
    MAX_RECENT_CHANGES,
    DocumentFilters,
    DocumentPage,
    DocumentSummary,
    FacetCount,
    SavedDocument,
    SaveOutcome,
    check_area,
    check_list_args,
)
from core.polish_text import query_groups
from core.procedures import ProcedureRepository
from core.security import get_current_tenant, require_admin_principal, tenant_context
from core.source_url import MAX_SOURCE_URL_CHARS, WEB_SOURCE, normalize_source_url
from data.models import Base, DocumentStatus, LegalDocument, RejectedDocument
from plugins.relational_db.chunks import PostgresChunkStore
from plugins.relational_db.facets import facet_counts_stmt, filter_predicates
from plugins.relational_db.mappers import apply_update as _apply_update
from plugins.relational_db.mappers import doc_to_dict as _doc_to_dict
from plugins.relational_db.mappers import facet_text as _facet_text
from plugins.relational_db.mappers import login_user_to_dict as _login_user_to_dict  # noqa: F401 (re-export)
from plugins.relational_db.mappers import parse_dt as _parse_dt
from plugins.relational_db.procedures import PostgresProcedureRepository
from plugins.relational_db.schema_check import SchemaNotAtHeadError
from plugins.relational_db.schema_check import check_schema_head as _check_schema_head
from plugins.relational_db.search import (
    matches,
    payload_terms,
    search_vector,
    terms_of,
    ts_query,
)
from plugins.relational_db.sources import list_sources_stmt
from plugins.relational_db.tenant_models import Tenant, User
from plugins.relational_db.user_store import UserStoreMixin

if TYPE_CHECKING:
    from plugins.relational_db.answers import PostgresAnswerStore
    from plugins.relational_db.document_links import PostgresLawLinkReader
    from plugins.relational_db.document_versions import PostgresVersionStore
    from plugins.relational_db.failed_tasks import PostgresFailedTaskStore
    from plugins.relational_db.law_versions import PostgresLawVersionStore
    from plugins.relational_db.progress import PostgresProgressStore
    from plugins.relational_db.search_reader import PostgresSearchReader

_log = logging.getLogger(__name__)

# ``Base`` and ``LegalDocument`` live in ``data.models`` (issue #16); re-exported
# here so existing imports (e.g. ``migrations/env.py``) keep working.
__all__ = [
    "TENANT_SETTING",
    "Base",
    "LegalDocument",
    "PostgreSQLStore",
    "SchemaNotAtHeadError",
    "StoreDocumentDuplicateError",
    "StoreDocumentNotFoundError",
    "StoreDocumentRejectedError",
    "StoreDocumentTextChangedError",
    "StoreQueryTimedOutError",
    "Tenant",
    "User",
    "apply_tenant_rls",
]

# Called with the id of a document after its change is committed.
DocumentListener = Callable[[str], None]

# Session setting used by the RLS policies. Empty string == no rows (fail closed).
TENANT_SETTING = "app.current_tenant"
_LEGAL_DOCUMENT_PKEY = "legal_document_pkey"
# Seconds a caller waits for a free pool connection before the pool raises.
POOL_TIMEOUT_SECONDS = 30
# First key of the two-int advisory lock on a source URL. It must differ from
# MIGRATION_LOCK_KEY (migrations/env.py) so a URL lock never meets the migration lock.
URL_LOCK_NAMESPACE = 0x75726C6B
# Unique index of data.models.LegalDocument: one row per tenant and normalized URL (by its MD5).
SOURCE_URL_INDEX = "uq_legal_document_source_url_norm_tenant"
# Tries of a save by source URL. A second try finds the row that won the first one;
# a third covers a delete in between.
UPSERT_ATTEMPTS = 3


class StoreDocumentNotFoundError(KeyError):
    """No ``legal_document`` row the caller can write has the given id.

    A ``KeyError`` (so a ``LookupError``) with a plain ``str``, no quotes.
    """

    def __str__(self) -> str:
        return str(self.args[0]) if self.args else ""


class StoreDocumentSourceError(Exception):
    """A web page must not replace a document that a legal source saved."""


class StoreDocumentRejectedError(Exception):
    """The document source URL was rejected by an admin; nothing was written.

    The message holds the document id, never the URL.
    """


class StoreDocumentDuplicateError(Exception):
    """Another row of the same tenant has this source URL; nothing was written.

    The message holds the document id, never the URL.
    """


class StoreDocumentTextChangedError(Exception):
    """The stored text is not the text that the admin read; nothing was written.

    The message holds the document id only.
    """


class StoreQueryTimedOutError(Exception):
    """A query was canceled by ``statement_timeout`` (SQLSTATE 57014).

    Distinct from :class:`StoreDocumentNotFoundError` (not a missing-key
    condition) and from a throttle rejection, which never reaches the store.
    """


# Admin review of a document of any tenant. The functions write the audit row (migration
# ``c9d4b72e15a8``; ``approve_document`` is from ``a9c3e7d15f62``).
_APPROVE_SQL = text("SELECT public.approve_document(:id, :area, :actor, :hash)")
_REJECT_SQL = text("SELECT public.reject_document(:id, :actor)")

# SQLSTATE for a server-side query cancellation (statement_timeout).
_QUERY_CANCELED_SQLSTATE = "57014"


def _sqlstate(error: SQLAlchemyError) -> str | None:
    """Return the driver's SQLSTATE/pgcode for *error*, or ``None`` if absent."""
    orig = getattr(error, "orig", None)
    code = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    return code if isinstance(code, str) else None


def _rejected(document_id: str) -> StoreDocumentRejectedError:
    return StoreDocumentRejectedError(f"Document source is rejected: {document_id}")


def _not_found(document_id: str) -> StoreDocumentNotFoundError:
    return StoreDocumentNotFoundError(f"Document not found: {document_id}")


def _resolve_tenant(tenant_id: str | None) -> str | None:
    """Caller tenant: the argument, else the context; ``""`` counts as ``None``."""
    return tenant_id or get_current_tenant() or None


def _require_writable(
    row: LegalDocument | None, document_id: str, tenant: str | None
) -> LegalDocument:
    """Return *row* when *tenant* owns it (``NULL == NULL``); else raise not found."""
    if row is None or row.tenant_id != tenant:
        raise _not_found(document_id)
    return row


def _readable_by(tenant: str | None) -> ColumnElement[bool]:
    """Read predicate: own and shared rows for a tenant, only shared rows for none."""
    if tenant is None:
        return LegalDocument.tenant_id.is_(None)
    return or_(LegalDocument.tenant_id == tenant, LegalDocument.tenant_id.is_(None))


def _owned_by(tenant: str | None) -> ColumnElement[bool]:
    """Write predicate: the row tenant is *tenant* (``NULL`` equals ``NULL``)."""
    return LegalDocument.tenant_id.is_not_distinct_from(tenant)


def _owned_row_for_update(document_id: str, tenant: str | None) -> Select[LegalDocument]:
    """``SELECT ... FOR UPDATE`` of *document_id* only when *tenant* owns it (NULL-safe)."""
    return (
        select(LegalDocument)
        .where(LegalDocument.id == document_id, _owned_by(tenant))
        .with_for_update()
    )


def _constraint(error: IntegrityError) -> str | None:
    """Name of the violated constraint or index, if the driver gives it."""
    return getattr(getattr(error.orig, "diag", None), "constraint_name", None)


@contextmanager
def _write_errors(session: Session, document_id: str) -> Iterator[None]:
    """Map two failures of a flush or commit to store errors, after a rollback.

    A ``StaleDataError`` means that the row is gone. A second row for one source URL gives
    :class:`StoreDocumentDuplicateError`; its cause is dropped, because it holds the URL. A
    duplicate id on insert means that the row exists. When row level security hides it from
    the caller, it is not found. When the caller owns it, a concurrent insert won, and the
    ``IntegrityError`` goes on.
    """
    try:
        yield
    except StaleDataError as exc:
        session.rollback()
        raise _not_found(document_id) from exc
    except IntegrityError as exc:
        session.rollback()
        constraint = _constraint(exc)
        if constraint == SOURCE_URL_INDEX:
            raise StoreDocumentDuplicateError(
                f"Another document has this source URL: {document_id}"
            ) from None
        if constraint != _LEGAL_DOCUMENT_PKEY:
            raise
        own = exists().where(LegalDocument.id == document_id, _owned_by(get_current_tenant()))
        if session.execute(select(own)).scalar():
            raise
        raise _not_found(document_id) from None


def _commit(session: Session, document_id: str) -> None:
    """Commit (which flushes), with the errors of :func:`_write_errors`."""
    with _write_errors(session, document_id):
        session.commit()


def _check_url_length(document: dict[str, Any]) -> None:
    """Raise ``ValueError`` for a payload URL that the column cannot hold; never names the URL."""
    url = document.get("source_url")
    if isinstance(url, str) and len(url) > MAX_SOURCE_URL_CHARS:
        raise ValueError(f"source_url is longer than {MAX_SOURCE_URL_CHARS} characters")


def _has_url(norm: str) -> ColumnElement[bool]:
    """Match a normalized URL: the hash finds the row in ``SOURCE_URL_INDEX``.

    The URL itself is compared too, because two URLs can have one MD5.
    """
    return and_(
        func.md5(LegalDocument.source_url_norm) == func.md5(norm),
        LegalDocument.source_url_norm == norm,
    )


def _unchanged_id_stmt(norm: str, tenant: str | None, digest: str) -> Select[str]:
    """Id of the row *tenant* owns for a normalized URL, only when its text has this hash."""
    return select(LegalDocument.id).where(
        _has_url(norm),
        _owned_by(tenant),
        LegalDocument.content_hash == digest,
    )


def _owned_row_by_url(norm: str, tenant: str | None) -> Select[LegalDocument]:
    """``SELECT ... FOR UPDATE`` of the row *tenant* owns for a normalized URL (NULL-safe)."""
    return select(LegalDocument).where(_has_url(norm), _owned_by(tenant)).with_for_update()


def _new_document(doc_id: str, document: dict[str, Any], tenant: str | None) -> LegalDocument:
    """Build an insert row; ``status``, ``area`` and payload ``tenant_id`` are not read."""
    return LegalDocument(
        id=doc_id,
        title=document["title"],
        content=document["content"],
        source=document["source"],
        source_url=document["source_url"],
        last_updated=_parse_dt(document.get("last_updated"), default=datetime.now(UTC)),
        metadata_=document.get("metadata"),
        is_processed=bool(document.get("is_processed", False)),
        tenant_id=tenant,
        status=DocumentStatus.NEEDS_REVIEW.value,
        doc_type=_facet_text(document.get("doc_type")),
        jurisdiction=_facet_text(document.get("jurisdiction")),
    )


def _keep_processed(row: LegalDocument, document: dict[str, Any], old_content: str) -> None:
    """Mark *row* as pending when its text changed, unless the payload sets the flag itself."""
    if row.content != old_content and "is_processed" not in document:
        row.is_processed = False


def _review_again(row: LegalDocument, old_content: str) -> None:
    """Send *row* back to ``needs_review`` when its text changed: an approval is for one text."""
    if row.content != old_content and content_hash(row.content) != content_hash(old_content):
        row.status = DocumentStatus.NEEDS_REVIEW.value


def _changes_text(document: dict[str, Any]) -> bool:
    """Whether a payload can change the text that ``search_vector`` indexes."""
    return "title" in document or "content" in document


def _set_search_vector(row: LegalDocument, terms: tuple[str, str] | None) -> None:
    """Set the vector from *terms*, else from the merged values of *row*."""
    row.search_vector = search_vector(*(terms or terms_of(row.title, row.content)))


# ---------------------------------------------------------------------------
# RLS helpers
# ---------------------------------------------------------------------------


def apply_tenant_rls(engine) -> None:
    """Register a transaction hook that scopes every query to the current tenant.

    On each transaction begin the hook copies the current ``tenant_id`` from the
    ``core.security.tenant`` contextvar into the transaction-local
    ``app.current_tenant`` setting, which the RLS policies inspect. Call this on
    every engine that must honor tenant isolation (including test engines).
    """
    event.listen(engine, "begin", _set_tenant_setting)


def _set_tenant_setting(conn) -> None:
    tenant_id = get_current_tenant()
    conn.execute(
        text("SELECT set_config(:key, :value, true)"),
        {"key": TENANT_SETTING, "value": tenant_id or ""},
    )


def _warn_dropped(operation: str, keys: list[str]) -> None:
    """Log one warning naming the operation and dropped keys; no values, no document id."""
    if keys:
        _log.warning("%s ignored keys: %r", operation, keys)


# ---------------------------------------------------------------------------
# Data store class
# ---------------------------------------------------------------------------


def _url_lock_key(norm: str) -> int:
    """First 4 bytes of sha256(*norm*) as a signed int32; a collision only adds a wait."""
    return int.from_bytes(hashlib.sha256(norm.encode()).digest()[:4], "big", signed=True)


def _lock_url(session: Session, norm: str) -> None:
    """Take the transaction-scoped advisory lock for a normalised URL (never session-level)."""
    session.execute(
        text("SELECT pg_advisory_xact_lock(:ns, :key)"),
        {"ns": URL_LOCK_NAMESPACE, "key": _url_lock_key(norm)},
    )


def _lock_url_and_check(session: Session, document_id: str, source_url: str) -> None:
    """Take the URL lock, then raise when that URL is rejected.

    Call it after the row lock, before the write (one order, so no deadlock). A value that
    is not a string is left to the database NOT NULL check, as before the lock existed.
    """
    if not isinstance(source_url, str):
        return
    norm = normalize_source_url(source_url)
    _lock_url(session, norm)
    if session.execute(_rejected_by_norm_stmt(norm)).scalar():
        raise _rejected(document_id)


def _rejected_by_norm_stmt(norm: str) -> Select[Any]:
    """Equality query behind ``is_rejected``; it uses ``ix_rejected_document_source_url_norm``."""
    return select(exists().where(RejectedDocument.source_url_norm == norm))


def _list_predicates(
    query: str,
    source: str | None,
    status: str | None,
    tenant: str | None,
    area: str | None = None,
    updated_from: datetime | None = None,
    updated_before: datetime | None = None,
) -> list[ColumnElement[bool]]:
    """Filters shared by the list row query and the count query."""
    preds: list[ColumnElement[bool]] = [_readable_by(tenant)]
    q = query.strip()
    if q:
        preds.append(
            LegalDocument.title.icontains(q, autoescape=True)
            | LegalDocument.content.icontains(q, autoescape=True)
        )
    if source is not None:
        preds.append(LegalDocument.source == source)
    if status is not None:
        preds.append(LegalDocument.status == status)
    if area is not None:
        preds.append(LegalDocument.area == area)
    dates = DocumentFilters(updated_from=updated_from, updated_before=updated_before)
    return preds + filter_predicates(dates)


def _list_rows_stmt(
    preds: list[ColumnElement[bool]], offset: int, limit: int
) -> Select[str, str, str, str, datetime, str | None, int]:
    """Page of list rows plus a ``count(*) OVER()`` window total; never ``content``.

    One scan supplies both the page and the total in the common case (a valid
    offset). When the offset lands past the end of the result set, this
    returns zero rows and no usable total; :meth:`PostgreSQLStore.list_documents`
    then falls back to :func:`_list_count_stmt` to recover it.
    """
    return (
        select(
            LegalDocument.id,
            LegalDocument.title,
            LegalDocument.source,
            LegalDocument.status,
            LegalDocument.last_updated,
            LegalDocument.tenant_id,
            func.count().over().label("total"),
        )
        .where(*preds)
        .order_by(LegalDocument.last_updated.desc(), LegalDocument.id.desc())
        .offset(offset)
        .limit(limit)
    )


def _list_count_stmt(preds: list[ColumnElement[bool]]) -> Select[Any]:
    """Count-only fallback used when the merged rows-plus-count statement returns no rows."""
    return select(func.count()).select_from(LegalDocument).where(*preds)


def _search_stmt(
    groups: list[tuple[str, ...]],
    tenant: str | None,
    limit: int,
    filters: DocumentFilters | None = None,
) -> Select[LegalDocument]:
    """Readable rows that match *groups*, best rank first, then newest, then ``id``."""
    query = ts_query(groups)
    # Flag 1 divides the rank by the document length.
    rank = func.ts_rank(LegalDocument.search_vector, query, literal_column("1"))
    return (
        select(LegalDocument)
        .where(
            matches(LegalDocument.id, query),
            _readable_by(tenant),
            *filter_predicates(filters),
        )
        .order_by(rank.desc(), LegalDocument.last_updated.desc(), LegalDocument.id)
        .limit(limit)
    )


def _set_statement_timeout(session: Session, timeout_ms: int) -> None:
    """Transaction-scoped ``statement_timeout`` via ``set_config`` (bound parameter).

    Mirrors :func:`_set_tenant_setting`: ``set_config(..., true)`` is local to the
    current transaction, so the timeout never leaks to a later query on a pooled
    connection. The value is always bound, never formatted into the SQL text.
    """
    session.execute(
        text("SELECT set_config('statement_timeout', :value, true)"),
        {"value": f"{timeout_ms}ms"},
    )


def _listeners(
    value: DocumentListener | Sequence[DocumentListener] | None,
) -> tuple[DocumentListener, ...]:
    if value is None:
        return ()
    return (value,) if callable(value) else tuple(value)


class PostgreSQLStore(UserStoreMixin):
    """Direct PostgreSQL data store (ADR-0014, replaces the old plugin).

    Supports:
    - Legal-document CRUD (issue #9)
    - User/tenant management (issue #52, ADR-0013)
    - PostgreSQL row-level security (ADR-0003)
    """

    def __init__(
        self,
        on_document_deleted: DocumentListener | Sequence[DocumentListener] | None = None,
        *,
        on_document_approved: DocumentListener | Sequence[DocumentListener] | None = None,
        pool: PoolConfig | None = None,
        version_repository: VersionRepository | None = None,
    ) -> None:
        self._engine = None
        self._initialized = False
        # Each is called once with the document id: the first ones after a reject or a delete
        # commits, the others after an approval. An error of one listener is logged, not
        # re-raised, and the next one still runs.
        self._on_document_deleted = _listeners(on_document_deleted)
        self._on_document_approved = _listeners(on_document_approved)
        # None means the app pool, read from the settings in initialize().
        self._pool = pool
        # Where a save by source URL stores each text. None records no version.
        self._version_repository = version_repository

    # --- lifecycle ----------------------------------------------------------

    def initialize(self) -> None:
        """Connect and check the Alembic head; raise SchemaNotAtHeadError if not at head.

        A bad app pool setting raises ``ValueError`` before any engine exists.
        """
        if self._initialized:
            return
        settings = get_settings()
        cfg = self._pool or settings.app_pool_config()
        engine = create_engine(
            settings.postgres_url,
            future=True,
            pool_size=cfg.size,
            max_overflow=cfg.max_overflow,
            pool_pre_ping=True,
            pool_timeout=POOL_TIMEOUT_SECONDS,
        )
        try:
            _check_schema_head(engine)
        except Exception:
            engine.dispose()
            raise
        apply_tenant_rls(engine)
        self._engine = engine
        self._initialized = True

    def close(self) -> None:
        """Release the engine's connection pool."""
        if self._engine is None:
            return
        self._engine.dispose()
        self._engine = None
        self._initialized = False

    def _ensure_initialized(self) -> None:
        if not self._initialized:
            self.initialize()

    def procedure_repository(self) -> ProcedureRepository:
        """Return a procedure repository on this store's engine.

        Raises what ``initialize`` raises (``SchemaNotAtHeadError``, ``ValueError``,
        ``SQLAlchemyError``). Not cached: after ``close()`` a new call uses the new engine.
        """
        self._ensure_initialized()
        if self._engine is None:
            raise RuntimeError("PostgreSQLStore engine is not initialized")
        return PostgresProcedureRepository(self._engine)

    def answer_store(self) -> PostgresAnswerStore:
        """Return an answer store on this store's engine.

        Raises what ``initialize`` raises (``SchemaNotAtHeadError``, ``ValueError``,
        ``SQLAlchemyError``). Not cached: after ``close()`` a new call uses the new engine.
        """
        from plugins.relational_db.answers import (
            PostgresAnswerStore,
        )  # local import: answers.py imports this module

        self._ensure_initialized()
        if self._engine is None:
            raise RuntimeError("PostgreSQLStore engine is not initialized")
        return PostgresAnswerStore(self._engine)

    def version_store(self) -> PostgresVersionStore:
        """Return the version reader on this store's engine (not cached, like ``answer_store``).

        Raises ``RuntimeError`` when the store was built without a version repository.
        """
        from plugins.relational_db.document_versions import (
            PostgresVersionStore,
        )  # local import: document_versions.py imports this module

        if self._version_repository is None:
            raise RuntimeError("PostgreSQLStore has no version repository")
        self._ensure_initialized()
        if self._engine is None:
            raise RuntimeError("PostgreSQLStore engine is not initialized")
        return PostgresVersionStore(self._engine, self._version_repository)

    def progress_store(self) -> PostgresProgressStore:
        """Return a progress store on this store's engine (not cached, like ``answer_store``)."""
        from plugins.relational_db.progress import (
            PostgresProgressStore,
        )  # local import: progress.py imports this module

        self._ensure_initialized()
        if self._engine is None:
            raise RuntimeError("PostgreSQLStore engine is not initialized")
        return PostgresProgressStore(self._engine)

    def law_link_reader(self) -> PostgresLawLinkReader:
        """Return a related-laws reader on this store's engine (not cached)."""
        from plugins.relational_db.document_links import (
            PostgresLawLinkReader,
        )  # local import, like the other readers

        self._ensure_initialized()
        if self._engine is None:
            raise RuntimeError("PostgreSQLStore engine is not initialized")
        return PostgresLawLinkReader(self._engine)

    def failed_task_store(self) -> PostgresFailedTaskStore:
        """Return a failed-task store on this store's engine (not cached, like ``answer_store``)."""
        from plugins.relational_db.failed_tasks import (
            PostgresFailedTaskStore,
        )  # local import: failed_tasks.py imports this module

        self._ensure_initialized()
        if self._engine is None:
            raise RuntimeError("PostgreSQLStore engine is not initialized")
        return PostgresFailedTaskStore(self._engine)

    def chunk_store(self) -> PostgresChunkStore:
        """Return a chunk store on this store's engine (not cached, like ``answer_store``)."""
        self._ensure_initialized()
        if self._engine is None:
            raise RuntimeError("PostgreSQLStore engine is not initialized")
        return PostgresChunkStore(self._engine)

    def search_reader(self) -> PostgresSearchReader:
        """Return the PostgreSQL side of the hybrid search on this store's engine."""
        from plugins.relational_db.search_reader import (
            PostgresSearchReader,
        )  # local import: search_reader.py imports this module

        self._ensure_initialized()
        if self._engine is None:
            raise RuntimeError("PostgreSQLStore engine is not initialized")
        timeout_ms = get_settings().documents_search_statement_timeout_ms
        return PostgresSearchReader(self._engine, timeout_ms)

    def law_version_store(self) -> PostgresLawVersionStore:
        """Return the store of article versions on this store's engine."""
        from plugins.relational_db.law_versions import (
            PostgresLawVersionStore,
        )  # local import: law_versions.py imports this module

        self._ensure_initialized()
        if self._engine is None:
            raise RuntimeError("PostgreSQLStore engine is not initialized")
        return PostgresLawVersionStore(self._engine)

    # --- documents (issue #9) -----------------------------------------------

    def save_document(self, document: dict[str, Any], tenant_id: str | None = None) -> str:
        """Insert or update a document row; returns its id.

        The caller tenant is the ``tenant_id`` argument, else the context
        tenant (``""`` counts as not given); a payload ``tenant_id`` never
        picks it. If *document* has no ``id``, a new one is generated and
        written back into the dict. A new row gets the caller tenant and
        ``needs_review``. An existing row is updated only when the caller
        tenant owns it (a shared row only with no tenant); it keeps its
        ``area``, ``tenant_id`` and ``id``, and its ``status`` unless the text changes
        (``core.content_hash``): then it goes back to ``needs_review``. Otherwise
        :class:`StoreDocumentNotFoundError` is raised, nothing is written and
        *document* is not changed. Lock order: row lock, then the advisory lock on
        the normalised source URL (payload URL if present, else the stored one),
        then the rejected check, then the write. A rejected URL raises
        :class:`StoreDocumentRejectedError`; nothing is written and ``id`` is not
        written back. A URL that another row of the same tenant has raises
        :class:`StoreDocumentDuplicateError`; use :meth:`upsert_document_by_source_url`
        to write by URL. A URL of more than ``MAX_SOURCE_URL_CHARS`` raises ``ValueError``
        before any database access. Dropped key names (never values) are logged as one warning.
        Guard limit: a caller with no tenant can write every shared row; caller RBAC
        (``admin``) is the only guard. Row level security allows this too.
        """
        _check_url_length(document)
        self._ensure_initialized()
        tenant = _resolve_tenant(tenant_id)
        doc_id = document.get("id") or str(uuid.uuid4())
        # A full payload is analysed before any lock is taken.
        terms = payload_terms(document)
        with tenant_context(tenant), Session(self._engine) as session:
            row = session.get(LegalDocument, doc_id, with_for_update=True)
            if row is None:
                new_row = _new_document(doc_id, document, tenant)
                _lock_url_and_check(session, doc_id, document["source_url"])
                _set_search_vector(new_row, terms)
                session.add(new_row)
                dropped = sorted(k for k in ("area", "status", "tenant_id") if k in document)
            else:
                writable = _require_writable(row, doc_id, tenant)
                _lock_url_and_check(session, doc_id, document.get("source_url", row.source_url))
                old_content = writable.content
                dropped = _apply_update(writable, document)
                _keep_processed(writable, document, old_content)
                _review_again(writable, old_content)
                if _changes_text(document):
                    _set_search_vector(writable, terms)
            _commit(session, doc_id)
        document["id"] = doc_id
        _warn_dropped("save_document", dropped)
        return doc_id

    def upsert_document_by_source_url(
        self, document: dict[str, Any], tenant_id: str | None = None
    ) -> SavedDocument:
        """Write the one row that the caller tenant has for ``document["source_url"]``.

        The tenant is resolved as in :meth:`save_document`, and URLs are compared in
        their normalized form. No row: insert one (``needs_review``). A row with the same
        text (``core.content_hash``): write nothing, also when another field differs. A
        row with another text: update it and keep its id. It goes back to
        ``needs_review``, because an approval was for the old text. A row of another
        tenant, or a shared row when the caller has a tenant, is not touched.
        A payload ``id``, ``status`` or ``tenant_id`` is not used.

        With a version repository, each new text becomes a version in the same transaction.
        If the stored text has no version yet, it is recorded first.

        Lock order as in :meth:`save_document`. Raises :class:`StoreDocumentRejectedError`
        for a rejected URL, ``ValueError`` for an empty or too long one and
        ``VersionStoreError`` when the repository fails; nothing is written to the database then.
        """
        _check_url_length(document)
        self._ensure_initialized()
        tenant = _resolve_tenant(tenant_id)
        norm = normalize_source_url(document["source_url"])
        if not norm:
            raise ValueError("source_url is empty")
        digest = content_hash(document["content"])
        with tenant_context(tenant), Session(self._engine) as session:
            same_id = session.execute(_unchanged_id_stmt(norm, tenant, digest)).scalar_one_or_none()
        if same_id is not None:
            return SavedDocument(same_id, SaveOutcome.UNCHANGED)
        # The payload is analysed before any lock is taken.
        terms = terms_of(document["title"], document["content"])
        for _ in range(UPSERT_ATTEMPTS - 1):
            try:
                return self._upsert_once(document, norm, tenant, digest, terms)
            except StoreDocumentDuplicateError:
                continue  # another writer inserted the row first: update that row
        return self._upsert_once(document, norm, tenant, digest, terms)

    def _upsert_once(
        self,
        document: dict[str, Any],
        norm: str,
        tenant: str | None,
        digest: str,
        terms: tuple[str, str],
    ) -> SavedDocument:
        with tenant_context(tenant), Session(self._engine) as session:
            row = session.execute(_owned_row_by_url(norm, tenant)).scalar_one_or_none()
            doc_id = str(uuid.uuid4()) if row is None else row.id
            _lock_url_and_check(session, doc_id, document["source_url"])
            texts: list[tuple[str, datetime]] = []
            if row is None:
                outcome = SaveOutcome.NEW
                row = _new_document(doc_id, document, tenant)
                session.add(row)
            elif row.content_hash == digest:
                # Another writer saved this text after the check without a lock.
                return SavedDocument(doc_id, SaveOutcome.UNCHANGED)
            elif document["source"] == WEB_SOURCE and row.source != WEB_SOURCE:
                raise StoreDocumentSourceError("the URL belongs to a document of another source")
            else:
                outcome = SaveOutcome.UPDATED
                texts.append((row.content, row.last_updated))
                row.status = DocumentStatus.NEEDS_REVIEW.value
                old_content = row.content
                _apply_update(row, document)
                _keep_processed(row, document, old_content)
            _set_search_vector(row, terms)
            if self._version_repository is not None:
                texts.append((row.content, row.last_updated))
                self._record_versions(session, self._version_repository, doc_id, texts)
            _commit(session, doc_id)
        return SavedDocument(doc_id, outcome)

    @staticmethod
    def _record_versions(
        session: Session,
        repository: VersionRepository,
        document_id: str,
        texts: list[tuple[str, datetime]],
    ) -> None:
        from plugins.relational_db.document_versions import (
            record_versions,
        )  # local import: document_versions.py imports this module

        # The document row first: a lost race then ends here, before any Git work.
        with _write_errors(session, document_id):
            session.flush()
        record_versions(session, repository, document_id, texts)

    def get_document(self, document_id: str, tenant_id: str | None = None) -> dict[str, Any] | None:
        """Return a row the caller tenant can read as a dict; ``None`` if missing or foreign.

        Tenant as in :meth:`save_document`: own and shared rows, or shared only with no tenant.
        """
        self._ensure_initialized()
        tenant = _resolve_tenant(tenant_id)
        stmt = select(LegalDocument).where(LegalDocument.id == document_id, _readable_by(tenant))
        with tenant_context(tenant), Session(self._engine) as session:
            row = session.execute(stmt).scalar_one_or_none()
            return _doc_to_dict(row) if row is not None else None

    def search_documents(
        self,
        query: str,
        *,
        limit: int = 10,
        tenant_id: str | None = None,
        filters: DocumentFilters | None = None,
    ) -> list[dict[str, Any]]:
        """Full-text search over title and content by Polish base forms, best match first.

        A document matches when it holds a base form of every word of *query*; a
        query with no words returns ``[]`` without a database call. Only rows the
        caller can read (see :meth:`get_document`), filtered before *limit*;
        *filters* are joined with AND and also apply before it. A server-side
        cancellation (SQLSTATE 57014) raises :class:`StoreQueryTimedOutError`.
        """
        groups = query_groups(query)
        if not groups:
            return []
        self._ensure_initialized()
        tenant = _resolve_tenant(tenant_id)
        stmt = _search_stmt(groups, tenant, limit, filters)
        timeout_ms = get_settings().documents_search_statement_timeout_ms
        try:
            with tenant_context(tenant), Session(self._engine) as session, session.begin():
                _set_statement_timeout(session, timeout_ms)
                rows = session.execute(stmt).scalars().all()
                return [_doc_to_dict(r) for r in rows]
        except SQLAlchemyError as exc:
            if _sqlstate(exc) == _QUERY_CANCELED_SQLSTATE:
                raise StoreQueryTimedOutError("documents search query canceled") from None
            raise

    def facet_counts(
        self,
        query: str = "",
        *,
        filters: DocumentFilters | None = None,
        tenant_id: str | None = None,
    ) -> list[FacetCount]:
        """Number of readable documents for each ``area``, ``jurisdiction`` and ``doc_type``.

        Counts the rows that :meth:`search_documents` matches for the same *query* and
        *filters*, without its limit. A blank *query* counts all readable rows; a query
        with no words counts none. A row with no value in a facet is not in that facet.
        Order: the facets as named above, then the highest count, then the value; at most
        ``MAX_FACET_COUNTS`` items. No match gives ``[]``. A server-side cancellation
        (SQLSTATE 57014) raises :class:`StoreQueryTimedOutError`.
        """
        groups = query_groups(query)
        if query.strip() and not groups:
            return []
        self._ensure_initialized()
        tenant = _resolve_tenant(tenant_id)
        preds = [_readable_by(tenant), *filter_predicates(filters)]
        if groups:
            preds.append(matches(LegalDocument.id, ts_query(groups)))
        timeout_ms = get_settings().documents_search_statement_timeout_ms
        try:
            with tenant_context(tenant), Session(self._engine) as session, session.begin():
                _set_statement_timeout(session, timeout_ms)
                rows = session.execute(facet_counts_stmt(preds)).all()
        except SQLAlchemyError as exc:
            if _sqlstate(exc) == _QUERY_CANCELED_SQLSTATE:
                raise StoreQueryTimedOutError("documents facet query canceled") from None
            raise
        return [FacetCount(r.field, r.value, r.documents) for r in rows]

    def list_documents(
        self,
        *,
        query: str = "",
        source: str | None = None,
        status: str | None = None,
        area: str | None = None,
        updated_from: datetime | None = None,
        updated_before: datetime | None = None,
        offset: int = 0,
        limit: int = 20,
        tenant_id: str | None = None,
    ) -> DocumentPage:
        """One page of readable rows (own and shared), newest first, with the total.

        Rows and total come from one statement with a ``count(*) OVER()`` column
        (one scan) for a valid offset; an offset past the end of the result set
        falls back to a second, count-only query to recover the total. Both run
        inside one ``SET LOCAL statement_timeout`` transaction, so the timeout
        never leaks to another query on the pooled connection. A server-side
        cancellation (SQLSTATE 57014) raises :class:`StoreQueryTimedOutError`.
        """
        check_list_args(query, source, status, offset, limit, area)
        self._ensure_initialized()
        tenant = _resolve_tenant(tenant_id)
        preds = _list_predicates(query, source, status, tenant, area, updated_from, updated_before)
        timeout_ms = get_settings().documents_search_statement_timeout_ms
        try:
            with tenant_context(tenant), Session(self._engine) as session, session.begin():
                _set_statement_timeout(session, timeout_ms)
                rows = session.execute(_list_rows_stmt(preds, offset, limit)).all()
                if rows:
                    total = rows[0].total
                else:
                    total = session.execute(_list_count_stmt(preds)).scalar_one()
        except SQLAlchemyError as exc:
            if _sqlstate(exc) == _QUERY_CANCELED_SQLSTATE:
                raise StoreQueryTimedOutError("documents list query canceled") from None
            raise
        summaries = tuple(
            DocumentSummary(
                id=r.id,
                title=r.title,
                source=r.source,
                status=r.status,
                last_updated=r.last_updated,
                shared=r.tenant_id is None,
            )
            for r in rows
        )
        return DocumentPage(rows=summaries, total=int(total))

    def list_document_sources(
        self, *, tenant_id: str | None = None, approved_only: bool = False
    ) -> list[str]:
        """Distinct sources of readable rows, sorted, at most ``MAX_SOURCES``.

        With *approved_only* (a reader who is not an admin), only approved rows count.
        """
        self._ensure_initialized()
        tenant = _resolve_tenant(tenant_id)
        stmt = list_sources_stmt(tenant, approved_only=approved_only)
        with tenant_context(tenant), Session(self._engine) as session:
            return list(session.execute(stmt).scalars().all())

    def get_recent_changes(
        self,
        *,
        since: str | None = None,
        limit: int = MAX_RECENT_CHANGES,
        tenant_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Rows the caller tenant can read (see :meth:`get_document`), newest first.

        At most *limit* rows; a *limit* outside 1..``MAX_RECENT_CHANGES`` raises ``ValueError``.
        """
        if not 1 <= limit <= MAX_RECENT_CHANGES:
            raise ValueError(f"limit must be 1 to {MAX_RECENT_CHANGES}")
        self._ensure_initialized()
        tenant = _resolve_tenant(tenant_id)
        stmt = (
            select(LegalDocument)
            .where(_readable_by(tenant))
            .order_by(LegalDocument.last_updated.desc())
            .limit(limit)
        )
        if since:
            stmt = stmt.where(LegalDocument.last_updated > _parse_dt(since))
        with tenant_context(tenant), Session(self._engine) as session:
            rows = session.execute(stmt).scalars().all()
            return [_doc_to_dict(r) for r in rows]

    def delete_document(self, document_id: str, tenant_id: str | None = None) -> None:
        """Delete a row the caller tenant owns (write rule) in one ``DELETE`` statement.

        A missing, foreign or (for a tenant) shared id deletes nothing, with no
        error. The ``on_document_deleted`` listeners run after the commit, only when a
        row was deleted.
        Guard limit: a caller with no tenant can delete every shared row; caller RBAC
        (``admin``) is the only guard. Row level security allows this too.
        """
        self._ensure_initialized()
        tenant = _resolve_tenant(tenant_id)
        stmt = (
            delete(LegalDocument)
            .where(LegalDocument.id == document_id, _owned_by(tenant))
            .returning(LegalDocument.id)
            .execution_options(synchronize_session=False)
        )
        with tenant_context(tenant), Session(self._engine) as session:
            deleted = session.execute(stmt).scalar_one_or_none()
            session.commit()
        if deleted is not None:
            self._notify("on_document_deleted", self._on_document_deleted, document_id)

    def update_document(
        self, document_id: str, document: dict[str, Any], tenant_id: str | None = None
    ) -> None:
        """Merge editable ``document`` fields into a row the caller tenant owns.

        The caller tenant is resolved as in :meth:`save_document`. Raises
        :class:`StoreDocumentNotFoundError` (a ``KeyError``) with the same text
        for a missing row and a row of another tenant; nothing is written.
        A changed text (``core.content_hash``) sends the row back to ``needs_review``.
        ``status``, ``area``, ``tenant_id`` and unknown keys are dropped; their names
        (never values) are logged as one warning. Guard limit: a caller with no
        tenant can write every shared row; caller RBAC is the only guard.
        Only a row the caller owns is locked, so a foreign update never waits
        on the owner's lock. The effective ``source_url`` (the payload value, else the stored one)
        is checked after the row lock and the advisory lock on its normalised form. A rejected URL
        raises :class:`StoreDocumentRejectedError` and nothing is written. A same-URL row
        that was saved before the reject therefore cannot be updated. A new URL that another
        row of the tenant has raises :class:`StoreDocumentDuplicateError`. A too long URL
        raises ``ValueError``, as in :meth:`save_document`.
        """
        _check_url_length(document)
        self._ensure_initialized()
        tenant = _resolve_tenant(tenant_id)
        terms = payload_terms(document)
        with tenant_context(tenant), Session(self._engine) as session:
            row = session.execute(_owned_row_for_update(document_id, tenant)).scalar_one_or_none()
            if row is None:
                raise _not_found(document_id)
            _lock_url_and_check(session, document_id, document.get("source_url", row.source_url))
            old_content = row.content
            dropped = _apply_update(row, document)
            _keep_processed(row, document, old_content)
            _review_again(row, old_content)
            if _changes_text(document):
                _set_search_vector(row, terms)
            _commit(session, document_id)
        _warn_dropped("update_document", dropped)

    # --- reject --------------------------------------------------------------

    def reject(self, document_id: str) -> None:
        """Delete a document and record the reject with the principal email as actor.

        Raises ``PrincipalRequiredError`` before any database access when no principal is
        set, the principal is not an admin, or its email is blank. ``reject_document`` deletes
        the row and writes ``document_review_audit``. The insert in ``rejected_document`` is
        in the same transaction, so only one concurrent reject wins. That row
        keeps the raw ``source_url`` and the normalized ``source_url_norm``. The hook runs
        once after the commit. An unknown id raises :class:`StoreDocumentNotFoundError`; then
        nothing is written and the hook does not run. After the DELETE it takes the advisory
        lock on the normalised URL, before the audit insert. Review state is global
        (no tenant check).
        """
        principal = require_admin_principal()
        self._ensure_initialized()
        params = {"id": document_id, "actor": principal.email}
        with Session(self._engine) as session, session.begin():
            source_url = session.execute(_REJECT_SQL, params).scalar_one_or_none()
            if source_url is None:
                raise StoreDocumentNotFoundError(f"Document not found: {document_id}")
            _lock_url(session, normalize_source_url(source_url))
            session.add(
                RejectedDocument(
                    document_id=document_id,
                    source_url=source_url,
                    source_url_norm=normalize_source_url(source_url),
                    admin=principal.email,
                    rejected_at=datetime.now(UTC),
                )
            )
        self._notify("on_document_deleted", self._on_document_deleted, document_id)

    def approve(self, document_id: str, area: str | None = None, *, expected_hash: str) -> None:
        """Set a ``needs_review`` document to ``approved`` and set its *area* (admin only, global).

        *expected_hash* is ``core.content_hash.text_digest`` of the text that the admin read.
        If the stored text is another one, also for an approved row, nothing is written and
        :class:`StoreDocumentTextChangedError` is raised. The database compares under the row
        lock, so a concurrent fetch cannot get its text approved.
        *area* is a ``LegalArea`` value; ``None`` leaves the area empty. Another value raises
        ``ValueError`` before any database access.
        Raises ``PrincipalRequiredError`` before any database access when no principal is
        set, the principal is not an admin, or its email is blank. A row that is already
        approved with this text is a silent no-op, so it also keeps its area. An unknown id raises
        :class:`StoreDocumentNotFoundError`.
        ``last_updated`` is not touched. A real change writes one row in
        ``document_review_audit`` with the principal email, in the same transaction, logs the
        document id only and then calls the ``on_document_approved`` listeners.
        """
        principal = require_admin_principal()
        check_area(area)
        self._ensure_initialized()
        params = {
            "id": document_id,
            "area": area,
            "actor": principal.email,
            "hash": expected_hash,
        }
        with Session(self._engine) as session, session.begin():
            outcome = session.execute(_APPROVE_SQL, params).scalar_one()
        if outcome == "missing":
            raise _not_found(document_id)
        if outcome == "changed":
            raise StoreDocumentTextChangedError(f"Document text changed: {document_id}")
        if outcome == "approved":
            _log.info("document approved: %s", document_id)
            self._notify("on_document_approved", self._on_document_approved, document_id)

    @staticmethod
    def _notify(hook: str, listeners: tuple[DocumentListener, ...], document_id: str) -> None:
        """Call each listener; log and swallow its errors (the write is committed)."""
        for listener in listeners:
            try:
                listener(document_id)
            except Exception:
                _log.exception("%s hook failed for document %s", hook, document_id)

    def is_rejected(self, source_url: str) -> bool:
        """True when a rejected document has the same normalized URL as *source_url*.

        The input is normalized (``core.source_url``; a malformed URL never raises and
        is compared trimmed) and matched by one equality query on ``source_url_norm``.
        """
        self._ensure_initialized()
        norm = normalize_source_url(source_url)
        stmt = _rejected_by_norm_stmt(norm)
        with Session(self._engine) as session:
            return bool(session.execute(stmt).scalar())

"""Seed demo data: one regular user and a few shared documents.

Run after the stack is up (the init service creates the tenant and the admin from
``INIT_*``). The script finds that admin, then in the admin tenant it creates the demo
user ``DEMO_EMAIL`` with the password from ``DEMO_USER_PASSWORD``. The script prints no
password and stores none. It saves ``DEMO_DOCUMENTS`` as shared rows (no tenant) and
approves those marked approved. Every document has a fixed id, so a rerun updates the same
rows, keeps their status and creates nothing new. A rerun keeps the old password of the
demo user. If it is lost, an admin resets it on the Users page.

Usage: DEMO_SEED=1 python scripts/seed_demo.py (the seed-demo compose service sets it)
"""

import os
import sys
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from config.settings import get_settings
from core.content_hash import text_digest
from core.security import (
    ADMIN,
    USER,
    RequestPrincipal,
    principal_context,
    tenant_context,
)
from core.security.passwords import MAX_PASSWORD_BYTES, MIN_PASSWORD_CHARS
from plugins.relational_db.postgres import PostgreSQLStore, StoreDocumentRejectedError

# The seed runs only when this variable is "1". It stops an accidental run against a real
# environment: the script creates a user with a fixed public email.
ENABLE_VAR = "DEMO_SEED"
DEMO_EMAIL = "demo.user@example.com"
DEMO_NAME = "Demo User"
DEMO_SOURCE_PREFIX = "DEMO DATA - "
# Fixed namespace: the same slug always gives the same document id.
_NAMESPACE = uuid.UUID("6f1c2d0e-3b8a-4c57-9e41-5d2a7b9c1e30")
# A citation accepts a public http(s) address only. example.com is reserved for examples.
DEMO_URL_PREFIX = "https://example.com/demo/"
# The demo user password comes from this variable (set in the stack settings file).
CREDENTIAL_VAR = "DEMO_USER_PASSWORD"


@dataclass(frozen=True)
class DemoDocument:
    """One demo document. ``approved`` picks the final review status."""

    slug: str
    title: str
    content: str
    source: str
    source_url: str
    approved: bool


DEMO_DOCUMENTS: tuple[DemoDocument, ...] = (
    DemoDocument(
        "residence-card",
        "Temporary residence permit: who can apply",
        "A foreigner who plans to stay in Poland for more than three months can apply "
        "for a temporary residence permit. The application goes to the voivode of the "
        "place of stay, at least 45 days before the end of the legal stay.",
        DEMO_SOURCE_PREFIX + "Residence guide",
        DEMO_URL_PREFIX + "residence-permit",
        True,
    ),
    DemoDocument(
        "residence-registration",
        "Registering your address in Poland",
        "A resident registers a permanent or temporary address at the local office "
        "within 30 days of arrival. The office issues a confirmation of registration.",
        DEMO_SOURCE_PREFIX + "Residence guide",
        DEMO_URL_PREFIX + "residence-registration",
        True,
    ),
    DemoDocument(
        "pesel-number",
        "PESEL number: how to get one",
        "The PESEL number identifies a person in public registers. A resident applies "
        "at the local office with an identity document and proof of the address.",
        DEMO_SOURCE_PREFIX + "Civil registry guide",
        DEMO_URL_PREFIX + "pesel-number",
        True,
    ),
    DemoDocument(
        "pesel-trusted-profile",
        "PESEL and the trusted profile for online services",
        "With a PESEL number a person can confirm a trusted profile and use public "
        "online services. This draft needs a check of the confirmation steps.",
        DEMO_SOURCE_PREFIX + "Civil registry guide",
        DEMO_URL_PREFIX + "pesel-trusted-profile",
        False,
    ),
    DemoDocument(
        "child-benefit",
        "Child benefit: conditions and where to apply",
        "Parents and guardians can apply for the family benefit for a child under 18. "
        "The local social office takes the application. The income criterion applies.",
        DEMO_SOURCE_PREFIX + "Family law guide",
        DEMO_URL_PREFIX + "child-benefit",
        False,
    ),
    DemoDocument(
        "school-enrolment",
        "Enrolling a foreign child in a public school",
        "A child of a foreigner has the right to education on the same terms as a Polish "
        "child. The parent enrols the child at the school for the place of residence.",
        DEMO_SOURCE_PREFIX + "Family law guide",
        DEMO_URL_PREFIX + "school-enrolment",
        True,
    ),
    DemoDocument(
        "tax-id",
        "Tax identification number (NIP) for a resident",
        "A resident who earns income in Poland needs a tax identification number. The "
        "person submits the form to the tax office. This text waits for a legal check.",
        DEMO_SOURCE_PREFIX + "Tax guide",
        DEMO_URL_PREFIX + "tax-id",
        False,
    ),
    DemoDocument(
        "annual-tax-return",
        "Annual personal income tax return",
        "A taxpayer files the annual return for the previous year by 30 April. The "
        "return can be filed online with the trusted profile.",
        DEMO_SOURCE_PREFIX + "Tax guide",
        DEMO_URL_PREFIX + "annual-tax-return",
        False,
    ),
)


class SeedError(Exception):
    """The seed cannot run. The message holds no secret."""


class Store(Protocol):
    """Store calls that the seed uses."""

    def get_login_user(self, email: str) -> dict[str, Any] | None:
        """Return the login row for this email in any tenant, or None."""
        ...

    def create_user(
        self, *, email: str, password: str, role: str, tenant_id: str, name: str = ""
    ) -> dict[str, Any]:
        """Create a user and return it."""
        ...

    def save_document(self, document: dict[str, Any], tenant_id: str | None = None) -> str:
        """Insert or update a document and return its id.

        Raises StoreDocumentRejectedError when an admin rejected its source URL.
        """
        ...

    def approve(self, document_id: str, *, expected_hash: str) -> None:
        """Approve the text with this ``text_digest`` (admin principal needed)."""
        ...


def document_id(slug: str) -> str:
    """Return the fixed id of the demo document *slug*."""
    return str(uuid.uuid5(_NAMESPACE, slug))


def read_password(environ: Mapping[str, str]) -> str:
    """Return the demo user password from *environ* or raise ``SeedError``.

    The message names the variable and the rule, never the value.
    """
    password = environ.get(CREDENTIAL_VAR, "")
    if len(password) < MIN_PASSWORD_CHARS or len(password.encode()) > MAX_PASSWORD_BYTES:
        raise SeedError(
            f"set {CREDENTIAL_VAR}: {MIN_PASSWORD_CHARS} characters at least, "
            f"{MAX_PASSWORD_BYTES} bytes at most"
        )
    return password


def check_documents(documents: tuple[DemoDocument, ...] = DEMO_DOCUMENTS) -> None:
    """Raise ``SeedError`` unless the demo documents meet the demo rules."""
    slugs = [d.slug for d in documents]
    if len(set(slugs)) != len(slugs):
        raise SeedError("demo document slugs must be unique")
    if any(not d.source.startswith(DEMO_SOURCE_PREFIX) for d in documents):
        raise SeedError("every demo source must start with the demo marker")
    if sum(not d.approved for d in documents) < 3:
        raise SeedError("at least 3 demo documents must need review")
    if any(not d.source_url.startswith(DEMO_URL_PREFIX) for d in documents):
        raise SeedError("every demo source link must start with the demo address")


def _payload(doc: DemoDocument) -> dict[str, Any]:
    return {
        "id": document_id(doc.slug),
        "title": doc.title,
        "content": doc.content,
        "source": doc.source,
        "source_url": doc.source_url,
    }


def find_admin(store: Store, admin_email: str) -> dict[str, Any]:
    """Return the active admin row for *admin_email* or raise ``SeedError``."""
    admin = store.get_login_user(admin_email)
    if admin is None or admin["role"] != ADMIN or not admin["is_active"]:
        raise SeedError("no active admin found for INIT_ADMIN_EMAIL; start the stack first")
    return admin


def _existing_demo_user(store: Store, tenant_id: str) -> dict[str, Any] | None:
    """Return the demo user, or None. ``SeedError`` if it cannot be the demo user.

    The lookup spans all tenants: the email is unique across them, so a user of another
    tenant would make ``create_user`` fail after the documents are written.
    """
    existing = store.get_login_user(DEMO_EMAIL)
    if existing is None:
        return None
    if existing["role"] != USER:
        # For example INIT_ADMIN_EMAIL is the demo email: the seed would make no demo user.
        raise SeedError(f"{DEMO_EMAIL} belongs to a user with another role; use a different email")
    if str(existing["tenant_id"]) != str(tenant_id):
        raise SeedError(f"{DEMO_EMAIL} belongs to another tenant; use a different email")
    return existing


def ensure_demo_user(store: Store, tenant_id: str, password: str) -> bool:
    """Create the demo user in *tenant_id*. Return False when it exists already."""
    if _existing_demo_user(store, tenant_id) is not None:
        return False
    with tenant_context(tenant_id):
        store.create_user(
            email=DEMO_EMAIL, password=password, role=USER, tenant_id=tenant_id, name=DEMO_NAME
        )
    return True


def ensure_documents(store: Store, admin_email: str) -> int:
    """Save the shared demo documents and approve those marked approved.

    A document that an admin rejected stays rejected: the seed skips it. Return the
    number of documents saved.
    """
    check_documents()
    saved = 0
    # No tenant context: a new row is shared (no tenant), so every tenant can read it.
    with principal_context(RequestPrincipal(admin_email, ADMIN)):
        for doc in DEMO_DOCUMENTS:
            try:
                doc_id = store.save_document(_payload(doc))
            except StoreDocumentRejectedError:
                continue
            saved += 1
            if doc.approved:
                store.approve(doc_id, expected_hash=text_digest(doc.content))
    return saved


def run(store: Store, admin_email: str, password: str) -> tuple[bool, int]:
    """Seed the demo user and documents. Return (user created, document count)."""
    admin = find_admin(store, admin_email)
    _existing_demo_user(store, admin["tenant_id"])  # fail before any write
    # The user comes last: a failed document step must not use up the one-time password.
    count = ensure_documents(store, admin_email)
    return ensure_demo_user(store, admin["tenant_id"], password), count


def main() -> int:
    if os.environ.get(ENABLE_VAR) != "1":
        print(f"set {ENABLE_VAR}=1 to confirm that this is a demo environment", file=sys.stderr)
        return 1
    try:
        password = read_password(os.environ)
    except SeedError as exc:
        print(exc, file=sys.stderr)
        return 1
    store = PostgreSQLStore()
    try:
        created, count = run(store, get_settings().init_admin_email, password)
    except SeedError as exc:
        print(exc, file=sys.stderr)
        return 1
    except Exception as exc:
        # The class name only: a database error text can hold a URL or a value.
        print(f"seed failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        store.close()
    print(f"documents={count}")
    if created:
        print(f"demo user created: {DEMO_EMAIL}")
    else:
        print(f"demo user {DEMO_EMAIL} exists; password unchanged")
    return 0


if __name__ == "__main__":
    sys.exit(main())

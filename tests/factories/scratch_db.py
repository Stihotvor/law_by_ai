"""Throwaway PostgreSQL databases for migration tests, and tenant-scoped SQL helpers.

The bootstrap superuser (``POSTGRES_USER`` / ``POSTGRES_PASSWORD``) is test-only
here: it runs ``CREATE DATABASE`` and ``DROP DATABASE`` and nothing else. The new
database is owned by ``lawbyai_owner``, which migrates it. Assertions connect as
``lawbyai_app``. Roles are cluster-wide, so they exist in every database.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit

import pytest
from sqlalchemy import Engine, Row, create_engine, make_url, text
from sqlalchemy.exc import OperationalError

from config.settings import OWNER_ROLE, get_settings
from factories.db_probe import is_unreachable

TENANT_SQL = "SELECT set_config('app.current_tenant', :tenant, true)"
# Owner maintenance skips trg_users_last_admin; the trigger ignores it for any other role.
SKIP_LAST_ADMIN_SQL = "SELECT set_config('app.skip_last_admin_check', 'on', true)"
# lawbyai_auth must own auth_lookup_user; docker/initdb/00-roles.sh grants this
# on the main database only. The scratch database owner grants it itself.
AUTH_SCHEMA_GRANT = "GRANT CREATE, USAGE ON SCHEMA public TO lawbyai_auth"


@dataclass(frozen=True)
class ScratchDb:
    """URLs of one scratch database: the app role and the owner role."""

    name: str
    app_url: str
    owner_url: str


def tenant_sql(url: str, tenant: str, sql: str, **params: Any) -> list[Row[Any]]:
    """Run *sql* in one transaction with ``app.current_tenant`` set to *tenant*."""
    engine = create_engine(url, future=True)
    try:
        with engine.begin() as conn:
            conn.execute(text(TENANT_SQL), {"tenant": tenant})
            conn.execute(text(SKIP_LAST_ADMIN_SQL))
            result = conn.execute(text(sql), params)
            return list(result.all()) if result.returns_rows else []
    finally:
        engine.dispose()


def superuser_url() -> str:
    """Test-only URL of the bootstrap superuser, on the configured host and database."""
    settings = get_settings()
    url = make_url(settings.postgres_owner_url).set(
        username=settings.postgres_user, password=settings.postgres_password
    )
    return url.render_as_string(hide_password=False)


def _with_database(url: str, name: str) -> str:
    return make_url(url).set(database=name).render_as_string(hide_password=False)


# One advisory lock key for all workers: CREATE DATABASE ... TEMPLATE needs a template
# with no other session on it, so the workers clone one after the other.
_CLONE_LOCK_KEY = 0x6C617762  # "lawb"
_CLONE_WAIT_SECONDS = 60


_MAX_IDENTIFIER_BYTES = 63  # PostgreSQL NAMEDATALEN - 1: longer names are cut silently


def worker_database_name(main: str, run_id: str, worker: str) -> str:
    """Return ``<main>_<run_id>_<worker>``, cut inside *main* to fit 63 bytes.

    PostgreSQL cuts a longer identifier at 63 bytes. A cut at the end would remove the
    run id, and the name could equal *main*, which the worker teardown force-drops.
    The cut therefore removes bytes of *main*, never of the suffix.
    """
    suffix = f"_{run_id}_{worker}".encode()
    room = _MAX_IDENTIFIER_BYTES - len(suffix)
    if room < 1:
        raise ValueError("run id and worker name are too long for a database name")
    name = main.encode()[:room].decode(errors="ignore") + suffix.decode()
    if name == main:
        raise ValueError("worker database name equals the main database name")
    return name


def worker_redis_url(url: str, index: int) -> str:
    """Return the Redis *url* with database number *index*, keeping its other parts.

    ``redis://`` and ``rediss://``: the path holds the number and a ``db`` query parameter
    wins over it, so the parameter is dropped. ``unix://``: the path is the socket, so the
    number goes in the ``db`` parameter.
    """
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "db"]
    if parts.scheme == "unix":
        # geturl() would turn "unix:///sock" into "unix:/sock", so build the URL by hand.
        return f"unix://{parts.netloc}{parts.path}?{urlencode([*query, ('db', str(index))])}"
    return parts._replace(path=f"/{index}", query=urlencode(query)).geturl()


def clone_worker_database(worker: str, run_id: str) -> str:
    """Create the database of one xdist *worker* as a copy of the migrated main database.

    The main database is the one the owner URL names, the same one the serial tests use.
    *run_id* separates two test sessions on one cluster, so neither drops the database of
    the other. Returns the new name. Roles are cluster-wide, so the copy keeps working
    grants. The caller sets ``POSTGRES_DB`` to the name and drops the database with
    :func:`drop_database`. Raises when the host is unreachable (the caller decides).
    """
    settings = get_settings()
    main = make_url(settings.postgres_owner_url).database or settings.postgres_db
    name = worker_database_name(main, run_id, worker)
    # A session on the "postgres" database, not on the template itself.
    admin_url = _with_database(superuser_url(), "postgres")
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": _CLONE_LOCK_KEY})
            try:
                conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
                deadline = time.monotonic() + _CLONE_WAIT_SECONDS
                while True:
                    try:
                        conn.execute(
                            text(f'CREATE DATABASE "{name}" TEMPLATE "{main}" OWNER {OWNER_ROLE}')
                        )
                        break
                    except OperationalError as error:
                        # "source database is being accessed by other users": wait and retry.
                        if time.monotonic() > deadline or "being accessed" not in str(error):
                            raise
                        time.sleep(0.5)
            finally:
                conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _CLONE_LOCK_KEY})
    finally:
        admin.dispose()
    return name


def drop_database(name: str) -> None:
    """Drop database *name*, also while a session is still open on it."""
    admin = create_engine(_with_database(superuser_url(), "postgres"), isolation_level="AUTOCOMMIT")
    try:
        _autocommit(admin, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    finally:
        admin.dispose()


def with_database(url: str, name: str) -> str:
    """Return *url* with its database name replaced by *name*."""
    return _with_database(url, name)


def _autocommit(engine: Engine, sql: str) -> None:
    with engine.connect() as conn:
        conn.execute(text(sql))


@contextmanager
def scratch_database(prefix: str) -> Iterator[ScratchDb]:
    """Create an empty database owned by ``lawbyai_owner``; drop it on exit.

    Skips the test only when the database host is unreachable. Role, auth and
    SQL errors are raised.
    """
    settings = get_settings()
    name = f"{prefix}_{uuid.uuid4().hex[:12]}"
    admin = create_engine(superuser_url(), isolation_level="AUTOCOMMIT")
    try:
        _create_or_skip(admin, name)
        try:
            yield _prepare(
                ScratchDb(
                    name=name,
                    app_url=_with_database(settings.postgres_url, name),
                    owner_url=_with_database(settings.postgres_owner_url, name),
                )
            )
        finally:
            _autocommit(admin, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    finally:
        admin.dispose()


def _create_or_skip(admin: Engine, name: str) -> None:
    """Create the scratch database; skip the test if the host is unreachable."""
    try:
        _autocommit(admin, f'CREATE DATABASE "{name}" OWNER {OWNER_ROLE}')
    except OperationalError as error:
        if is_unreachable(error):
            pytest.skip("database host unreachable; cannot create a scratch database")
        raise


def _prepare(db: ScratchDb) -> ScratchDb:
    """Let ``lawbyai_auth`` create in schema public of the scratch database."""
    owner = create_engine(db.owner_url, isolation_level="AUTOCOMMIT")
    try:
        _autocommit(owner, AUTH_SCHEMA_GRANT)
    finally:
        owner.dispose()
    return db

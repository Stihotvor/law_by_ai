"""Load the curated procedure files through ``ProcedureService``.

One code path for init and ``scripts/seed_db.py``. A procedure whose newest
revision was saved by someone other than ``system:seed`` (an admin upload) is
skipped, so an admin upload, also a draft, survives every restart. A seed file is
approved by ``system:seed`` at import: it ships with the release, and a new stack must
have procedures. That is not the owner review of its text. The store checks the owner
inside its write transaction (``only_if_owner``), so a concurrent upload is safe.
"""

import logging
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from core.security import ADMIN, RequestPrincipal, principal_context

from .errors import ProcedureStoreError, ProcedureValidationError
from .models import ImportResult
from .parse import parse_procedure_yaml
from .service import ProcedureService, check_caps

_log = logging.getLogger(__name__)

SEED_PRINCIPAL = RequestPrincipal(email="system:seed", role=ADMIN)
_READ_ERRORS = (OSError, UnicodeDecodeError)


class SeedError(Exception):
    """The seed stopped. The message names the file or files."""


class SeedReport(BaseModel):
    """Outcome of one seed run: the import results and the count of skipped files."""

    model_config = ConfigDict(frozen=True)

    results: tuple[ImportResult, ...]
    skipped: int


def _read(path: Path) -> str:
    """Return the UTF-8 text of *path*; raise ``SeedError`` naming the file if unreadable."""
    try:
        return path.read_text(encoding="utf-8")
    except _READ_ERRORS as exc:
        raise SeedError(f"cannot read {path.name}: {type(exc).__name__}") from exc


def _check(files: Sequence[Path], today: date) -> dict[Path, tuple[str, str]]:
    """Parse every file; return file to (slug, checked text). Raise ``SeedError`` on bad files."""
    problems: list[str] = []
    owners: dict[str, str] = {}
    slugs: dict[Path, tuple[str, str]] = {}
    for path in files:
        try:
            text = _read(path)
            procedure = parse_procedure_yaml(text, today, source=path.name)
            check_caps(procedure, path.name)
            slug = procedure.slug
        except (SeedError, ProcedureValidationError) as exc:
            problems.append(str(exc))
            continue
        slugs[path] = (slug, text)
        first = owners.setdefault(slug, path.name)
        if first != path.name:
            problems.append(f"duplicate slug {slug} in {first} and {path.name}")
    if problems:
        raise SeedError("seed stopped, nothing written: " + "; ".join(problems))
    return slugs


def _import(path: Path, text: str, service: ProcedureService) -> ImportResult:
    """Import the checked *text* of one file; raise ``SeedError`` naming it on failure."""
    try:
        return service.import_procedure(text, source=path.name, only_if_owner=True, approved=True)
    except (ProcedureValidationError, ProcedureStoreError) as exc:
        raise SeedError(f"seed failed in {path.name}: {exc}") from exc


def seed(directory: Path, service: ProcedureService, today: date) -> SeedReport:
    """Check all YAML files in *directory*, then import each one as ``system:seed``.

    The check uses *today*; build *service* with the same ``today``. A file whose
    slug has a newest revision by another actor is skipped and counted.

    Raises:
        SeedError: no file, a bad file or a duplicate slug (nothing written),
            or a store failure (names the file).
    """
    files = sorted(directory.glob("*.yaml"))
    if not files:
        raise SeedError(f"no *.yaml files in {directory}")
    slugs = _check(files, today)
    results: list[ImportResult] = []
    skipped = 0
    with principal_context(SEED_PRINCIPAL):
        for path in files:
            slug, text = slugs[path]
            result = _import(path, text, service)
            if result.skipped:
                skipped += 1
                _log.info("seed skipped %s: newest revision by another actor", slug)
            else:
                results.append(result)
    return SeedReport(results=tuple(results), skipped=skipped)

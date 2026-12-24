"""Procedure knowledge base core: models, errors, YAML parser, port and service.

Imports only ``core.security`` and own modules. No SQL, no ``plugins.*``.
"""

from .errors import ProcedureNotFoundError, ProcedureStoreError, ProcedureValidationError
from .models import (
    SCHEMA_VERSION,
    ImportResult,
    Procedure,
    ProcedureSummary,
    RevisionDetail,
    RevisionInfo,
    Step,
)
from .parse import MAX_YAML_BYTES, parse_procedure_yaml
from .ports import ProcedureRepository
from .render import revision_yaml
from .seed import SEED_PRINCIPAL, SeedError, SeedReport, seed
from .service import ProcedureService

__all__ = [
    "MAX_YAML_BYTES",
    "SCHEMA_VERSION",
    "SEED_PRINCIPAL",
    "ImportResult",
    "Procedure",
    "ProcedureNotFoundError",
    "ProcedureRepository",
    "ProcedureService",
    "ProcedureStoreError",
    "ProcedureSummary",
    "ProcedureValidationError",
    "RevisionDetail",
    "RevisionInfo",
    "SeedError",
    "SeedReport",
    "Step",
    "parse_procedure_yaml",
    "revision_yaml",
    "seed",
]

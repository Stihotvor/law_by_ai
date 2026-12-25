"""Procedure knowledge base core: models, errors, YAML parser, port and service.

Imports only ``core.security`` and own modules. No SQL, no ``plugins.*``.
"""

from .errors import (
    ApprovalRefusedError,
    ProcedureNotFoundError,
    ProcedureStoreError,
    ProcedureValidationError,
)
from .models import (
    SCHEMA_VERSION,
    ImportResult,
    PendingDraft,
    Procedure,
    ProcedureSummary,
    RevisionDetail,
    RevisionInfo,
    RevisionState,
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
    "ApprovalRefusedError",
    "ImportResult",
    "PendingDraft",
    "Procedure",
    "ProcedureNotFoundError",
    "ProcedureRepository",
    "ProcedureService",
    "ProcedureStoreError",
    "ProcedureSummary",
    "ProcedureValidationError",
    "RevisionDetail",
    "RevisionInfo",
    "RevisionState",
    "SeedError",
    "SeedReport",
    "Step",
    "parse_procedure_yaml",
    "revision_yaml",
    "seed",
]

"""User management core: domain errors and the store port.

Imports only ``core.security`` and own modules. No ``plugins.*``, no ``streamlit``.
"""

from .errors import (
    LastAdminError,
    SelfDeactivationError,
    SelfRoleChangeError,
    UserCreateRefusedError,
    UserCreateThrottledError,
    UserNotFoundError,
)
from .ports import CreateRateLimiter, UserRecord, UserRepository
from .rules import MAX_EMAIL_CHARS, MAX_NAME_CHARS, PASSWORD_RULE, create_input_problems
from .service import UserService

__all__ = [
    "MAX_EMAIL_CHARS",
    "MAX_NAME_CHARS",
    "PASSWORD_RULE",
    "CreateRateLimiter",
    "LastAdminError",
    "SelfDeactivationError",
    "SelfRoleChangeError",
    "UserCreateRefusedError",
    "UserCreateThrottledError",
    "UserNotFoundError",
    "UserRecord",
    "UserRepository",
    "UserService",
    "create_input_problems",
]

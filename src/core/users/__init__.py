"""User management core: domain errors and the store port.

Imports only ``core.security`` and own modules. No ``plugins.*``, no ``streamlit``.
"""

from .errors import (
    LastAdminError,
    SelfDeactivationError,
    SelfPasswordResetError,
    SelfRoleChangeError,
    StepUpFailedError,
    StepUpThrottledError,
    UserCreateRefusedError,
    UserCreateThrottledError,
    UserNotFoundError,
)
from .ports import (
    CreateRateLimiter,
    ResetRateLimiter,
    StepUpLimiter,
    UserRecord,
    UserRepository,
)
from .rules import (
    MAX_EMAIL_CHARS,
    MAX_NAME_CHARS,
    PASSWORD_RULE,
    create_input_problems,
    password_problems,
)
from .service import UserService, erase_own_data

__all__ = [
    "MAX_EMAIL_CHARS",
    "MAX_NAME_CHARS",
    "PASSWORD_RULE",
    "CreateRateLimiter",
    "LastAdminError",
    "ResetRateLimiter",
    "SelfDeactivationError",
    "SelfPasswordResetError",
    "SelfRoleChangeError",
    "StepUpFailedError",
    "StepUpLimiter",
    "StepUpThrottledError",
    "UserCreateRefusedError",
    "UserCreateThrottledError",
    "UserNotFoundError",
    "UserRecord",
    "UserRepository",
    "UserService",
    "create_input_problems",
    "erase_own_data",
    "password_problems",
]

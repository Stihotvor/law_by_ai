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
    UserSearchError,
)
from .ports import (
    CreateRateLimiter,
    ResetRateLimiter,
    StepUpLimiter,
    UserPage,
    UserRecord,
    UserRepository,
)
from .rules import (
    EMAIL_RULE,
    MAX_EMAIL_CHARS,
    MAX_NAME_CHARS,
    MAX_USER_OFFSET,
    MAX_USER_PAGE_SIZE,
    MAX_USER_SEARCH_CHARS,
    NAME_RULE,
    PASSWORD_RULE,
    ROLE_RULE,
    create_input_problems,
    password_problems,
)
from .service import UserService, change_own_password, erase_own_data

__all__ = [
    "EMAIL_RULE",
    "MAX_EMAIL_CHARS",
    "MAX_NAME_CHARS",
    "MAX_USER_OFFSET",
    "MAX_USER_PAGE_SIZE",
    "MAX_USER_SEARCH_CHARS",
    "NAME_RULE",
    "PASSWORD_RULE",
    "ROLE_RULE",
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
    "UserPage",
    "UserRecord",
    "UserRepository",
    "UserSearchError",
    "UserService",
    "change_own_password",
    "create_input_problems",
    "erase_own_data",
    "password_problems",
]

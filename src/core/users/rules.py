"""Input rules for creating and listing users. Pure: no I/O, shared by the service and the page.

Reasons are fixed texts and never repeat the input.
"""

from __future__ import annotations

from core.security import ADMIN, valid_role
from core.security.emails import normalise_email
from core.security.passwords import MAX_PASSWORD_BYTES, MIN_PASSWORD_CHARS

from .errors import UserSearchError

MAX_EMAIL_CHARS = 256
MAX_NAME_CHARS = 256
# Longest search text of the user list: no email is longer (column ``users.email``).
MAX_USER_SEARCH_CHARS = MAX_EMAIL_CHARS
# Most users of one page: each one is a row of widgets that Streamlit draws again on a click.
MAX_USER_PAGE_SIZE = 50
# Largest offset of the user list: the database reads and drops every row before it.
MAX_USER_OFFSET = 10_000
# The upper limit counts UTF-8 bytes, and a screen says it in plain words.
PASSWORD_RULE = (
    f"password needs {MIN_PASSWORD_CHARS} to {MAX_PASSWORD_BYTES} characters "
    "(fewer fit with letters such as ą or ї)"
)
EMAIL_RULE = f"email must hold one @ and at most {MAX_EMAIL_CHARS} characters"
NAME_RULE = f"name must hold at most {MAX_NAME_CHARS} characters"
ROLE_RULE = "role is not valid"


def role_action(role: str) -> str:
    """Name of a role change in the log and in ``admin_action_audit``.

    Must match the CHECK ``ck_admin_action_audit_action``.
    """
    return "promote_user" if role == ADMIN else "demote_user"


def password_problems(password: str) -> list[str]:
    """Return ``[PASSWORD_RULE]`` when the password is too short or too long in bytes."""
    if len(password) < MIN_PASSWORD_CHARS or len(password.encode()) > MAX_PASSWORD_BYTES:
        return [PASSWORD_RULE]
    return []


def create_input_problems(email: str, password: str, role: str, name: str) -> list[str]:
    """Return one fixed reason per failed rule, in field order: email, name, role, password.

    The email is normalised here, so a caller cannot skip it.
    """
    email = normalise_email(email)
    problems: list[str] = []
    if not email or email.count("@") != 1 or len(email) > MAX_EMAIL_CHARS:
        problems.append(EMAIL_RULE)
    if len(name) > MAX_NAME_CHARS:
        problems.append(NAME_RULE)
    if not valid_role(role):
        problems.append(ROLE_RULE)
    problems.extend(password_problems(password))
    return problems


def check_user_list_args(search: str, offset: int, limit: int) -> str:
    """Return the stripped search text; the errors name the argument, never its value.

    Raises:
        UserSearchError: the text is too long or holds a NUL character.
        ValueError: *offset* or *limit* is out of range.
    """
    search = search.strip()
    if len(search) > MAX_USER_SEARCH_CHARS or "\x00" in search:
        raise UserSearchError("search is not valid")
    if not 0 <= offset <= MAX_USER_OFFSET:
        raise ValueError("offset out of range")
    if not 1 <= limit <= MAX_USER_PAGE_SIZE:
        raise ValueError("limit out of range")
    return search

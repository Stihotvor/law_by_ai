"""Pure input rules for creating a user."""

from __future__ import annotations

import pytest

from core.security.passwords import MAX_PASSWORD_BYTES, MIN_PASSWORD_CHARS
from core.users import (
    MAX_EMAIL_CHARS,
    MAX_NAME_CHARS,
    PASSWORD_RULE,
    create_input_problems,
)
from core.users.rules import EMAIL_RULE, NAME_RULE, ROLE_RULE, password_problems

GOOD_PW = "correct-horse-1"
GOOD_EMAIL = "new@x.pl"


def _email(length: int) -> str:
    return "a" * (length - len("@x.pl")) + "@x.pl"


def _problems(**overrides: str) -> list[str]:
    args = {"email": GOOD_EMAIL, "password": GOOD_PW, "role": "user", "name": "N"}
    args.update(overrides)
    return create_input_problems(**args)


# Scenario: Email length boundary
@pytest.mark.parametrize(
    ("length", "expected"),
    [(MAX_EMAIL_CHARS - 1, []), (MAX_EMAIL_CHARS, []), (MAX_EMAIL_CHARS + 1, [EMAIL_RULE])],
)
def test_email_length_boundary(length: int, expected: list[str]) -> None:
    email = _email(length)
    assert len(email) == length
    assert _problems(email=email) == expected


# Scenario: Email shape
@pytest.mark.parametrize("email", ["", "abc", "a@@x.com"])
def test_email_shape(email: str) -> None:
    assert _problems(email=email) == [EMAIL_RULE]


def test_email_is_normalised_by_the_rules() -> None:
    assert _problems(email="  NEW@X.PL ") == _problems(email="new@x.pl") == []
    assert _problems(email=" ABC ") == _problems(email="abc") == [EMAIL_RULE]


# Scenario: Password boundary
def test_password_boundary() -> None:
    assert _problems(password="p" * (MIN_PASSWORD_CHARS - 1)) == [PASSWORD_RULE]
    assert _problems(password="p" * MIN_PASSWORD_CHARS) == []


# Scenario: Password byte limit with multi-byte characters
def test_password_byte_limit_with_multibyte_chars() -> None:
    password = "ł" * (MAX_PASSWORD_BYTES // 2) + "p"
    assert len(password.encode()) == MAX_PASSWORD_BYTES + 1
    assert _problems(password=password) == [PASSWORD_RULE]
    assert _problems(password="ł" * (MAX_PASSWORD_BYTES // 2)) == []


# Scenario: Name and role
def test_name_boundary_and_spaces() -> None:
    assert _problems(name="n" * MAX_NAME_CHARS) == []
    assert _problems(name="n" * (MAX_NAME_CHARS + 1)) == [NAME_RULE]
    assert _problems(name="   ") == []


def test_bad_role_gives_one_reason() -> None:
    assert _problems(role="root") == [ROLE_RULE]


# Scenario: Several failures in field order
def test_several_failures_in_field_order_without_input() -> None:
    email, name, role, password = "bad-mail", "n" * 300, "root", "short"
    problems = create_input_problems(email, password, role, name)
    assert problems == [EMAIL_RULE, NAME_RULE, ROLE_RULE, PASSWORD_RULE]
    for value in (email, name, role, password):
        assert not any(value in text for text in problems)


# Scenario: Public imports
def test_public_imports() -> None:
    assert callable(create_input_problems)
    assert MAX_EMAIL_CHARS == MAX_NAME_CHARS == 256
    assert "password" in PASSWORD_RULE


def test_password_problems_below_min() -> None:
    assert password_problems("p" * (MIN_PASSWORD_CHARS - 1)) == [PASSWORD_RULE]


def test_password_problems_at_min() -> None:
    assert password_problems("p" * MIN_PASSWORD_CHARS) == []


def test_password_problems_at_max_bytes() -> None:
    assert password_problems("p" * MAX_PASSWORD_BYTES) == []


def test_password_problems_over_max_bytes_multibyte() -> None:
    password = "p" * (MAX_PASSWORD_BYTES - 1) + "ł"
    assert len(password.encode()) == MAX_PASSWORD_BYTES + 1
    assert password_problems(password) == [PASSWORD_RULE]


def test_create_input_problems_unchanged() -> None:
    assert _problems(password="p" * (MIN_PASSWORD_CHARS - 1)) == [PASSWORD_RULE]
    assert _problems(password="p" * MIN_PASSWORD_CHARS) == []
    assert create_input_problems("bad", "x", "root", "n" * 300) == [
        EMAIL_RULE,
        NAME_RULE,
        ROLE_RULE,
        PASSWORD_RULE,
    ]

"""An admin starts the law update on Home and the real worker answers."""

from typing import Any

import pytest

from .helpers import WAIT_MS, login

pytestmark = pytest.mark.e2e


def test_admin_updates_the_laws(page: Any, admin_credentials: tuple[str, str]) -> None:
    login(page, *admin_credentials)
    button = page.get_by_role("button", name="Update laws now", exact=True)

    button.click()

    # The test stack sets no LAW_VERSIONS.
    page.get_by_text("No law is set to be updated").wait_for(timeout=WAIT_MS * 4)

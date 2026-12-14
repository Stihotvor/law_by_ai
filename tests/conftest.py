"""Shared pytest fixtures for the test suite.

The test tree is organised as ``tests/unit`` (pure, no external services),
``tests/integration`` (postgres/redis) and ``tests/e2e`` (whole stack).
Reusable construction helpers live in ``tests/factories``; shared fixtures in
``tests/fixtures``. See tests/README.md.
"""

import importlib.util
import os
import sys
from typing import Any

import pytest

collect_ignore = (
    [] if os.environ.get("E2E_BASE_URL") and importlib.util.find_spec("playwright") else ["e2e"]
)

pytest_plugins = ["fixtures.plugins"]


@pytest.fixture(autouse=True)
def _clear_fake_fetch_records() -> None:
    """Empty the class-level lists the fake fetch strategies record into.

    Only tests that import the fakes load them, so other tests do not import the fetch package.
    """
    # Tests must import the fakes as ``fakes.fetch`` (pytest puts tests/ on
    # sys.path); under another module name this lookup misses and skips the reset.
    fakes = sys.modules.get("fakes.fetch")
    if fakes is not None:
        fakes.FakeStrategy.reads.clear()
        fakes.StaticFakeStrategy.reads.clear()
        fakes.StaticFakeStrategy.built_with.clear()


_APPTEST_RUN_TIMEOUT = 30  # seconds; the AppTest default of 3 s fails on a loaded machine


@pytest.fixture(autouse=True)
def _apptest_run_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give every Streamlit ``AppTest`` a 30 s run limit instead of the default 3 s.

    A slow machine (the parallel gate runs coverage on every core) must not fail a test
    that only waits for the script. Only tests that import ``AppTest`` are affected.
    """
    testing = sys.modules.get("streamlit.testing.v1")
    app_test = getattr(testing, "AppTest", None)
    if app_test is None:
        return
    for name in ("from_file", "from_string", "from_function"):
        original = getattr(app_test, name)

        def wrapped(*args: Any, _original: Any = original, **kwargs: Any) -> Any:
            kwargs.setdefault("default_timeout", _APPTEST_RUN_TIMEOUT)
            return _original(*args, **kwargs)

        monkeypatch.setattr(app_test, name, staticmethod(wrapped))

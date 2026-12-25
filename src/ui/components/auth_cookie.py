"""Auth cookie writer: the library model without its read component (ADR-0013).

The library builds a ``CookieManager`` in every script run. That renders a component
which reads all browser cookies and sends them back about 0.4 s after the page load.
The answer starts a second run, and Streamlit drops a form submit when that run cuts
off the run that handles it. The app never uses the answer: ``get_cookie`` reads the
cookie from the page request. So only a write renders the component here.
"""

from __future__ import annotations

import extra_streamlit_components as stx
from extra_streamlit_components.CookieManager import _component_func
from streamlit_authenticator.models import CookieModel as _LibraryCookieModel

__all__ = ["CookieModel"]


class _CookieWriter(stx.CookieManager):
    """``CookieManager`` that renders nothing until ``set`` or ``delete``."""

    def __init__(self) -> None:
        # No super().__init__(): it renders the read component.
        self.cookie_manager = _component_func
        self.cookies: dict[str, object] = {}

    def delete(self, cookie: str, key: str = "delete") -> None:
        # The base method removes the name from ``cookies`` and fails when it is absent.
        self.cookies.setdefault(cookie, None)
        super().delete(cookie, key)


class CookieModel(_LibraryCookieModel):
    """The library's signed cookie: same token, name and expiry, no component on a read."""

    def __init__(self, cookie_name: str, cookie_key: str, cookie_expiry_days: float) -> None:
        # No super().__init__(): it builds the CookieManager.
        self.cookie_name = cookie_name
        self.cookie_key = cookie_key
        self.cookie_expiry_days = cookie_expiry_days
        self.cookie_manager = _CookieWriter()
        self.token = None
        self.exp_date = None

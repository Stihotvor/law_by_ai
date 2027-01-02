"""Page rules that the theme settings cannot express (design book: buttons and links).

Buttons are at least 44 px high. A button without a border is a link, so it is blue. Delete
and reject are red; each of them asks for a confirmation before it acts.
"""

from __future__ import annotations

import streamlit as st

__all__ = ["apply_style"]

# The link colors of the two themes in .streamlit/config.toml.
_LINK = {"light": "#0b5cad", "dark": "#7ab8ff"}
_DANGER = {"light": "#b3261e", "dark": "#ff8a80"}
# Widget keys of the buttons that delete; Streamlit puts each key in a class of the element.
_DANGER_KEYS = ('[class*="st-key-delete-"]', ".st-key-erase_own_data", ".st-key-documents_reject")


def _css(theme: str) -> str:
    link, danger = _LINK[theme], _DANGER[theme]
    red = ",".join(f"{key} button" for key in _DANGER_KEYS)
    return (
        "<style>"
        '[data-testid^="stBaseButton-primary"],[data-testid^="stBaseButton-secondary"],'
        '[data-testid^="stBaseButton-tertiary"],[data-testid^="stBaseLinkButton-"],'
        '[data-testid="stPageLink"] a{min-height:44px}'
        f'[data-testid^="stBaseButton-tertiary"],[data-testid="stBaseLinkButton-tertiary"]'
        f"{{color:{link}}}"
        f"{red}{{color:{danger}}}"
        "</style>"
    )


def apply_style() -> None:
    """Add the style rules to the page, for the theme that the browser shows."""
    theme = "dark" if st.context.theme.type == "dark" else "light"
    st.html(_css(theme))

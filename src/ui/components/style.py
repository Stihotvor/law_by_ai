"""Page rules that the theme settings cannot express (design book: buttons and links).

Buttons are at least 44 px high. A button without a border is a link, so it is blue. Delete
and reject are red; each of them asks for a confirmation before it acts.
"""

from __future__ import annotations

import streamlit as st

__all__ = ["apply_style"]

# Light and dark value. The browser picks by the colour scheme of the page, so the colour follows
# a theme change at once. A dialog is outside that scheme and gets the light value; no dialog
# has a borderless or delete button.
_LINK = "light-dark(#0b5cad,#7ab8ff)"
_DANGER = "light-dark(#b3261e,#ff8a80)"
# Widget keys of the buttons that delete; Streamlit puts each key in a class of the element.
_DANGER_KEYS = (
    '[class*="st-key-delete-"]',
    '[class*="st-key-erase_data_"]',
    ".st-key-erase_own_data",
    ".st-key-documents_delete",
    ".st-key-to_approve_reject",
)


def _css() -> str:
    # "!important" holds the colour on hover and focus; a disabled button stays grey.
    red = ",".join(f"{key} button:not(:disabled)" for key in _DANGER_KEYS)
    return (
        "<style>"
        '[data-testid^="stBaseButton-primary"],[data-testid^="stBaseButton-secondary"],'
        '[data-testid^="stBaseButton-tertiary"],[data-testid^="stBaseLinkButton-"],'
        '[data-testid="stPageLink"] a{min-height:44px}'
        '[data-testid^="stBaseButton-tertiary"]:not(:disabled),'
        '[data-testid="stBaseLinkButton-tertiary"]'
        f"{{color:{_LINK}!important}}"
        f"{red}{{color:{_DANGER}!important}}"
        "</style>"
    )


def apply_style() -> None:
    """Add the style rules to the page."""
    st.html(_css())

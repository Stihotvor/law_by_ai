"""Theme and button rules of the design book."""

import tomllib
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

_ROOT = Path(__file__).resolve().parents[3]


def _theme() -> dict[str, dict[str, str]]:
    with (_ROOT / ".streamlit" / "config.toml").open("rb") as fh:
        return tomllib.load(fh)["theme"]


def _page() -> None:
    from ui.components.style import apply_style

    apply_style()


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_both_themes_have_a_blue_main_colour_and_link_colour(theme: str) -> None:
    for key in ("primaryColor", "linkColor"):
        colour = _theme()[theme][key].lstrip("#")
        red, _, blue = (int(colour[i : i + 2], 16) for i in (0, 2, 4))
        assert blue > red


def test_style_gives_44px_buttons_blue_links_and_red_delete() -> None:
    at = AppTest.from_function(_page).run()

    [css] = [element.proto.body for element in at.get("html")]
    assert "min-height:44px" in css
    for theme in ("light", "dark"):
        assert _theme()[theme]["linkColor"] in css
    assert "light-dark(#b3261e,#ff8a80)!important" in css  # also on hover
    assert '[class*="st-key-erase_data_"] button' in css
    assert '[class*="st-key-delete-"] button' in css
    assert ".st-key-documents_delete button" in css
    assert ".st-key-to_approve_reject button" in css
    assert ".st-key-erase_own_data button" in css

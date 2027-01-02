"""Short law names of the design book."""

import pytest

from core.law_names import short_name


@pytest.mark.parametrize(
    ("law_key", "name"),
    [
        ("DU/1964/93", "Kodeks cywilny"),
        ("DU/1964/59", "Kodeks rodzinny i opiekuńczy"),
        ("DU/1974/141", "Kodeks pracy"),
        ("DU/1991/350", "ustawa o PIT"),
        ("DU/2013/1650", "ustawa o cudzoziemcach"),
        ("DU/2010/1700", "ustawa o równym traktowaniu"),
    ],
)
def test_a_known_law_has_its_short_name(law_key: str, name: str) -> None:
    assert short_name(law_key, "Ustawa z dnia ... o czymś") == name


def test_another_law_keeps_its_title_or_its_id() -> None:
    assert short_name("DU/2000/1", "Ustawa o czymś") == "Ustawa o czymś"
    assert short_name("DU/2000/1") == "DU/2000/1"

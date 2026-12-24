"""Keys of laws and articles."""

from __future__ import annotations

import pytest

from core.law_keys import article_key, check_law_key, is_law_key, law_of


@pytest.mark.parametrize("key", ["DU/1964/93", "MP/2020/1", "WDU/2024/123456"])
def test_law_key_is_an_eli_id(key: str) -> None:
    assert is_law_key(key)
    assert check_law_key(key) == key
    assert law_of(key) == key


@pytest.mark.parametrize("key", ["", "DU/64/93", "du/1964/93", "DU/1964/93\n", "DU/1964", None, 5])
def test_other_values_are_refused(key: object) -> None:
    assert not is_law_key(key)
    with pytest.raises(ValueError, match="ELI id"):
        check_law_key(key)


@pytest.mark.parametrize("article", ["5", "5a", "22^1", "118zzb"])
def test_article_key_goes_back_to_its_law(article: str) -> None:
    key = article_key("DU/1964/93", article)
    assert key == f"DU/1964/93#art-{article}"
    assert law_of(key) == "DU/1964/93"


@pytest.mark.parametrize("article", ["", "a5", "5 a", "5#art-6", "5^"])
def test_bad_article_is_refused(article: str) -> None:
    with pytest.raises(ValueError, match="article"):
        article_key("DU/1964/93", article)


@pytest.mark.parametrize("key", ["DU/1964/93#art-", "DU/1964/93#art-x", "x#art-5", "doc-1"])
def test_law_of_refuses_a_bad_key(key: str) -> None:
    with pytest.raises(ValueError, match=r"article|ELI id"):
        law_of(key)

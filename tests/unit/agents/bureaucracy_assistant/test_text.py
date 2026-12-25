"""Tests for the fold text helper."""

from agents.bureaucracy_assistant.text import fold


def test_fold_strips_polish_diacritics() -> None:
    assert fold("Zażółć Gęślą Jaźń") == "zazolc gesla jazn"


def test_fold_keeps_plain_text_and_is_idempotent() -> None:
    once = fold("PESEL number")
    assert once == "pesel number"
    assert fold(once) == once

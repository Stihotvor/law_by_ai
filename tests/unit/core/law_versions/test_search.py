from collections.abc import Sequence
from dataclasses import replace
from datetime import date

import pytest

from core.law_versions.build import ArticleVersion, StartBasis, Status
from core.law_versions.search import (
    InForce,
    LawWordingSearch,
    WordingMatch,
    WordMatches,
    content_hash,
    question_words,
    rank_by_words,
    wording_places,
)
from core.polish_text import base_forms
from core.search.errors import SearchSourceError

LAW = "DU/2000/1"
DAY = date(2023, 1, 1)


def _in_force(article: str, text: str | None) -> InForce:
    version = ArticleVersion(article, 0, date(2022, 1, 1), None, text, Status.VERIFIED)
    return InForce(LAW, version, date(2024, 1, 1), None)


def _match(article: str, text: str, similarity: float) -> WordingMatch:
    return WordingMatch(LAW, article, content_hash(text), similarity)


class Stores:
    def __init__(self, matches: list[WordingMatch], rows: list[InForce]) -> None:
        self.matches, self.rows = matches, rows
        self.asked: list[tuple[str, str]] = []
        self.stored = self.covered = [LAW]
        self.words = WordMatches(0, [])

    def embed_query(self, query: str) -> list[float]:
        return [1.0]

    def nearest(self, vector: Sequence[float], *, limit: int) -> list[WordingMatch]:
        return self.matches

    def in_force(self, articles: Sequence[tuple[str, str]], on: date) -> list[InForce]:
        self.asked = list(articles)
        return [r for r in self.rows if (r.law_key, r.version.article) in self.asked]

    def word_matches(self, words: Sequence[tuple[str, ...]], on: date) -> WordMatches:
        return self.words

    def laws(self, on: date) -> list[tuple[str, str]]:
        return [(key, "") for key in self.covered]

    def loaded(self) -> list[tuple[str, str, date]]:
        return [(key, "", DAY) for key in self.stored]


def _search(stores: Stores) -> LawWordingSearch:
    return LawWordingSearch(stores, stores, stores, 0.5)


def test_keeps_only_the_wording_in_force_best_first() -> None:
    stores = Stores(
        [
            _match("1", "stary", 0.9),  # not the wording of the day
            _match("2", "b", 0.8),
            _match("1", "nowy", 0.7),
            _match("2", "b", 0.6),  # a second piece of the same wording
            _match("3", "daleki", 0.4),
            _match("4", "poza okresem", 0.6),
        ],
        [_in_force("1", "nowy"), _in_force("2", "b"), _in_force("5", None)],
    )

    hits = _search(stores).search("pytanie", DAY)

    assert [(h.version.article, h.similarity) for h in hits] == [("2", 0.8), ("1", 0.7)]
    assert stores.asked == [(LAW, "1"), (LAW, "2"), (LAW, "4")]
    assert [h.version.article for h in _search(stores).search("pytanie", DAY, limit=1)] == ["2"]


def test_no_near_piece_asks_nothing_of_the_database() -> None:
    stores = Stores([_match("1", "a", 0.1)], [])

    assert _search(stores).search("pytanie", DAY) == []
    assert stores.asked == []


@pytest.mark.parametrize(
    ("query", "limit"), [(" ", 1), ("a\x00", 1), ("a" * 4001, 1), ("a", 0), ("a", 51)]
)
def test_refuses_a_bad_argument(query: str, limit: int) -> None:
    with pytest.raises(ValueError, match=r"query is invalid|limit must be"):
        _search(Stores([], [])).search(query, DAY, limit=limit)


CIVIL, FAMILY = "DU/1964/93", "DU/1964/59"


def _row(law: str, article: str, text: str | None = "t") -> InForce:
    return InForce(law, _in_force(article, text).version, date(2024, 1, 1), None)


def _laws(rows: list[InForce], matches: list[WordingMatch] | None = None) -> Stores:
    stores = Stores(matches or [], rows)
    stores.stored = stores.covered = [CIVIL, FAMILY]
    return stores


def _found(stores: Stores, query: str) -> list[tuple[str, str, float | None]]:
    hits = _search(stores).search(query, DAY)
    return [(h.law_key, h.version.article, h.similarity) for h in hits]


def test_puts_the_named_article_first_even_with_no_near_piece() -> None:
    near = WordingMatch(FAMILY, "2", content_hash("f"), 0.8)
    stores = _laws([_row(CIVIL, "118"), _row(FAMILY, "118"), _row(FAMILY, "2", "f")], [near])

    assert _found(stores, "art. 118 KC") == [(CIVIL, "118", 1.0), (FAMILY, "2", 0.8)]
    stores.matches = []
    assert _found(stores, "article 118 of the Civil Code") == [(CIVIL, "118", 1.0)]


def test_picks_the_law_only_when_one_has_the_number() -> None:
    assert _found(_laws([_row(CIVIL, "118")]), "art. 118") == [(CIVIL, "118", 1.0)]
    assert _found(_laws([_row(CIVIL, "118"), _row(FAMILY, "118")]), "art. 118") == []
    assert _found(_laws([_row(CIVIL, "118"), _row(FAMILY, "118", None)]), "art. 118") == []
    stores = _laws([_row(CIVIL, "118")])
    stores.covered = [CIVIL]  # the other law may have the number on that day
    assert _found(stores, "art. 118") == []


@pytest.mark.parametrize("query", ["art. 999 KC", "art. 5 KC", "art. 118 KPC"])
def test_an_article_that_is_not_there_falls_back_to_search(query: str) -> None:
    near = WordingMatch(FAMILY, "2", content_hash("f"), 0.8)
    stores = _laws([_row(CIVIL, "5", None), _row(CIVIL, "118"), _row(FAMILY, "2", "f")], [near])

    assert _found(stores, query) == [(FAMILY, "2", 0.8)]


@pytest.mark.parametrize(
    "query",
    ["How do I go to a court on my own", "Czy to jest na pewno tak, że on może?"],
)
def test_short_and_stop_words_are_no_question_words(query: str) -> None:
    words = {word for forms in question_words(query) for word in forms}

    assert words.isdisjoint({"a", "i", "do", "to", "on", "my", "być", "móc", "że", "na"})


def test_property_is_a_question_word_and_a_repeated_word_counts_once() -> None:
    assert any("mienie" in forms for forms in question_words("Czym jest mienie?"))
    assert len(question_words("roszczenie i inne roszczenia")) == len(
        question_words("roszczenie inne")
    )


def test_a_question_of_stop_words_asks_the_vectors_only() -> None:
    stores = Stores([_match("1", "a", 0.9)], [_in_force("1", "a")])

    assert [h.version.article for h in _search(stores).search("czy to jest", DAY)] == ["1"]


def _rows(*held: tuple[str, set[int]], articles: int = 100) -> WordMatches:
    return WordMatches(articles, [((LAW, a), frozenset(words)) for a, words in held])


def test_an_article_needs_two_words_and_rare_words_count_more() -> None:
    matches = _rows(
        ("1", {0}), ("2", {0, 1}), ("3", {0, 2}), *[(str(n), {1}) for n in range(9, 30)]
    )

    assert rank_by_words(matches, 3) == [(LAW, "3"), (LAW, "2")]
    assert rank_by_words(_rows(("1", {0})), 1) == [(LAW, "1")]


def _words_found(stores: Stores, *held: tuple[str, set[int]]) -> Stores:
    stores.words = _rows(*held)
    return stores


QUESTION = "przedawnienie roszczenia"


def test_words_move_no_article_above_the_first_vector_hits() -> None:
    rows = [_in_force(a, a) for a in "123456"]
    stores = Stores([_match(a, a, 0.9 - int(a) / 100) for a in "12345"], rows)
    _words_found(stores, ("5", {0, 1}), ("6", {0, 1}))

    hits = _search(stores).search(QUESTION, DAY)

    assert [h.version.article for h in hits] == ["1", "2", "3", "5", "6", "4"]
    assert hits[4].similarity is None  # found by its words only


def test_an_uncertain_vector_hit_takes_no_kept_place() -> None:
    doubt = _in_force("1", "1")
    doubt = replace(doubt, version=replace(doubt.version, status=Status.REVIEW))
    rows = [doubt, *[_in_force(a, a) for a in "2345"]]
    stores = Stores([_match(a, a, 0.9 - int(a) / 100) for a in "12345"], rows)
    _words_found(stores, ("5", {0, 1}))

    hits = _search(stores).search(QUESTION, DAY)

    assert [h.version.article for h in hits] == ["1", "2", "3", "4", "5"]


class Down(Stores):
    def embed_query(self, query: str) -> list[float]:
        raise SearchSourceError("down")


def test_the_words_answer_when_the_vectors_are_down() -> None:
    stores = _words_found(Down([], [_in_force("3", "c")]), ("3", {0, 1}))

    assert [h.version.article for h in _search(stores).search(QUESTION, DAY)] == ["3"]


def test_vectors_down_and_no_word_hit_is_not_an_empty_result() -> None:
    with pytest.raises(SearchSourceError):
        _search(Down([], [])).search(QUESTION, DAY)


def test_a_named_article_survives_vectors_that_are_down() -> None:
    stores = Down([], [_row(CIVIL, "118")])
    stores.stored = stores.covered = [CIVIL]

    assert _found(stores, "art. 118 KC") == [(CIVIL, "118", 1.0)]


@pytest.mark.parametrize("query", ["pytanie", "art. 118 KC"])  # a near and a named hit
def test_a_hit_keeps_how_the_next_wording_starts(query: str) -> None:
    row = replace(_row(CIVIL, "118"), next_start=StartBasis.UNKNOWN)
    stores = _laws([row], [WordingMatch(CIVIL, "118", content_hash("t"), 0.8)])

    (hit,) = _search(stores).search(query, DAY)

    assert hit.next_start == StartBasis.UNKNOWN


def test_wording_places_skips_blank_text_and_keeps_the_later_place() -> None:
    old = ArticleVersion(
        "1", 0, date(2019, 1, 1), date(2020, 1, 1), "a", Status.VERIFIED, location="Dział I"
    )
    new = replace(old, position=1, valid_from=date(2021, 1, 1), location="Dział II")
    blank = replace(old, article="2", text="  ")

    assert wording_places("DU/2000/1", [new, old, blank]) == {
        ("DU/2000/1", "1", content_hash("a")): "Dział II"
    }


def _limitation_words(stores: Stores) -> list[tuple[str, ...]]:
    """Let the word ranking find article 118, and record what it was asked for."""
    asked: list[tuple[str, ...]] = []

    def word_matches(words: Sequence[tuple[str, ...]], on: date) -> WordMatches:
        asked.extend(words)
        held = frozenset(n for n, forms in enumerate(words) if "roszczenie" in forms)
        held |= frozenset(n for n, forms in enumerate(words) if "termin" in forms)
        return WordMatches(10, [((CIVIL, "118"), held)] if held else [])

    stores.word_matches = word_matches  # type: ignore[method-assign]
    return asked


def test_an_english_question_reaches_the_words_through_the_glossary() -> None:
    stores = _laws([_row(CIVIL, "118")])
    _limitation_words(stores)

    assert _found(stores, "When does a claim become time-barred?") == [(CIVIL, "118", None)]


def test_the_glossary_words_are_read_before_a_long_question() -> None:
    stores = _laws([_row(CIVIL, "118")])
    asked = _limitation_words(stores)
    question = " ".join(f"w{n}x" for n in range(40)) + " limitation period"

    assert _found(stores, question) == [(CIVIL, "118", None)]
    assert ("termin",) in asked or any("termin" in forms for forms in asked)


def test_the_glossary_answers_when_the_vectors_are_down() -> None:
    stores = _laws([_row(CIVIL, "118")])
    _limitation_words(stores)

    def down(query: str) -> list[float]:
        raise SearchSourceError("down")

    stores.embed_query = down  # type: ignore[method-assign]

    assert _found(stores, "limitation period") == [(CIVIL, "118", None)]
    with pytest.raises(SearchSourceError):
        _search(stores).search("something else entirely", DAY)


_LIMITATION = ("przedawniać", "przedawnić", "przedawnienie")


@pytest.mark.parametrize("verb", ["przedawnia", "przedawniają", "przedawni", "przedawniło"])
def test_the_verb_of_limitation_also_counts_as_its_noun(verb: str) -> None:
    assert question_words(f"roszczenie {verb}")[1] == _LIMITATION


@pytest.mark.parametrize(
    "word", ["przedawnienie", "przedawnienia", "przedawniony", "odrzucić", "roszczenia"]
)
def test_other_words_keep_their_own_base_forms(word: str) -> None:
    assert question_words(word) == [base_forms(word)]


def test_the_verb_beside_its_noun_counts_once() -> None:
    query = "Czy roszczenie się przedawnia? Jaki jest termin przedawnienia?"

    assert question_words(query) == question_words("roszczenie termin przedawnienia")

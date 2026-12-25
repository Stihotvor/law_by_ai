"""The corpus list, the questions and the recall metric of the search evals."""

from collections import Counter
from pathlib import Path

import pytest

from evals.search_corpus import (
    CORPUS_DIR,
    LANGUAGES,
    CorpusError,
    Query,
    Source,
    corpus_file,
    load_queries,
    load_sources,
    load_texts,
    make_chunks,
    recall_at_k,
    recall_by_language,
)

ROW = "| DU/2024/1 | Tytuł | family | https://api.sejm.gov.pl/eli/acts/DU/2024/1 |"


def test_the_list_has_about_50_acts_with_their_own_url() -> None:
    sources = load_sources()
    assert 45 <= len(sources) <= 55
    for source in sources:
        assert source.url == f"https://api.sejm.gov.pl/eli/acts/{source.act}"


def test_each_language_has_20_questions() -> None:
    assert Counter(query.lang for query in load_queries()) == dict.fromkeys(LANGUAGES, 20)


def test_every_expected_act_is_in_the_list() -> None:
    acts = {source.act for source in load_sources()}
    assert all(query.expected <= acts for query in load_queries())


def test_the_languages_ask_the_same_questions() -> None:
    expected = {
        lang: {q.id.removeprefix(f"{lang}-"): q.expected for q in load_queries() if q.lang == lang}
        for lang in LANGUAGES
    }
    assert expected["pl"] == expected["en"] == expected["uk"]


@pytest.mark.skipif(not CORPUS_DIR.is_dir(), reason="the owner has not approved the list yet")
def test_every_act_has_a_text() -> None:
    assert len(load_texts(load_sources())) == len(load_sources())


@pytest.mark.parametrize("table", ["", "| DU/2024/1 | no url |", f"{ROW}\n{ROW}"])
def test_a_bad_table_is_refused(tmp_path: Path, table: str) -> None:
    path = tmp_path / "sources.md"
    path.write_text(table, encoding="utf-8")
    with pytest.raises(CorpusError):
        load_sources(path)


GOOD = '{"id": "a", "lang": "pl", "query": "x", "expected": ["DU/2024/1"]}'


@pytest.mark.parametrize(
    "lines",
    [
        "no json",
        "[]",
        "{}",
        GOOD.replace('"pl"', '"de"'),
        GOOD.replace('"x"', '" "'),
        GOOD.replace('"x"', "1"),
        GOOD.replace('["DU/2024/1"]', "[]"),
        f"{GOOD}\n{GOOD}",
    ],
)
def test_a_bad_question_is_refused(tmp_path: Path, lines: str) -> None:
    path = tmp_path / "queries.jsonl"
    path.write_text(lines, encoding="utf-8")
    with pytest.raises(CorpusError):
        load_queries(path)


def test_texts_are_read_by_act(tmp_path: Path) -> None:
    source = Source("DU/2024/1", "Tytuł", "family", "url")
    corpus_file(source.act, tmp_path).write_text("Art. 1.", encoding="utf-8")
    assert load_texts([source], tmp_path) == {"DU/2024/1": "Art. 1."}


@pytest.mark.parametrize("text", [None, " \n"])
def test_a_missing_or_blank_text_stops_the_eval(tmp_path: Path, text: str | None) -> None:
    if text is not None:
        corpus_file("DU/2024/1", tmp_path).write_text(text, encoding="utf-8")
    with pytest.raises(CorpusError, match="DU/2024/1"):
        load_texts([Source("DU/2024/1", "Tytuł", "family", "url")], tmp_path)


@pytest.mark.parametrize(
    ("ranked", "expected", "recall"),
    [
        (["a", "b", "c"], {"b"}, 1.0),
        (["a", "b", "c"], {"c"}, 0.0),
        (["a", "b", "c"], {"a", "c"}, 0.5),
        (["a", "a", "b"], {"b"}, 1.0),
        ([], {"a"}, 0.0),
    ],
)
def test_recall_counts_expected_acts_in_the_first_k(
    ranked: list[str], expected: set[str], recall: float
) -> None:
    assert recall_at_k(ranked, frozenset(expected), k=2) == recall


def test_recall_refuses_senseless_arguments() -> None:
    with pytest.raises(ValueError, match="expected"):
        recall_at_k(["a"], frozenset())
    with pytest.raises(ValueError, match="k must"):
        recall_at_k(["a"], frozenset({"a"}), k=0)


def test_recall_is_the_mean_of_each_language() -> None:
    a = frozenset({"a"})
    queries = [Query("1", "pl", "x", a), Query("2", "pl", "y", a), Query("3", "uk", "z", a)]
    rankings = {"1": ["a"], "2": ["b"], "3": ["a"]}
    assert recall_by_language(queries, rankings) == {"pl": 0.5, "uk": 1.0}


def test_chunks_carry_their_act_and_place() -> None:
    chunks = make_chunks({"DU/2024/1": "Art. 1. " * 1000, "DU/2024/2": "Art. 1."})
    assert [c.position for c in chunks if c.document_id == "DU/2024/2"] == [0]
    long = [c.position for c in chunks if c.document_id == "DU/2024/1"]
    assert len(long) > 1
    assert long == list(range(len(long)))

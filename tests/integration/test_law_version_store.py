"""The article version store against a real PostgreSQL."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import date

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import ProgrammingError

from core.law_versions.build import ArticleVersion, StartBasis, Status
from core.law_versions.search import InForce, question_words
from plugins.relational_db.law_versions import PostgresLawVersionStore

pytestmark = pytest.mark.integration

LAW = "ZZ/2000/1"
OLD = ArticleVersion("22^1", 0, date(2020, 1, 1), date(2021, 1, 1), "old", Status.VERIFIED)
NEW = ArticleVersion("22^1", 1, date(2021, 1, 1), None, "new", Status.VERIFIED, "art. 1")
UNTIL = date(2022, 1, 1)


@pytest.fixture
def store(postgres_url: str, owner_url: str) -> Iterator[PostgresLawVersionStore]:
    app, owner = create_engine(postgres_url), create_engine(owner_url)
    yield PostgresLawVersionStore(app)
    with owner.begin() as connection:
        connection.execute(text("DELETE FROM law_version WHERE law_key = :law"), {"law": LAW})
    app.dispose()
    owner.dispose()


def test_reads_the_wording_of_a_day(store: PostgresLawVersionStore) -> None:
    assert store.save(LAW, [OLD, NEW], UNTIL)

    assert store.at(LAW, "22^1", date(2020, 12, 31)) == OLD
    assert store.at(LAW, "22^1", date(2021, 1, 1)) == NEW
    assert store.at(LAW, "22^1", UNTIL) == NEW
    assert store.at(LAW, "22^1", date(2019, 12, 31)) is None
    assert store.at(LAW, "22^1", date(2022, 1, 2)) is None
    assert store.at(LAW, "5", date(2021, 1, 1)) is None
    assert (store.known_until() or date.min) >= UNTIL  # other laws may be stored


def test_a_new_build_replaces_the_answer(store: PostgresLawVersionStore) -> None:
    store.save(LAW, [OLD, NEW], UNTIL)
    fixed = replace(NEW, text="fixed", status=Status.REVIEW)

    assert not store.save(LAW, [OLD, NEW], UNTIL)
    assert store.save(LAW, [OLD, fixed], UNTIL)
    assert store.at(LAW, "22^1", UNTIL) == fixed


def test_reads_the_newest_build_with_its_last_day(store: PostgresLawVersionStore) -> None:
    assert store.build(LAW) is None
    store.save(LAW, [OLD], date(2021, 6, 1))
    store.save(LAW, [OLD, NEW], UNTIL)

    versions, known_until = store.build(LAW) or ([], date.min)
    assert sorted(versions, key=lambda v: v.position) == [OLD, NEW]
    assert known_until == UNTIL


def test_an_empty_build_is_refused(store: PostgresLawVersionStore) -> None:
    with pytest.raises(ValueError, match="at least one"):
        store.save(LAW, [], UNTIL)


@pytest.mark.parametrize("sql", ["UPDATE law_version SET content = 'x'", "DELETE FROM law_version"])
def test_the_app_role_cannot_change_rows(postgres_url: str, sql: str) -> None:
    engine = create_engine(postgres_url)
    with pytest.raises(ProgrammingError, match="permission denied"), engine.begin() as connection:
        connection.execute(text(sql))
    engine.dispose()


def test_a_build_that_starts_later_is_refused(store: PostgresLawVersionStore) -> None:
    store.save(LAW, [OLD, NEW], UNTIL)

    with pytest.raises(ValueError, match="starts later"):
        store.save(LAW, [NEW], UNTIL)
    with pytest.raises(ValueError, match="ends earlier"):
        store.save(LAW, [OLD, NEW], date(2021, 6, 1))
    assert store.save(LAW, [OLD, NEW], date(2021, 6, 1), may_retract=True)
    assert store.at(LAW, "22^1", UNTIL) is None


def test_reads_several_articles_of_a_day_from_the_newest_build(
    store: PostgresLawVersionStore,
) -> None:
    store.save(LAW, [OLD, NEW], UNTIL)
    other = replace(OLD, article="5", valid_to=None)
    store.save(LAW, [OLD, replace(NEW, text="fixed"), other], UNTIL)

    found = store.in_force([(LAW, "22^1"), (LAW, "5"), (LAW, "9")], UNTIL)

    assert sorted(found, key=lambda row: row.version.article) == [
        InForce(LAW, replace(NEW, text="fixed"), UNTIL, None),
        InForce(LAW, other, UNTIL, None),
    ]
    assert store.in_force([(LAW, "5")], date(2022, 1, 2)) == []
    assert store.in_force([], UNTIL) == []
    assert sorted(v.text or "" for v in store.newest(LAW)) == ["fixed", "old", "old"]
    assert store.newest("ZZ/2000/9") == []


def test_each_law_is_read_from_its_own_newest_build(
    store: PostgresLawVersionStore, owner_url: str
) -> None:
    other = "ZZ/2001/2"
    try:
        store.save(LAW, [OLD, NEW], UNTIL)
        store.save(other, [OLD], UNTIL)
        store.save(other, [replace(OLD, text="newer")], UNTIL)

        found = store.in_force([(LAW, "22^1"), (other, "22^1")], date(2020, 6, 1))

        assert {(row.law_key, row.version.text) for row in found} == {
            (LAW, "old"),
            (other, "newer"),
        }
    finally:
        owner = create_engine(owner_url)
        with owner.begin() as connection:
            connection.execute(text("DELETE FROM law_version WHERE law_key = :law"), {"law": other})
        owner.dispose()


def test_keeps_the_name_and_the_source_and_lists_the_laws_of_a_day(
    store: PostgresLawVersionStore,
) -> None:
    described = replace(
        OLD, valid_to=None, law_title="Kodeks testowy", location="Tytuł I", printed_in="ZZ/2022/1"
    )
    store.save(LAW, [described], UNTIL)

    assert store.at(LAW, "22^1", UNTIL) == described
    assert (LAW, "Kodeks testowy") in store.laws(UNTIL)
    assert (LAW, "Kodeks testowy") not in store.laws(date(2022, 1, 2))
    assert (LAW, "Kodeks testowy") not in store.laws(date(2019, 12, 31))


def test_an_ended_wording_does_not_count_as_searched(store: PostgresLawVersionStore) -> None:
    store.save(LAW, [OLD], UNTIL)

    assert (LAW, "") in store.laws(date(2020, 12, 31))
    assert (LAW, "") not in store.laws(date(2021, 1, 1))


def test_an_article_with_no_text_does_not_count_as_searched(
    store: PostgresLawVersionStore,
) -> None:
    store.save(LAW, [replace(OLD, valid_to=None, text=None)], UNTIL)

    assert (LAW, "") not in store.laws(UNTIL)


def test_lists_each_loaded_law_from_its_newest_build(store: PostgresLawVersionStore) -> None:
    store.save(LAW, [replace(OLD, law_title="Old title"), NEW], UNTIL)
    renamed = [replace(v, law_title="Title") for v in (OLD, NEW)]
    store.save(LAW, renamed, date(2021, 6, 1), may_retract=True)

    assert [row for row in store.loaded() if row[0] == LAW] == [(LAW, "Title", date(2021, 6, 1))]


def test_the_history_of_an_article_comes_from_the_newest_build(
    store: PostgresLawVersionStore,
) -> None:
    store.save(LAW, [OLD, NEW, replace(NEW, article="5", position=0)], UNTIL)
    fixed = replace(NEW, text="fixed")
    later = date(2023, 1, 1)
    store.save(LAW, [OLD, fixed], later)

    assert store.history(LAW, "22^1") == [
        InForce(LAW, OLD, later, StartBasis.PARSED),
        InForce(LAW, fixed, later, None),
    ]
    assert store.history(LAW, "5") == []


def test_finds_articles_of_the_day_by_their_words(store: PostgresLawVersionStore) -> None:
    old = replace(OLD, text="Roszczenie przedawnia się po dziesięciu latach.")
    new = replace(NEW, text="Termin przedawnienia roszczeń wynosi sześć lat.")
    store.save(LAW, [old, new], UNTIL)
    words = question_words("roszczenia a lata")

    def found(on: date) -> list[frozenset[int]]:
        rows = store.word_matches(words, on).rows
        return [held for (law, _), held in rows if law == LAW]

    assert found(date(2020, 6, 1)) == [frozenset({0, 1})]
    assert found(date(2021, 6, 1)) == [frozenset({0, 1})]
    assert found(date(2019, 6, 1)) == []

    store.save(LAW, [old, replace(new, text="Inny przepis.")], UNTIL)

    assert found(date(2021, 6, 1)) == []  # the newest build only


def test_a_verb_of_limitation_finds_an_article_that_holds_only_the_noun(
    store: PostgresLawVersionStore,
) -> None:
    text = "Termin przedawnienia roszczeń wynosi sześć lat."
    store.save(LAW, [replace(OLD, valid_to=None, text=text)], UNTIL)
    words = question_words("Po ilu latach przedawnia się roszczenie?")

    held = [held for (law, _), held in store.word_matches(words, UNTIL).rows if law == LAW]

    assert held == [frozenset(range(len(words)))]


def test_a_question_with_verb_and_noun_finds_an_article_that_holds_only_the_verb(
    store: PostgresLawVersionStore,
) -> None:
    text = "Roszczenie przedawnia się."
    store.save(LAW, [replace(OLD, valid_to=None, text=text)], UNTIL)
    words = question_words("Czy roszczenie się przedawnia? Termin przedawnienia?")

    held = [held for (law, _), held in store.word_matches(words, UNTIL).rows if law == LAW]

    assert [len(found) for found in held] == [2]


@pytest.mark.parametrize(
    ("following", "expected"),
    [
        (replace(NEW, start_basis=StartBasis.PARSED), StartBasis.PARSED),
        (replace(NEW, start_basis=StartBasis.UNKNOWN), StartBasis.UNKNOWN),
        (replace(NEW, text=None, start_basis=StartBasis.UNKNOWN), None),
        (replace(NEW, valid_from=date(2021, 6, 1)), None),
    ],
)
def test_says_how_the_start_of_the_next_wording_is_known(
    store: PostgresLawVersionStore, following: ArticleVersion, expected: StartBasis | None
) -> None:
    store.save(LAW, [OLD, following], UNTIL)

    (row,) = store.in_force([(LAW, "22^1")], date(2020, 6, 1))

    assert row.next_start == expected


def test_the_next_wording_of_an_older_build_does_not_count(
    store: PostgresLawVersionStore,
) -> None:
    # A newer build without the next wording must not borrow the one of the older build.
    store.save(LAW, [OLD, NEW], UNTIL)
    store.save(LAW, [OLD], UNTIL)

    (row,) = store.in_force([(LAW, "22^1")], date(2020, 6, 1))

    assert row.next_start is None


def test_lists_the_wordings_to_review_of_the_newest_build(
    store: PostgresLawVersionStore,
) -> None:
    def row(article: str, status: Status, doubt: str = "") -> ArticleVersion:
        return replace(NEW, article=article, position=0, status=status, doubt=doubt)

    store.save(LAW, [row("99", Status.REVIEW, "gone")], UNTIL)
    build = [
        row("10", Status.REVIEW, "why"),
        row("2a", Status.REVIEW),
        replace(OLD, article="2", status=Status.REVIEW),
        replace(row("2", Status.VERIFIED), position=1),
        row("3", Status.UNVERIFIED),
        row("2^1", Status.REVIEW),
    ]

    assert store.save(LAW, build, UNTIL)
    assert not store.save(LAW, build, UNTIL)

    mine = [item for item in store.under_review() if item.law_key == LAW]
    assert [item.version.article for item in mine] == ["2", "2^1", "2a", "10"]
    assert mine[0].next_start is StartBasis.PARSED
    assert mine[-1].version.doubt == "why"
    build[0] = replace(build[0], doubt="another")
    assert store.save(LAW, build, UNTIL)


def test_lists_the_articles_of_a_day_in_the_order_of_the_law(
    store: PostgresLawVersionStore,
) -> None:
    base = replace(NEW, valid_to=None, position=0, location="Tytuł I")
    store.save(LAW, [replace(base, article="old")], UNTIL)
    build = [
        replace(base, article="22a"),
        replace(base, article="3"),
        replace(base, article="22^1", location=""),
        replace(base, article="22"),
        replace(base, article="4", text=None),
        replace(base, article="5", text=None, status=Status.REVIEW),
        replace(base, article="6", valid_from=date(2021, 6, 1)),
        replace(base, article="7", valid_to=date(2021, 3, 1)),
    ]
    store.save(LAW, build, UNTIL)

    assert store.contents(LAW, date(2021, 3, 1)) == [
        ("3", "Tytuł I"),
        ("5", "Tytuł I"),
        ("22", "Tytuł I"),
        ("22^1", ""),
        ("22a", "Tytuł I"),
    ]
    assert store.contents(LAW, date(2022, 1, 2)) == []
    assert store.contents(LAW, date(2020, 12, 31)) == []

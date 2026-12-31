"""The dated answer: what the model reads, and when its text is dropped."""

from dataclasses import replace
from datetime import date

import pytest

from agents.law_versions.answer import MAX_SOURCES, Step, Unwritten, answer_on_date
from core.law_versions.build import ArticleVersion, Status
from core.law_versions.search import InForce, LawHit
from core.llm.errors import LLMError, LLMNotConfiguredError

ON = date(2023, 5, 1)


def _hit(article: str, status: Status = Status.VERIFIED) -> LawHit:
    version = ArticleVersion(article, 0, date(2020, 1, 1), None, f"text {article}", status)
    return LawHit("DU/1964/93", version, date(2024, 1, 1), 0.9, None)


class Search:
    def __init__(self, *hits: LawHit) -> None:
        self.hits = list(hits)
        self.stored: dict[tuple[str, str], InForce] = {}
        self.asked: list[list[tuple[str, str]]] = []

    def store(self, article: str, text: str | None, status: Status = Status.VERIFIED) -> None:
        version = ArticleVersion(article, 0, date(2020, 1, 1), None, text, status)
        self.stored[("DU/1964/93", article)] = InForce(
            "DU/1964/93", version, date(2024, 1, 1), None
        )

    def search(self, query: str, on: date, *, limit: int = 10) -> list[LawHit]:
        return self.hits[:limit]

    def read(self, articles: list[tuple[str, str]], on: date) -> list[InForce]:
        self.asked.append(articles)
        return [self.stored[ref] for ref in articles if ref in self.stored]


class Writer:
    def __init__(self, reply: str | Exception = "Yes [1].") -> None:
        self.reply = reply
        self.sent: list[dict[str, str]] = []

    def chat(self, agent_name: str, messages: list[dict[str, str]]) -> str:
        self.sent = messages
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def test_writes_from_certain_wordings_only() -> None:
    hits = [_hit("1", Status.REVIEW), *(_hit(str(n)) for n in range(2, 8))]
    writer, steps = Writer("Yes [1, 2]."), []

    result = answer_on_date(Search(*hits), writer, "Q?", ON, "uk", steps.append)

    assert result.text == "Yes [1, 2]."
    assert result.hits == tuple(hits[:6])
    assert result.sources == tuple(hits[1 : 1 + MAX_SOURCES])
    assert steps == [Step.SEARCHING, Step.WRITING]
    prompt = writer.sent[1]["content"]
    assert "text 1\n" not in prompt
    assert "text 2" in prompt
    assert prompt.endswith("Write the answer in Ukrainian.")


@pytest.mark.parametrize(
    ("hits", "writer", "question", "why"),
    [
        ([_hit("1")], None, "Q?", Unwritten.OFF),
        ([_hit("1")], Writer(), "Should I sue my landlord?", Unwritten.ADVICE),
        ([_hit("1", Status.REVIEW)], Writer(), "Q?", Unwritten.UNCERTAIN),
        ([_hit("1")], Writer(LLMError("x")), "Q?", Unwritten.FAILED),
        ([_hit("1")], Writer(LLMNotConfiguredError("x")), "Q?", Unwritten.FAILED),
        ([_hit("1")], Writer("Yes."), "Q?", Unwritten.UNCITED),
        ([_hit("1")], Writer("Yes [2]."), "Q?", Unwritten.UNCITED),
        ([_hit("1")], Writer("[1] " + "a" * 2000), "Q?", Unwritten.UNCITED),
    ],
)
def test_keeps_the_quotes_without_a_text(
    hits: list[LawHit], writer: Writer | None, question: str, why: Unwritten
) -> None:
    result = answer_on_date(Search(*hits), writer, question, ON, "pl")

    assert (result.hits, result.text, result.unwritten) == (tuple(hits), None, why)


def test_nothing_found_asks_no_model() -> None:
    writer = Writer()

    assert answer_on_date(Search(), writer, "Q?", ON, "pl").hits == ()
    assert writer.sent == []


def test_refuses_an_unknown_language() -> None:
    with pytest.raises(ValueError, match="language"):
        answer_on_date(Search(), None, "Q?", ON, "de")


def _with_text(article: str, text: str) -> LawHit:
    version = ArticleVersion(article, 0, date(2020, 1, 1), None, text, Status.VERIFIED)
    return LawHit("DU/1964/93", version, date(2024, 1, 1), 0.9, None)


def test_follows_references_for_two_hops() -> None:
    search = Search(_with_text("1", "Zob. art. 2 i art. 9 oraz art. 1."))
    search.store("2", "Por. art. 3.", Status.REVIEW)
    search.store("3", "Zob. art. 4.")
    search.store("9", None)
    steps: list[Step] = []
    writer = Writer("Yes [1].")

    result = answer_on_date(search, writer, "Q?", ON, "en", steps.append)

    assert [(x.wording.version.article, x.via_article) for x in result.linked] == [
        ("2", "1"),
        ("3", "2"),
    ]
    assert [h.version.article for h in result.sources] == ["1"]
    assert steps == [Step.SEARCHING, Step.FOLLOWING, Step.FOLLOWING, Step.WRITING]


def test_stops_at_the_limit_of_referred_articles() -> None:
    search = Search(_with_text("1", "art. 2-20"))
    for number in range(2, 21):
        search.store(str(number), "art. 100")

    result = answer_on_date(search, None, "Q?", ON, "en")

    assert len(result.linked) == 6
    assert len(search.asked) == 1


def test_the_model_reads_nothing_reached_only_through_a_doubtful_wording() -> None:
    doubtful = _with_text("1", "art. 5")
    doubtful = replace(doubtful, version=replace(doubtful.version, status=Status.REVIEW))
    search = Search(doubtful, _with_text("2", "Tekst."))
    search.store("5", "art. 6")
    search.store("6", "Tekst.")

    result = answer_on_date(search, Writer(), "Q?", ON, "en")

    assert [x.wording.version.article for x in result.linked] == ["5", "6"]
    assert [h.version.article for h in result.sources] == ["2"]


def test_the_model_reads_two_referred_wordings_at_most() -> None:
    search = Search(_with_text("1", "art. 5-8"))
    for number in ("5", "6", "7", "8"):
        search.store(number, "Tekst.")

    result = answer_on_date(search, Writer(), "Q?", ON, "en")

    assert [h.version.article for h in result.sources] == ["1", "5", "6"]


def test_a_certain_route_counts_beside_a_doubtful_one() -> None:
    doubtful = _with_text("1", "art. 5")
    doubtful = replace(doubtful, version=replace(doubtful.version, status=Status.REVIEW))
    search = Search(doubtful, _with_text("2", "art. 5"))
    search.store("5", "Tekst.")

    result = answer_on_date(search, Writer(), "Q?", ON, "en")

    assert [h.version.article for h in result.sources] == ["2", "5"]


def test_keeps_up_to_fifteen_articles_and_shows_six_first() -> None:
    hits = [_hit(str(n)) for n in range(1, 21)]

    result = answer_on_date(Search(*hits), None, "Q?", ON, "pl")

    assert result.hits == tuple(hits[:6])
    assert result.more == tuple(hits[6:15])


def test_a_referred_article_is_not_listed_again_among_the_more() -> None:
    first = _with_text("1", "Zob. art. 7.")
    hits = [first, *(_hit(str(n)) for n in range(2, 9))]
    search = Search(*hits)
    search.store("7", "Tekst.")

    result = answer_on_date(search, None, "Q?", ON, "pl")

    assert [x.wording.version.article for x in result.linked] == ["7"]
    assert [h.version.article for h in result.more] == ["8"]

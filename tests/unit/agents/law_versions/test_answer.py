"""The dated answer: what the model reads, and when its text is dropped."""

from datetime import date

import pytest

from agents.law_versions.answer import MAX_SOURCES, Step, Unwritten, answer_on_date
from core.law_versions.build import ArticleVersion, Status
from core.law_versions.search import LawHit
from core.llm.errors import LLMError, LLMNotConfiguredError

ON = date(2023, 5, 1)


def _hit(article: str, status: Status = Status.VERIFIED) -> LawHit:
    version = ArticleVersion(article, 0, date(2020, 1, 1), None, f"text {article}", status)
    return LawHit("DU/1964/93", version, date(2024, 1, 1), 0.9)


class Search:
    def __init__(self, *hits: LawHit) -> None:
        self.hits = list(hits)

    def search(self, query: str, on: date, *, limit: int = 10) -> list[LawHit]:
        return self.hits[:limit]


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

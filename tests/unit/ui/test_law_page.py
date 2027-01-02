"""Law on a date page: the form, the quota, and what is shown. No database and no model."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from fakes.valkey import FakeRedis
from streamlit.testing.v1 import AppTest

from core.law_versions.build import ArticleVersion, StartBasis, Status
from core.law_versions.search import InForce, LawHit

PAGE = str(Path(__file__).resolve().parents[3] / "src" / "ui" / "views" / "law.py")
UNTIL = date(2024, 1, 1)


def _hit(article: str, status: Status, basis: StartBasis = StartBasis.PARSED) -> LawHit:
    version = ArticleVersion(
        article, 0, date(2020, 1, 1), date(2025, 1, 1), f"text {article}", status, "", basis
    )
    return LawHit(
        "DU/1964/93", replace(version, law_title="Kodeks cywilny"), UNTIL, 0.9, StartBasis.PARSED
    )


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    monkeypatch.delenv("LAW_ANSWERS_WRITTEN", raising=False)
    monkeypatch.delenv("ASK_QUESTIONS_MAX", raising=False)
    store, search, llm = MagicMock(), MagicMock(), MagicMock()
    store.law_version_store.return_value.known_until.return_value = UNTIL
    search.search.return_value = [
        _hit("1", Status.VERIFIED),
        _hit("2", Status.REVIEW, StartBasis.UNKNOWN),
    ]
    search.read.return_value = []
    store.law_version_store.return_value.laws.return_value = [("DU/1964/93", "Kodeks cywilny")]
    store.law_version_store.return_value.loaded.return_value = [
        ("DU/1964/93", "Kodeks cywilny", UNTIL)
    ]
    llm.__enter__.return_value = llm
    llm.chat.return_value = "Written [1]."
    with (
        patch("ui.components.auth.get_current_user", return_value={"id": "u1"}),
        patch("ui.components.auth.get_store", return_value=store),
        patch("ui.components.auth.get_redis", return_value=FakeRedis()),
        patch("ui.search_service.get_law_search", return_value=search),
        patch("core.llm.client.LLMClient", return_value=llm),
    ):
        yield SimpleNamespace(store=store, search=search, llm=llm)


def _ask(question: str = "Who inherits?", on: date | None = date(2023, 5, 1)) -> AppTest:
    at = AppTest.from_file(PAGE, default_timeout=30).run()
    at.text_area[0].input(question)
    if on is not None:
        at.date_input[0].set_value(on)
    return at.button[0].click().run()


def _texts(at: AppTest) -> list[str]:
    return [t.value for t in at.text]


def test_shows_the_dated_articles_without_a_model(world: SimpleNamespace) -> None:
    at = _ask()

    assert not at.exception
    texts = _texts(at)
    assert "text 1" in texts
    assert "Art. 2, DU/1964/93" in texts
    assert "In force from 2020-01-01 to 2024-12-31" in texts
    assert "In force already on 2020-01-01 to 2024-12-31" in texts
    assert [w.value for w in at.warning] == ["This wording is not certain and needs a check."]
    world.llm.chat.assert_not_called()


def test_writes_a_text_when_allowed(
    world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LAW_ANSWERS_WRITTEN", "true")

    at = _ask()

    assert not at.exception
    assert "Written [1]." in _texts(at)
    assert "[1] Art. 1, DU/1964/93" in _texts(at)


def test_says_why_there_is_no_text(world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAW_ANSWERS_WRITTEN", "true")
    world.llm.chat.return_value = "Uncited."

    at = _ask()

    assert "did not cite" in at.warning[0].value
    assert "Uncited." not in _texts(at)


def test_nothing_found(world: SimpleNamespace) -> None:
    world.search.search.return_value = []

    assert any("No article close" in t for t in _texts(_ask()))


@pytest.mark.parametrize(("question", "on"), [("  ", date(2023, 5, 1)), ("Q?", None)])
def test_needs_a_question_and_a_date(world: SimpleNamespace, question: str, on: date) -> None:
    at = _ask(question, on)

    assert at.error[0].value.startswith("Enter a question")
    world.search.search.assert_not_called()


def test_search_failure_shows_a_fixed_text(world: SimpleNamespace) -> None:
    world.search.search.side_effect = RuntimeError("secret")

    at = _ask()

    assert [e.value for e in at.error] == ["The law texts cannot be searched now. Try again later."]


def test_quota_stops_the_search(world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ASK_QUESTIONS_MAX", "1")
    at = _ask()

    at = at.button[0].click().run()

    assert at.error[0].value.startswith("Too many questions")
    assert world.search.search.call_count == 1


def test_quota_failure_refuses(world: SimpleNamespace) -> None:
    with patch("core.security.actor_throttle.ActorThrottle.hit", side_effect=OSError):
        at = _ask()

    assert at.error[0].value.startswith("Questions are not available")
    world.search.search.assert_not_called()


@pytest.mark.parametrize(
    ("known", "shown"), [(None, "No law texts with dates"), (OSError, "cannot be searched")]
)
def test_no_versions_or_no_database(world: SimpleNamespace, known: Any, shown: str) -> None:
    reader = world.store.law_version_store.return_value.known_until
    reader.return_value = known
    reader.side_effect = known

    at = AppTest.from_file(PAGE, default_timeout=30).run()

    assert any(shown in e.value for e in [*at.text, *at.error])
    assert len(at.button) == 0


def test_shows_the_referred_articles(world: SimpleNamespace) -> None:
    first = _hit("1", Status.VERIFIED)
    world.search.search.return_value = [
        replace(first, version=replace(first.version, text="See art. 5."))
    ]
    version = ArticleVersion("5", 0, date(2020, 1, 1), None, "text five", Status.VERIFIED)
    world.search.read.return_value = [InForce("DU/1964/93", version, UNTIL, None)]

    at = _ask()

    assert not at.exception
    assert "Referred to by Art. 1, DU/1964/93" in _texts(at)
    assert "text five" in _texts(at)


def test_each_article_says_what_it_is_and_where_to_read_it(world: SimpleNamespace) -> None:
    printed = replace(
        _hit("1", Status.VERIFIED).version,
        law_title="Kodeks cywilny",
        location="Księga TRZECIA / Tytuł VI",
        printed_in="DU/2024/1061",
        source="DU/2023/1615 art. 1 pkt 2",
    )
    recent = replace(
        _hit("2", Status.UNVERIFIED).version, source="DU/2025/1 art. 1; DU/2025/2 art. 3"
    )
    world.search.search.return_value = [
        LawHit("DU/1964/93", printed, UNTIL, 0.9, None),
        LawHit("DU/1964/93", recent, UNTIL, 0.8, None),
    ]

    at = _ask()

    texts = _texts(at)
    assert "Kodeks cywilny" in texts
    assert "Księga TRZECIA / Tytuł VI" in texts
    assert "Wording set by DU/2023/1615 art. 1 pkt 2" in texts
    assert "Searched only: Kodeks cywilny. Other laws may apply." in texts
    # "Open in new tab" leads to this app; the others lead to the Sejm.
    links = [e.proto.url for e in at.get("link_button") if not e.proto.url.startswith("?")]
    acts = "https://api.sejm.gov.pl/eli/acts/"
    assert links == [
        f"{acts}DU/2024/1061/text.html",
        f"{acts}DU/2024/1061/text.pdf",
        f"{acts}DU/2025/2/text.html",
        f"{acts}DU/2025/2/text.pdf",
    ]
    assert [c.value for c in at.caption][-2:] == [
        "Consolidated text DU/2024/1061",
        "Amending act DU/2025/2. No consolidated text loaded has this wording.",
    ]


def _actions(at: AppTest) -> list[tuple[str, str, str]]:
    """``(label, kind, address)`` of every button and link of the result, in page order."""
    found = []
    for element in at.main:
        if element.type in ("button", "link_button"):
            proto = element.proto
            found.append((proto.label, proto.type, getattr(proto, "url", "")))
    return found


def test_a_card_has_two_buttons_and_three_links(world: SimpleNamespace) -> None:
    world.search.search.return_value = [_hit("1", Status.VERIFIED)]

    at = _ask()

    act = "https://api.sejm.gov.pl/eli/acts/DU/1964/93/text"
    address = "?law=DU%2F1964%2F93&article=1&date=2023-05-01"
    card = _actions(at)
    assert card[-5:] == [
        ("Show history", "secondary", ""),
        ("Open official text (Sejm)", "secondary", f"{act}.html"),
        ("Open in new tab", "tertiary", address),
        ("Copy address", "tertiary", ""),
        ("Open PDF", "tertiary", f"{act}.pdf"),
    ]
    assert "Local version" not in [label for label, _, _ in card]


def test_a_wording_with_no_recorded_act_has_no_official_actions(world: SimpleNamespace) -> None:
    hit = _hit("1", Status.VERIFIED)
    world.search.search.return_value = [replace(hit, version=replace(hit.version, law_title=""))]

    at = _ask()

    labels = [label for label, _, _ in _actions(at)]
    assert labels[-3:] == ["Show history", "Open in new tab", "Copy address"]
    assert "Open official text (Sejm)" not in labels


def test_nothing_found_still_says_what_was_searched(world: SimpleNamespace) -> None:
    world.search.search.return_value = []
    world.store.law_version_store.return_value.laws.return_value = [("DU/1964/93", "")]

    at = _ask()

    assert "Searched only: Kodeks cywilny. Other laws may apply." in _texts(at)


def test_another_user_sees_no_earlier_result(world: SimpleNamespace) -> None:
    at = _ask()

    with patch("ui.components.auth.get_current_user", return_value={"id": "u2"}):
        at.run()

    assert "text 1" not in _texts(at)


def test_an_unreadable_list_of_laws_shows_no_result(world: SimpleNamespace) -> None:
    world.store.law_version_store.return_value.laws.side_effect = RuntimeError("down")

    at = _ask()

    assert [e.value for e in at.error] == ["The law texts cannot be searched now. Try again later."]
    assert "text 1" not in _texts(at)
    world.search.search.assert_not_called()


def test_a_wording_built_earlier_claims_no_official_text(world: SimpleNamespace) -> None:
    old = replace(_hit("1", Status.VERIFIED).version, law_title="")
    world.search.search.return_value = [LawHit("DU/1964/93", old, UNTIL, 0.9, None)]

    at = _ask()

    assert [b.proto.label for b in at.get("link_button")] == ["Open in new tab"]
    assert at.caption[-1].value == "The official text of this wording is not recorded yet."


def test_an_original_wording_with_no_printing_says_so(world: SimpleNamespace) -> None:
    at = _ask()

    assert at.caption[-1].value == (
        "Original act DU/1964/93. No loaded text prints exactly this wording."
    )
    assert "The law as it read on 2023-05-01." in _texts(at)


def test_show_more_lists_the_rest_without_a_new_search(world: SimpleNamespace) -> None:
    world.search.search.return_value = [_hit(str(n), Status.VERIFIED) for n in range(1, 10)]
    at = _ask()
    assert "text 6" in _texts(at)
    assert "text 7" not in _texts(at)
    assert at.status[0].label == "Articles found: 9, referred to: 0"

    at = next(b for b in at.button if b.label == "Show more (3)").click().run()

    assert not at.exception
    assert "text 9" in _texts(at)
    assert not [b for b in at.button if b.label.startswith("Show more")]
    assert world.search.search.call_count == 1

    at = at.button[0].click().run()  # a new question starts short again
    assert "text 7" not in _texts(at)


def test_no_button_when_there_is_nothing_more(world: SimpleNamespace) -> None:
    assert not [b for b in _ask().button if b.label.startswith("Show more")]


def test_says_which_laws_are_loaded_before_a_question(world: SimpleNamespace) -> None:
    world.store.law_version_store.return_value.loaded.return_value = [
        ("DU/1964/93", "Kodeks cywilny", UNTIL),
        ("DU/1997/553", "", date(2022, 1, 1)),
    ]

    at = AppTest.from_file(PAGE, default_timeout=30).run()

    texts = _texts(at)
    assert "Kodeks cywilny: amendments included up to 2024-01-01" in texts
    assert "DU/1997/553: amendments included up to 2022-01-01" in texts
    assert any("cannot tell which law your question needs" in t for t in texts)


def test_names_the_loaded_laws_left_out_for_the_date(world: SimpleNamespace) -> None:
    world.store.law_version_store.return_value.loaded.return_value = [
        ("DU/1964/93", "Kodeks cywilny", UNTIL),
        ("DU/1997/553", "Kodeks karny", date(2022, 1, 1)),
    ]

    at = _ask()

    assert "Not searched for this date: Kodeks karny." in _texts(at)


def test_no_law_left_out_says_nothing_about_it(world: SimpleNamespace) -> None:
    at = _ask()

    assert not any(t.startswith("Not searched") for t in _texts(at))


def test_a_date_that_no_law_covers_is_refused_without_a_search(world: SimpleNamespace) -> None:
    world.store.law_version_store.return_value.laws.return_value = []

    at = _ask()

    assert [e.value for e in at.error] == ["No loaded law has a wording for this date."]
    world.search.search.assert_not_called()


def test_says_a_listed_law_may_be_partly_searchable(world: SimpleNamespace) -> None:
    note = (
        "A loaded law can be missing from the search, in part or in full, "
        "while its index is not finished."
    )

    assert note in _texts(AppTest.from_file(PAGE, default_timeout=30).run())
    assert _texts(_ask()).count(note) == 2  # the form and the result


@pytest.mark.parametrize(
    ("end", "following", "dates", "said"),
    [
        (None, None, "from 2020-01-01", ""),
        (date(2025, 1, 1), StartBasis.PARSED, "from 2020-01-01 to 2024-12-31", ""),
        (date(2025, 1, 1), StartBasis.CHECKED, "from 2020-01-01 to 2024-12-31", ""),
        (
            date(2025, 1, 1),
            StartBasis.UNKNOWN,
            "from 2020-01-01",
            "found in the text of 2025-01-01",
        ),
        (date(2025, 1, 1), None, "from 2020-01-01", "of 2025-01-01 does not have this article"),
    ],
)
def test_a_card_claims_an_end_date_only_when_it_is_known(
    world: SimpleNamespace,
    end: date | None,
    following: StartBasis | None,
    dates: str,
    said: str,
) -> None:
    hit = _hit("1", Status.VERIFIED)
    world.search.search.return_value = [
        replace(hit, version=replace(hit.version, valid_to=end), next_start=following)
    ]

    texts = _texts(_ask())

    assert f"In force {dates}" in texts
    assert [t for t in texts if "real" in t] == (
        [] if not said else [t for t in texts if said in t]
    )


def test_history_reads_a_missing_article_as_no_next_wording(world: SimpleNamespace) -> None:
    at = _history(
        world,
        _wording(2019, 2021, "ten years"),
        _wording(2021, None, None, basis=StartBasis.UNKNOWN),
    )
    at = _pick(at, 0)

    assert "The text of 2021-01-01 does not have this article. The real end date is not known." in (
        _texts(at)
    )
    assert not any("found in the text of" in t for t in _texts(at))


def _history(world: SimpleNamespace, *versions: ArticleVersion) -> AppTest:
    """Ask, then open the history of art. 1 with the stored *versions*."""
    reader = world.store.law_version_store.return_value.history
    reader.return_value = [InForce("DU/1964/93", v, UNTIL, None) for v in versions]
    at = _ask()
    return at.button(key="law_history:DU/1964/93:1").click().run()


def _wording(
    start: int,
    end: int | None,
    text: str | None,
    status: Status = Status.VERIFIED,
    basis: StartBasis = StartBasis.PARSED,
) -> ArticleVersion:
    until = date(end, 1, 1) if end else None
    return ArticleVersion("1", 0, date(start, 1, 1), until, text, status, "DU/2000/1", basis)


def _marked(at: AppTest) -> list[str]:
    """The comparisons on the page, as HTML."""
    return [e.proto.body for e in at.get("html") if "lbai-diff" in e.proto.body]


def _pick(at: AppTest, wording: int) -> AppTest:
    """Choose a wording in the history window; 0 is the oldest."""
    return at.radio(key="law_wording:DU/1964/93:1").set_value(wording).run()


def _headings(at: AppTest) -> list[str]:
    return [s.value for s in at.subheader]


def test_history_shows_the_dates_and_the_diff_of_neighbours(world: SimpleNamespace) -> None:
    at = _history(
        world,
        _wording(2019, 2021, "ten years"),
        _wording(2021, None, "six years", Status.UNVERIFIED),
    )

    assert not at.exception
    assert _headings(at) == ["In force from 2021-01-01"]
    (marked,) = _marked(at)
    assert "<del>ten</del><ins>six</ins> years" in marked
    assert "Not yet confirmed by a consolidated text." in [w.value for w in at.warning]
    texts = _texts(at)
    assert "Amendments included up to 2024-01-01" in texts
    assert any(t.startswith("The history starts at the first loaded text") for t in texts)
    assert "<del>ten</del><ins>" not in _marked(at.toggle[0].set_value(True).run())[0]
    older = _pick(at, 0)
    assert _headings(older) == ["In force from 2019-01-01 to 2020-12-31"]
    assert not _marked(older)
    assert "ten years" in _texts(older)
    world.search.search.assert_called_once()


def test_history_claims_no_change_date_that_is_not_known(world: SimpleNamespace) -> None:
    at = _history(
        world,
        _wording(2019, 2021, "ten years"),
        _wording(2021, None, "six years", basis=StartBasis.UNKNOWN),
    )

    assert _headings(at) == ["In force already on 2021-01-01"]
    assert any(t.startswith("Difference between the recorded texts") for t in _texts(at))
    older = _pick(at, 0)
    assert _headings(older) == ["In force from 2019-01-01"]
    assert any("found in the text of 2021-01-01" in t for t in _texts(older))


def test_history_shows_a_gap_and_a_closed_end_without_a_diff(world: SimpleNamespace) -> None:
    at = _history(
        world,
        _wording(2019, 2020, "first"),
        _wording(2022, 2023, "again", basis=StartBasis.UNKNOWN),
    )
    unknown = "The text of {} does not have this article. The real end date is not known."

    texts = _texts(at)
    assert "No wording is recorded from 2020-01-01 to 2021-12-31." in texts
    assert unknown.format("2023-01-01") in texts
    assert "again" in texts
    assert not _marked(at)
    assert _headings(at) == ["In force already on 2022-01-01"]
    older = _pick(at, 0)
    assert unknown.format("2020-01-01") in _texts(older)
    assert _headings(older) == ["In force from 2019-01-01"]


@pytest.mark.parametrize(
    ("status", "said"),
    [
        (Status.VERIFIED, "The article was not in the law then, as far as the loaded texts show."),
        (Status.REVIEW, "No text is recorded."),
    ],
)
def test_history_says_a_wording_with_no_text_was_not_in_force(
    world: SimpleNamespace, status: Status, said: str
) -> None:
    at = _history(world, _wording(2019, 2021, None, status), _wording(2021, None, "added"))

    assert "added" in _texts(at)
    at = _pick(at, 0)
    assert _headings(at) == ["No wording from 2019-01-01 to 2020-12-31"]
    assert said in _texts(at)
    assert not _marked(at)
    doubt = any("changes can be missing" in w.value for w in at.warning)
    assert doubt is (status == Status.REVIEW)


def test_history_of_the_same_text_has_no_diff(world: SimpleNamespace) -> None:
    at = _history(world, _wording(2019, 2021, "same"), _wording(2021, None, "same"))

    assert "The text is the same as in the wording before." in _texts(at)
    assert not _marked(at)


@pytest.mark.parametrize(
    ("result", "shown"), [([], "No wording of this article"), (OSError, "cannot be searched")]
)
def test_history_with_nothing_or_no_database(
    world: SimpleNamespace, result: Any, shown: str
) -> None:
    reader = world.store.law_version_store.return_value.history
    reader.return_value = result
    reader.side_effect = result if result is OSError else None
    at = _ask().button(key="law_history:DU/1964/93:1").click().run()

    assert not at.exception
    assert any(shown in e.value for e in [*at.text, *at.error])


@pytest.fixture
def download() -> Iterator[MagicMock]:
    with patch("streamlit.download_button") as button:
        yield button


def _file(download: MagicMock) -> str:
    return download.call_args.kwargs["data"]


def test_download_holds_what_the_page_shows(world: SimpleNamespace, download: MagicMock) -> None:
    world.store.law_version_store.return_value.loaded.return_value = [
        ("DU/1964/93", "Kodeks cywilny", UNTIL),
        ("DU/1997/553", "Kodeks karny", date(2022, 1, 1)),
    ]

    _ask("My secret question?")

    data = _file(download)
    for part in (
        "general information, not legal advice",
        "The law as it read on 2023\\-05\\-01",
        "Searched only: Kodeks cywilny\\. Other laws may apply",
        "Not searched for this date: Kodeks karny",
        "In force from 2020\\-01\\-01 to 2024\\-12\\-31",
        "Amendments included up to 2024\\-01\\-01",
        "```text\ntext 1\n```",
        "**Warning:** This wording is not certain",
        "[Official source](https://api.sejm.gov.pl/eli/acts/DU/1964/93/text.html)",
        "[PDF](https://api.sejm.gov.pl/eli/acts/DU/1964/93/text.pdf)",
    ):
        assert part in data
    assert data.index("text 1") < data.index("text 2")
    assert "secret question" not in data
    assert download.call_args.kwargs["file_name"] == "law-on-2023-05-01.md"


def test_download_is_safe_markdown(world: SimpleNamespace, download: MagicMock) -> None:
    version = replace(
        _hit("1", Status.UNVERIFIED).version,
        law_title="",
        location="<b>[x](y)</b>",
        text="1) one\n```\n# not a heading",
    )
    world.search.search.return_value = [
        LawHit("DU/1964/93", version, UNTIL, 0.9, StartBasis.PARSED)
    ]

    _ask()

    data = _file(download)
    assert "<b>" not in data
    assert "````text\n1) one\n```\n# not a heading\n````" in data
    assert "Not yet confirmed by a consolidated text" in data
    assert "The official text of this wording is not recorded yet" in data
    assert "](https" not in data


def test_download_says_what_it_leaves_out_and_follows_show_more(
    world: SimpleNamespace, download: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LAW_ANSWERS_WRITTEN", "true")
    world.search.search.return_value = [_hit(str(n), Status.VERIFIED) for n in range(1, 10)]
    at = _ask()

    assert "The written answer on the page is not included" in _file(download)
    assert "3 more articles were found and are not in this file" in _file(download)
    assert "Written" not in _file(download).replace("written", "")
    assert "text 7" not in _file(download)

    next(b for b in at.button if b.label == "Show more (3)").click().run()

    assert "text 9" in _file(download)
    assert "more articles" not in _file(download)


def test_download_marks_the_referred_articles(world: SimpleNamespace, download: MagicMock) -> None:
    first = _hit("1", Status.VERIFIED)
    world.search.search.return_value = [
        replace(first, version=replace(first.version, text="See art. 5."))
    ]
    version = ArticleVersion("5", 0, date(2020, 1, 1), None, "text five", Status.VERIFIED)
    world.search.read.return_value = [InForce("DU/1964/93", version, UNTIL, None)]

    _ask()

    assert "Referred to by Art\\. 1, DU/1964/93" in _file(download)
    assert "text five" in _file(download)


def test_no_download_when_nothing_is_found(world: SimpleNamespace, download: MagicMock) -> None:
    world.search.search.return_value = []

    _ask()

    download.assert_not_called()


def test_download_gives_no_end_date_that_is_not_known(
    world: SimpleNamespace, download: MagicMock
) -> None:
    hit = replace(_hit("1", Status.VERIFIED), next_start=None)
    world.search.search.return_value = [hit]

    _ask()

    assert "In force from 2020\\-01\\-01\n" in _file(download)
    assert "The real end date is not known" in _file(download)
    assert "2024\\-12\\-31" not in _file(download)


def _linked(world: SimpleNamespace, **params: str) -> AppTest:
    hit = _hit("22^1", Status.VERIFIED)
    reader = world.store.law_version_store.return_value
    reader.in_force.return_value = [InForce(hit.law_key, hit.version, UNTIL, StartBasis.PARSED)]
    at = AppTest.from_file(PAGE, default_timeout=30)
    for name, value in {
        "law": "DU/1964/93",
        "article": "22^1",
        "date": "2023-05-01",
        **params,
    }.items():
        at.query_params[name] = value
    return at.run()


def test_a_link_shows_the_article_of_that_date(world: SimpleNamespace) -> None:
    at = _linked(world)

    assert not at.exception
    assert "The law as it read on 2023-05-01." in _texts(at)
    assert "text 22^1" in _texts(at)
    world.store.law_version_store.return_value.in_force.assert_called_with(
        [("DU/1964/93", "22^1")], date(2023, 5, 1)
    )
    world.search.search.assert_not_called()


@pytest.mark.parametrize(
    "params",
    [
        {"law": "x"},
        {"article": "1; drop"},
        {"date": "yesterday"},
        {"date": "1900-01-01"},
        {"date": "2999-01-01"},
    ],
)
def test_a_link_with_a_bad_value_is_ignored(world: SimpleNamespace, params: dict[str, str]) -> None:
    at = _linked(world, **params)

    assert not at.exception
    assert not at.error
    assert "text 22^1" not in _texts(at)
    world.store.law_version_store.return_value.in_force.assert_not_called()


def test_a_link_to_no_stored_wording_says_so(world: SimpleNamespace) -> None:
    world.store.law_version_store.return_value.in_force.return_value = []
    at = AppTest.from_file(PAGE, default_timeout=30)
    at.query_params.update({"law": "DU/1964/93", "article": "9", "date": "2023-05-01"})
    at.run()

    assert "No wording of this article is stored for this date." in _texts(at)


def test_a_new_question_drops_the_link(world: SimpleNamespace) -> None:
    at = _linked(world)
    at.text_area[0].input("Who inherits?")
    at.date_input[0].set_value(date(2023, 5, 1))
    next(b for b in at.button if b.label == "Find law").click().run()

    assert not at.exception
    assert not at.query_params
    assert "text 1" in _texts(at)


def test_a_card_gives_its_link(world: SimpleNamespace) -> None:
    at = _ask()
    next(b for b in at.button if b.label == "Copy address").click().run()

    assert "?law=DU%2F1964%2F93&article=1&date=2023-05-01" in [c.value for c in at.code]


def test_a_link_to_an_article_not_in_the_law_then_says_so(world: SimpleNamespace) -> None:
    hit = _hit("9", Status.VERIFIED)
    absent = InForce(hit.law_key, replace(hit.version, text=None), UNTIL, StartBasis.PARSED)
    world.store.law_version_store.return_value.in_force.return_value = [absent]
    at = AppTest.from_file(PAGE, default_timeout=30)
    at.query_params.update({"law": "DU/1964/93", "article": "9", "date": "2023-05-01"})
    at.run()

    assert not at.exception
    assert any("was not in the law then" in text for text in _texts(at))


def _read(
    world: SimpleNamespace, at: AppTest | None = None, on: date = date(2023, 5, 1)
) -> AppTest:
    """Choose the law and the day in the "Read a law" tab."""
    law = world.store.law_version_store.return_value
    law.contents.return_value = [("1", "Tytuł I"), ("2", "")]
    law.in_force.side_effect = lambda keys, _on: [
        InForce(key, _hit(article, Status.VERIFIED).version, UNTIL, StartBasis.PARSED)
        for key, article in keys
    ]
    at = at or AppTest.from_file(PAGE, default_timeout=30).run()
    at.selectbox(key="law_read_law").select("DU/1964/93").run()
    return at.date_input(key="law_read_date").set_value(on).run()


def _open(at: AppTest, article: str = "1") -> AppTest:
    return at.selectbox(key="law_read_article:DU/1964/93").select(article).run()


def test_read_lists_the_articles_with_their_headings(world: SimpleNamespace) -> None:
    at = _read(world)

    assert not at.exception
    assert [t.label for t in at.tabs] == ["Ask a question", "Read a law"]
    box = at.selectbox(key="law_read_article:DU/1964/93")
    assert box.value is None
    assert list(box.options) == ["Art. 1 · Tytuł I", "Art. 2"]
    world.store.law_version_store.return_value.contents.assert_called_with(
        "DU/1964/93", date(2023, 5, 1)
    )
    world.store.law_version_store.return_value.in_force.assert_not_called()


def test_read_opens_an_article_without_a_search_or_a_model(world: SimpleNamespace) -> None:
    at = _open(_read(world))

    assert not at.exception
    assert "The law as it read on 2023-05-01." in _texts(at)
    assert "text 1" in _texts(at)
    assert any(c.value.startswith("Transitional") for c in at.caption)
    world.search.search.assert_not_called()
    world.llm.chat.assert_not_called()


def test_read_and_a_question_can_show_the_same_article(world: SimpleNamespace) -> None:
    at = _open(_read(world))
    at.text_area[0].input("Who inherits?")
    at.date_input[0].set_value(date(2023, 5, 1))
    at = next(b for b in at.button if b.label == "Find law").click().run()

    assert not at.exception
    assert _texts(at).count("text 1") == 2


def test_read_clears_a_linked_article(world: SimpleNamespace) -> None:
    at = _linked(world)

    at = _read(world, at)

    assert not at.query_params
    assert "text 22^1" not in _texts(at)


@pytest.mark.parametrize(
    ("on", "shown"),
    [
        (date(1950, 1, 1), "No wording of this law is stored for this date."),
        (
            date(2024, 1, 1),
            "No wording of this law is stored for this date. "
            "It includes amendments up to 2023-01-01.",
        ),
    ],
)
def test_read_says_when_the_day_has_no_wording(
    world: SimpleNamespace, on: date, shown: str
) -> None:
    law = world.store.law_version_store.return_value
    law.loaded.return_value = [("DU/1964/93", "Kodeks cywilny", date(2023, 1, 1))]
    law.contents.return_value = []
    at = AppTest.from_file(PAGE, default_timeout=30).run()
    at.selectbox(key="law_read_law").select("DU/1964/93").run()
    at.date_input(key="law_read_date").set_value(on).run()

    assert shown in _texts(at)


def test_read_unreadable_list_shows_a_fixed_text(world: SimpleNamespace) -> None:
    world.store.law_version_store.return_value.contents.side_effect = OSError("secret")
    at = AppTest.from_file(PAGE, default_timeout=30).run()
    at.selectbox(key="law_read_law").select("DU/1964/93").run()
    at.date_input(key="law_read_date").set_value(date(2023, 5, 1)).run()

    assert [e.value for e in at.error] == ["The law texts cannot be searched now. Try again later."]


@pytest.mark.parametrize("question", ["", "Q?"])
def test_a_refused_question_keeps_the_read_tab(
    world: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, question: str
) -> None:
    monkeypatch.setenv("ASK_QUESTIONS_MAX", "1")
    at = _ask()
    at.text_area[0].input(question)
    at = next(b for b in at.button if b.label == "Find law").click().run()

    assert at.error
    assert at.selectbox(key="law_read_law")


@pytest.mark.parametrize(
    ("question", "on", "field"),
    [("  ", date(2023, 5, 1), "Question"), ("Q?", None, "Date of the case")],
)
def test_the_missing_field_says_so(
    world: SimpleNamespace, question: str, on: date, field: str
) -> None:
    order = [getattr(n, "label", getattr(n, "value", None)) for n in _ask(question, on).main]

    assert order[order.index("Enter a question and the date of the case.") - 1] == field


def test_history_opens_again_at_the_newest_wording(world: SimpleNamespace) -> None:
    at = _history(world, _wording(2019, 2021, "ten years"), _wording(2021, None, "six years"))
    at = _pick(at, 0)

    at = at.button(key="law_history:DU/1964/93:1").click().run()

    assert _headings(at) == ["In force from 2021-01-01"]

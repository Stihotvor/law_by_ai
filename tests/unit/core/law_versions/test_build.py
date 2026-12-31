from datetime import date

from core.law_versions.amendments import Kind, Operation
from core.law_versions.build import StartBasis, Status, build_versions
from core.law_versions.replay import Replay, Version

SINCE, CHANGE = date(2020, 1, 1), date(2021, 1, 1)


def _replay(failed: str | None = None) -> Replay:
    versions = {
        "22_1": [
            Version("22_1", None, CHANGE, "old"),
            Version("22_1", CHANGE, None, "new", "art. 1"),
        ],
        "5": [Version("5", None, None, "same")],
    }
    op = Operation(Kind.UNPARSED, (("arti", failed or ""),), None, "art. 2", "?")
    return Replay({}, versions, [(op, "instruction not parsed")] if failed else [])


def test_first_wording_starts_at_the_first_text() -> None:
    rows = build_versions("DU/1964/93", _replay(), SINCE, [])

    assert [(r.article, r.position, r.valid_from, r.valid_to, r.text) for r in rows] == [
        ("22^1", 0, SINCE, CHANGE, "old"),
        ("22^1", 1, CHANGE, None, "new"),
        ("5", 0, SINCE, None, "same"),
    ]
    assert {r.status for r in rows} == {Status.VERIFIED}


def test_failed_and_differing_articles_wait_for_review() -> None:
    rows = build_versions("DU/1964/93", _replay(failed="5"), SINCE, ["22_1", "7"])

    assert {r.article: r.status for r in rows} == {
        "22^1": Status.REVIEW,
        "5": Status.REVIEW,
        "7": Status.REVIEW,
    }


def test_without_a_later_text_only_the_first_wording_is_verified() -> None:
    rows = build_versions("DU/1964/93", _replay(), SINCE, None)

    assert [r.status for r in rows] == [Status.VERIFIED, Status.UNVERIFIED, Status.VERIFIED]


def test_a_wording_between_two_texts_is_not_verified() -> None:
    result = _replay()
    result.versions["22_1"] = [
        Version("22_1", None, SINCE.replace(month=6), "a"),
        Version("22_1", SINCE.replace(month=6), CHANGE, "b", "art. 1"),
        Version("22_1", CHANGE, None, "c", "art. 2"),
    ]

    rows = build_versions("DU/1964/93", result, SINCE, [])[:3]

    assert [r.status for r in rows] == [Status.VERIFIED, Status.UNVERIFIED, Status.VERIFIED]
    assert [r.start_basis for r in rows] == [
        StartBasis.UNKNOWN,
        StartBasis.PARSED,
        StartBasis.PARSED,
    ]


def test_a_doubtful_article_keeps_every_reason_once_in_a_fixed_order() -> None:
    result = _replay(failed="5")
    result.failed.append(result.failed[0])

    rows = build_versions("DU/1964/93", result, SINCE, ["5", "7"], printed=["5"])
    doubts = {r.article: r.doubt for r in rows}

    assert doubts["5"] == (
        "art. 2: instruction not parsed; differs from the next consolidated text; "
        "the consolidated text already prints a later replacement"
    )
    assert doubts["7"] == "differs from the next consolidated text"  # only the second text
    assert all(bool(r.doubt) == (r.status is Status.REVIEW) for r in rows)

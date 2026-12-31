import httpx
import pytest

from agents.law_versions import SejmActSource, sejm

HTML = (
    '<div class="unit unit_arti" data-id="arti_1"><h3>1.</h3>'
    '<div class="unit-inner"><div data-template="xText">Treść.</div></div></div>'
)


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sejm._THROTTLE, "wait", lambda: None)


def _source(asked: list[str]) -> SejmActSource:
    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        if request.url.path.endswith("text.html"):
            return httpx.Response(200, text=HTML)
        if request.url.path.endswith("/9"):
            return httpx.Response(404)
        return httpx.Response(200, json={"title": "Ustawa"})

    return SejmActSource(httpx.Client(transport=httpx.MockTransport(handler)))


def test_reads_metadata_and_units_once() -> None:
    asked: list[str] = []
    source = _source(asked)

    assert source.meta("DU/2000/1") == source.meta("DU/2000/1") == {"title": "Ustawa"}
    assert source.units("DU/2000/1")[0].number == "1"
    source.close()

    assert not source._read  # the bytes are given up before the wordings are embedded
    assert asked == [
        "https://api.sejm.gov.pl/eli/acts/DU/2000/1",
        "https://api.sejm.gov.pl/eli/acts/DU/2000/1/text.html",
    ]


def test_refuses_an_error_an_odd_id_and_a_huge_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    source = _source([])

    with pytest.raises(httpx.HTTPStatusError):
        source.meta("DU/2000/9")
    with pytest.raises(ValueError, match="ELI"):
        source.meta("../secret")
    monkeypatch.setattr(sejm, "_MAX_BYTES", 3)
    with pytest.raises(ValueError, match="larger"):
        source.meta("DU/2000/2")


def test_has_a_client_of_its_own() -> None:
    SejmActSource().close()

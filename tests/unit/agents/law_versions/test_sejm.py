from typing import cast

import httpx
import pytest

from agents.law_versions import SejmActSource, sejm
from storage.source_archive import SourceArchive

HTML = (
    '<div class="unit unit_arti" data-id="arti_1"><h3>1.</h3>'
    '<div class="unit-inner"><div data-template="xText">Treść.</div></div></div></html>'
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


class Archive:
    """The part of ``SourceArchive`` that the source uses."""

    def __init__(self) -> None:
        self.files: dict[str, tuple[bytes, str]] = {}

    def holds(self, address: str, changed: str) -> bool:
        return self.read(address, changed) is not None

    def read(self, address: str, changed: str) -> bytes | None:
        content, saved = self.files.get(address, (None, ""))
        return content if changed and saved == changed else None

    def save(self, address: str, content: bytes, changed: str) -> None:
        self.files[address] = (content, changed)


ACT = "https://api.sejm.gov.pl/eli/acts/DU/2000/1"


def _archived(
    archive: Archive, asked: list[str], meta: dict[str, object], pdf: int = 200
) -> SejmActSource:
    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path.removeprefix("/eli/acts/DU/2000/1"))
        if request.url.path.endswith("text.html"):
            return httpx.Response(200, text=HTML)
        if request.url.path.endswith("text.pdf"):
            return httpx.Response(pdf, content=b"%PDF-1.7\n%%EOF\n")
        return httpx.Response(200, json=meta)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    return SejmActSource(client, cast(SourceArchive, archive))


def test_a_text_is_downloaded_again_only_after_a_change() -> None:
    archive, asked = Archive(), []
    meta = {"textHTML": True, "textPDF": True, "changeDate": "2026-01-01"}

    for changed in ("2026-01-01", "2026-01-01", "2026-03-03"):
        source = _archived(archive, asked, {**meta, "changeDate": changed})
        assert source.units("DU/2000/1")[0].number == "1"
        assert source.units("DU/2000/1")[0].number == "1"
        source.close()

    assert asked == ["", "/text.html", "", "", "/text.html"]
    assert set(archive.files) == {ACT, f"{ACT}/text.html"}


def test_keeps_the_pdf_of_an_act_with_no_web_text_once() -> None:
    archive, asked = Archive(), []
    meta = {"textHTML": False, "textPDF": True, "changeDate": "2026-01-01"}

    for _ in range(2):
        _archived(archive, asked, meta).meta("DU/2000/1")

    assert asked == ["", "/text.pdf", ""]
    assert archive.files[f"{ACT}/text.pdf"] == (b"%PDF-1.7\n%%EOF\n", "2026-01-01")


def test_a_pdf_that_cannot_be_read_stops_nothing(caplog: pytest.LogCaptureFixture) -> None:
    archive = Archive()

    meta = _archived(archive, [], {"textPDF": True, "changeDate": "a"}, pdf=404).meta("DU/2000/1")

    assert meta["textPDF"]
    assert set(archive.files) == {ACT}
    assert "PDF not kept" in caplog.text


@pytest.mark.parametrize("page", ["", "<html>Error</html>", HTML.removesuffix("</html>")])
def test_a_page_that_is_not_a_whole_act_is_not_kept(
    page: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(globals(), "HTML", page)
    archive = Archive()

    _archived(archive, [], {"textHTML": True, "changeDate": "a"}).units("DU/2000/1")

    assert set(archive.files) == {ACT}


@pytest.mark.parametrize("body", [b"<html>Error</html>", b"%PDF-1.7\ncut off"])
def test_an_answer_that_is_not_a_whole_pdf_is_not_kept(body: bytes) -> None:
    archive = Archive()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("text.pdf"):
            return httpx.Response(200, content=body)
        return httpx.Response(200, json={"textPDF": True, "changeDate": "a"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    SejmActSource(client, cast(SourceArchive, archive)).meta("DU/2000/1")

    assert set(archive.files) == {ACT}


def test_a_broken_archive_stops_nothing(caplog: pytest.LogCaptureFixture) -> None:
    class Broken(Archive):
        def read(self, address: str, changed: str) -> bytes | None:
            raise OSError("down")

        def save(self, address: str, content: bytes, changed: str) -> None:
            raise OSError("down")

    source = _archived(Broken(), [], {"textHTML": True, "changeDate": "a"})

    assert source.units("DU/2000/1")[0].number == "1"
    assert "source file not kept" in caplog.text
    assert "source archive not read" in caplog.text


def test_a_page_with_bytes_that_are_not_utf8_is_not_kept() -> None:
    archive = Archive()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("text.html"):
            return httpx.Response(200, content=b"\xff" + HTML.encode())
        return httpx.Response(200, json={"textHTML": True, "changeDate": "a"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(UnicodeDecodeError):
        SejmActSource(client, cast(SourceArchive, archive)).units("DU/2000/1")

    assert set(archive.files) == {ACT}

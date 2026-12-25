"""The corpus download: only the consolidated text, and never a second time."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import httpx
import pytest

from evals.search_corpus import CorpusError, Source, corpus_file

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "fetch_eval_corpus.py"
SOURCE = Source("DU/2024/1", "Tytuł", "family", "https://api.sejm.gov.pl/eli/acts/DU/2024/1")
TEXTS = [{"type": "O", "fileName": "first.pdf"}, {"type": "U", "fileName": "now.pdf"}]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("fetch_eval_corpus", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


fc = _load()


class _Parser:
    def parse(self, data: bytes) -> str:
        return data.decode()


def _client(texts: list[dict[str, str]], paths: list[str]) -> httpx.Client:
    def answer(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path.endswith(".pdf"):
            return httpx.Response(200, content=b"Art. 1.")
        return httpx.Response(200, json={"texts": texts})

    return httpx.Client(transport=httpx.MockTransport(answer))


def test_the_consolidated_text_is_written_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fc, "PdfParser", _Parser)
    paths: list[str] = []
    with _client(TEXTS, paths) as client:
        assert fc.fetch_all(client, [SOURCE], tmp_path, pause=0) == 1
        assert fc.fetch_all(client, [SOURCE], tmp_path, pause=0) == 0
    assert corpus_file(SOURCE.act, tmp_path).read_text() == "Art. 1.\n"
    assert paths == ["/eli/acts/DU/2024/1", "/eli/acts/DU/2024/1/text/U/now.pdf"]


def test_an_act_without_a_consolidated_text_is_an_error(tmp_path: Path) -> None:
    with _client(TEXTS[:1], []) as client, pytest.raises(CorpusError, match="DU/2024/1"):
        fc.fetch_all(client, [SOURCE], tmp_path, pause=0)
    assert not list(tmp_path.iterdir())

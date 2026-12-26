"""The embedding eval: ranking, the choice of a model, and a whole run with a fake server."""

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest
from fakes.embeddings import embedding_server

from core.chunks import DocumentChunk
from evals.search_corpus import corpus_file, load_sources

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "eval_embeddings.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("eval_embeddings", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ev = _load()


def _result(model: str, pl: float, en: float, uk: float, ram: float = 500.0) -> object:
    return ev.ModelResult(model, 768, ram, 10, {"pl": pl, "en": en, "uk": uk})


def test_the_nearest_chunk_comes_first_whatever_its_length() -> None:
    chunks = [DocumentChunk(act, 0, 0, 1, "x", act) for act in ("a", "b")]
    found = ev.nearest([5.0, 0.0], chunks, [[0.0, 1.0], [1.0, 0.0]])
    assert [(c.act, c.similarity) for c in found.chunks] == [("b", 1.0), ("a", 0.0)]


def test_a_long_act_does_not_push_the_other_acts_out() -> None:
    chunks = [DocumentChunk("long", n, 0, 1, "x", "long") for n in range(ev.CANDIDATES)]
    chunks.append(DocumentChunk("short", 0, 0, 1, "x", "short"))
    found = ev.nearest([1.0, 0.0], chunks, [[1.0, 0.0]] * ev.CANDIDATES + [[0.0, 1.0]])
    assert {c.act for c in found.chunks} == {"long"}
    assert found.acts == ["long", "short"]


def test_a_model_below_the_target_in_one_language_is_not_chosen() -> None:
    assert ev.choose([_result("a", 1.0, 1.0, 0.75)]) is None


def test_the_best_worst_language_wins_and_then_less_memory() -> None:
    results = [
        _result("mean", 1.0, 1.0, 0.80),
        _result("big", 0.9, 0.9, 0.9, ram=900),
        _result("small", 0.9, 0.95, 0.9, ram=400),
    ]
    assert ev.choose(results).model == "small"


def test_the_report_names_a_blocker_when_no_model_is_good() -> None:
    report = ev.render([_result("a", 0.5, 1.0, 1.0)])
    assert "Blocker" in report
    assert "| a | 768 | 10 | 500 | 0.50 | 1.00 | 1.00 |" in report


def test_peak_memory_comes_from_the_process_status(tmp_path: Path) -> None:
    (tmp_path / "7").mkdir()
    status = tmp_path / "7" / "status"
    status.write_text("Name:\tserver\nVmHWM:\t 1000000 kB\n")
    assert ev.peak_ram_mb(7, tmp_path) == 1024.0
    status.write_text("Name:\tkernel\n")
    with pytest.raises(OSError, match="process 7"):
        ev.peak_ram_mb(7, tmp_path)


def test_a_run_and_a_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    for source in load_sources():
        corpus_file(source.act, corpus).write_text(f"Ustawa {source.title}", encoding="utf-8")
    out, report = tmp_path / "out", tmp_path / "report.md"
    with embedding_server(64) as server:
        monkeypatch.setenv("EMBEDDING_BASE_URL", server.base_url)
        monkeypatch.setenv("EMBEDDING_QUERY_PREFIX", "")  # the run sets it; undone after the test
        command = ["run", "--model", "org/fake", "--size", "64", "--ram-mb", "34"]
        command += ["--query-prefix", "Q: ", "--document-prefix", "D: "]
        assert ev.main([*command, "--corpus", str(corpus), "--out", str(out)]) == 0
    assert sum(text.startswith("Q: ") for text in server.texts) == 60
    assert sum(text.startswith("D: ") for text in server.texts) == 53
    saved = json.loads((out / "org%2Ffake.json").read_text())
    assert len(saved["candidates"]) == 60
    assert all(len(found) == ev.CANDIDATES for found in saved["candidates"].values())
    # The fake model compares word stems, so it cannot answer an English question.
    assert ev.main(["report", "--out", str(out), "--report", str(report)]) == 1
    assert "| org/fake | 64 | 53 | 34 |" in report.read_text()
    report.write_text(report.read_text() + "\n## How this run was made\n\nBy hand.\n")
    assert ev.main(["report", "--out", str(out), "--report", str(report)]) == 1
    assert report.read_text().count("## How this run was made\n\nBy hand.\n") == 1


def test_a_missing_corpus_or_result_stops_with_a_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = ["run", "--model", "m", "--size", "8", "--ram-mb", "1", "--corpus", str(tmp_path)]
    assert ev.main(run) == 2
    assert ev.main(["report", "--out", str(tmp_path)]) == 2
    assert "53 acts have no text" in capsys.readouterr().err


@pytest.mark.parametrize("value", ["nan", "inf", "-1"])
def test_a_senseless_memory_value_is_refused(value: str) -> None:
    with pytest.raises(SystemExit):
        ev.main(["run", "--model", "m", "--size", "8", "--ram-mb", value])

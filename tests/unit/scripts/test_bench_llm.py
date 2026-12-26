from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import httpx
import pytest

from evals.search_corpus import REPO_ROOT, Query

spec = importlib.util.spec_from_file_location("bench_llm", REPO_ROOT / "scripts" / "bench_llm.py")
assert spec is not None
assert spec.loader is not None
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)


def _row(model: str, ram: float, worst: float) -> dict[str, object]:
    return {
        "model": model,
        "ram_mb": ram,
        "tokens_per_second": 10.0,
        "seconds_per_answer": 1.0,
        "quality": {"pl": 1.0, "en": 1.0, "uk": worst},
    }


def test_questions_are_the_same_in_each_language() -> None:
    queries = [
        Query(f"{lang}-{name}", lang, "q", frozenset({"DU/1/1"}))
        for lang in ("pl", "en", "uk")
        for name in ("a", "b", "c")
    ]
    picked = [q.id for q in bench.pick_questions(queries, 2)]
    assert picked == ["pl-a", "pl-b", "en-a", "en-b", "uk-a", "uk-b"]


def test_sources_are_the_ranked_chunks_of_the_answering_act() -> None:
    query = Query("pl-a", "pl", "q", frozenset({"A"}))
    chunks = {("A", 0): "first", ("A", 1): "second", ("A", 2): "third", ("B", 0): "other"}
    found = [{"act": "B", "position": 0}, {"act": "A", "position": 2}]
    assert bench.sources_for(query, found, chunks) == ["third", "first"]


def test_peak_memory_is_read_from_proc(tmp_path: Path) -> None:
    (tmp_path / "7").mkdir()
    (tmp_path / "7" / "status").write_text("Name:\tx\nVmHWM:\t    1000 kB\n")
    assert bench.peak_ram_mb(7, tmp_path) == pytest.approx(1.024)
    (tmp_path / "7" / "status").write_text("Name:\tx\n")
    with pytest.raises(ValueError, match="VmHWM"):
        bench.peak_ram_mb(7, tmp_path)


def test_choice_takes_the_best_worst_language_inside_the_limit() -> None:
    rows = [_row("big", 5000, 1.0), _row("good", 1000, 0.5), _row("small", 500, 0.1)]
    assert bench.choose(rows, 3000) == "good"
    assert bench.choose(rows, 100) is None
    text = bench.render(rows, 3000, "cpu")
    assert "Chosen: `good`." in text
    assert "No model reaches 0.80" not in text  # "big" reaches it
    assert "No model reaches 0.80" in bench.render(rows[1:], 3000, "cpu")


def test_run_and_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def post(url: str, **kwargs: object) -> httpx.Response:
        body = {"choices": [{"message": {"content": "ok"}}], "usage": {"completion_tokens": 4}}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(bench.httpx, "post", post)
    monkeypatch.setattr(bench, "peak_ram_mb", lambda pid: 100.0)
    candidates = tmp_path / "found.json"
    candidates.write_text(json.dumps({"candidates": {}}))
    out = tmp_path / "out"
    run = ["run", "--model", "m", "--server-pid", "1", "--candidates", str(candidates)]
    assert bench.main([*run, "--out", str(out)]) == 0
    scores = tmp_path / "scores.json"
    scores.write_text(json.dumps({"m": {lang: [1, 0] for lang in ("pl", "en", "uk")}}))
    report = tmp_path / "report.md"
    args = ["report", "--scores", str(scores), "--report", str(report), "--out", str(out)]
    assert bench.main(args) == 0
    assert "| m | 100 |" in report.read_text()
    assert bench.main(["report", "--scores", str(tmp_path / "no.json"), "--out", str(out)]) == 2

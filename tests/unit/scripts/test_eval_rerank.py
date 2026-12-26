"""The rerank eval: the outcome rule, the ranking of a model, and the baseline run."""

import importlib.util
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

import pytest

from evals.search_corpus import Query, corpus_file, load_queries, load_sources

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "eval_rerank.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("eval_rerank", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ev = _load()


def _option(
    name: str, pl: float, en: float, uk: float, ms: float = 100.0, cpu: str = "cpu"
) -> object:
    recall = {"pl": pl, "en": en, "uk": uk}
    return ev.OptionResult(name, recall, {"20": ms / 2, "50": ms}, 300.0, cpu, "embedder")


NONE = _option("none", 0.80, 0.80, 0.80, ms=0.0)


@pytest.mark.parametrize(
    ("models", "expected"),
    [
        # At most 0.02 better in every language: not worth the cost.
        ([("a", 0.82, 0.82, 0.82, 100)], "none"),
        # More than 0.02 better in one language is enough.
        ([("a", 0.80, 0.80, 0.85, 100)], "a"),
        ([("a", 0.90, 0.90, 0.90, 100), ("b", 0.95, 0.95, 0.85, 100)], "a"),
        # The best one is too slow, so the next one that meets the limits is chosen.
        ([("a", 0.95, 0.95, 0.95, 500), ("b", 0.85, 0.85, 0.85, 499)], "b"),
        ([("a", 0.95, 0.95, 0.95, 500)], "none"),
        # Worse than no rerank in one language.
        ([("a", 0.95, 0.95, 0.75, 100)], "none"),
    ],
)
def test_the_outcome_rule(models: list[tuple[str, float, float, float, float]], expected: str):
    options = [_option(name, pl, en, uk, ms=ms) for name, pl, en, uk, ms in models]
    assert ev.choose([NONE, *options]).name == expected


@pytest.mark.parametrize(
    "options",
    [[], [NONE], [_option("a", 1, 1, 1)], [NONE, _option("a", 1, 1, 1, cpu="other cpu")]],
)
def test_options_that_cannot_be_compared_are_refused(options: list[object]) -> None:
    with pytest.raises(ev.RerankEvalError):
        ev.choose(options)


def test_the_report_names_the_verdict_the_cpu_and_the_ci_limit() -> None:
    report = ev.render([NONE, _option("a", 0.9, 0.9, 0.9)])
    for part in ("**Verdict: `a`.**", "CPU: cpu", "CI allows 1000 ms", "| 50 | 100 | 300 |"):
        assert part in report
    assert "no rerank" in ev.render([NONE, _option("a", 0.8, 0.8, 0.8)])


class _Likes:
    """Prefers the texts that hold the question."""

    def __init__(self) -> None:
        self.sizes: list[int] = []

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        self.sizes.append(len(texts))
        return [float(query in text) for text in texts]


def test_a_model_changes_the_order_of_the_candidates() -> None:
    queries = [Query(lang, lang, "x", frozenset({"right"})) for lang in ("pl", "en", "uk")]
    pairs = [(f"wrong{n}", "-") for n in range(29)] + [("right", "x")]
    candidates = {query.id: pairs for query in queries}
    assert ev.measure(None, queries, candidates)[0] == {"pl": 0.0, "en": 0.0, "uk": 0.0}
    scorer = _Likes()
    recall, ms = ev.measure(scorer, queries, candidates)
    assert recall == {"pl": 1.0, "en": 1.0, "uk": 1.0}
    assert set(ms) == {"20", "50"}
    assert scorer.sizes == [30, *[30, 20] * 3]


def test_a_baseline_run_reads_the_embedding_result(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    for source in load_sources():
        corpus_file(source.act, corpus).write_text(source.title, encoding="utf-8")
    found = {
        query.id: [{"act": next(iter(query.expected)), "position": 0, "similarity": 0.9}]
        for query in load_queries()
    }
    path = tmp_path / "embedder.json"
    path.write_text(json.dumps({"result": {"model": "embedder"}, "candidates": found}))
    run = ["run", "--candidates", str(path), "--corpus", str(corpus), "--out", str(tmp_path / "o")]
    assert ev.main([*run, "--name", "none"]) == 0
    saved = json.loads((tmp_path / "o" / "none.json").read_text())
    assert saved["recall"] == {"pl": 1.0, "en": 1.0, "uk": 1.0}
    assert ev.main([*run, "--name", "org/model"]) == 2
    assert "--model-dir" in capsys.readouterr().err
    found["pl-used-car"][0]["position"] = 99
    path.write_text(json.dumps({"result": {"model": "embedder"}, "candidates": found}))
    assert ev.main([*run, "--name", "none"]) == 2
    assert "do not fit the corpus" in capsys.readouterr().err

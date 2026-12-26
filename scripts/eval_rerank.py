"""Compare local rerank models with no rerank step: ``docs/evals/rerank.md`` (ADR-0009).

The candidates are the 50 nearest chunks of each question, from a result file of
``scripts/eval_embeddings.py`` for the chosen embedding model. Each option runs alone, so that
its memory can be measured. A model is a folder with ``tokenizer.json`` and one ``.onnx`` file.
Nothing is downloaded: the owner approves and fetches the model files.

Usage::

    uv sync --extra dev --extra rerank-eval
    F=eval-results/embeddings/MODEL.json
    PYTHONPATH=src uv run python scripts/eval_rerank.py run --candidates $F --name none
    PYTHONPATH=src uv run python scripts/eval_rerank.py run --candidates $F \\
        --name BAAI/bge-reranker-v2-m3 --model-dir models/bge
    PYTHONPATH=src uv run python scripts/eval_rerank.py report

The rule of the owner: when "none" is within 0.02 recall@5 of the best model in every language,
rerank is dropped. Otherwise the best model that takes less than 500 ms for 50 pairs and is not
worse than "none" in any language is chosen. When no model does that, the verdict is "none".
"""

import argparse
import importlib
import json
import resource
import statistics
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

from evals.machine import cpu_model
from evals.search_corpus import (
    LANGUAGES,
    REPO_ROOT,
    CorpusError,
    Query,
    load_queries,
    load_sources,
    load_texts,
    make_chunks,
    recall_by_language,
)

OUT_DIR = REPO_ROOT / "eval-results" / "rerank"
REPORT_PATH = REPO_ROOT / "docs" / "evals" / "rerank.md"
NONE = "none"
MARGIN = 0.02  # recall that a model must add in one language, or rerank is dropped
LIMIT_MS = 500.0  # for 50 pairs on the computer that runs the eval; CI allows twice as much
FEW_PAIRS, MANY_PAIRS = 20, 50
FEW_RUNS = 10  # questions timed with 20 pairs; the time does not depend on the question
MAX_TOKENS = 512  # of one pair; the input length of the small model
BATCH = 10  # pairs in one call of the model; a larger batch needs more memory
_EPSILON = 1e-9  # recall is a mean of fractions, so 0.02 is not exact


class RerankEvalError(Exception):
    """An option cannot be measured."""


class Scorer(Protocol):
    """Gives one number to each text: how well it answers the question."""

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        """Return the scores in the order of *texts*; a higher one is better."""
        ...


class OnnxScorer:
    """A cross-encoder in ONNX format on the CPU."""

    def __init__(self, folder: Path) -> None:
        """Load the model. Raises ``RerankEvalError`` for a missing package or file."""
        try:
            # Optional packages (extra "rerank-eval"): the app does not need them.
            runtime: Any = importlib.import_module("onnxruntime")
            tokenizers: Any = importlib.import_module("tokenizers")
        except ImportError as exc:
            raise RerankEvalError(f"install the extra rerank-eval: {exc}") from None
        files = sorted(folder.rglob("*.onnx"))
        if len(files) != 1 or not (folder / "tokenizer.json").is_file():
            raise RerankEvalError(f"{folder} must hold tokenizer.json and exactly one .onnx file")
        tokenizer: Any = tokenizers.Tokenizer.from_file(str(folder / "tokenizer.json"))
        tokenizer.truncation = tokenizers.Truncation(MAX_TOKENS, strategy="only_second")
        if tokenizer.padding is None:
            # The padding of XLM-RoBERTa, the base of both candidate models.
            tokenizer.padding = tokenizers.Padding(pad_id=1, pad_token="<pad>")  # noqa: S106  # nosec B106
        else:  # a fixed length in the file would make every pair as slow as the longest
            pad = tokenizer.padding
            tokenizer.padding = tokenizers.Padding(
                direction=pad.direction,
                pad_id=pad.pad_id,
                pad_type_id=pad.pad_type_id,
                pad_token=pad.pad_token,
            )
        self._tokenizer = tokenizer.compile()
        self._session = runtime.InferenceSession(str(files[0]), providers=["CPUExecutionProvider"])
        self._inputs = {item.name for item in self._session.get_inputs()}

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        """Return one score for each text."""
        numpy: Any = importlib.import_module("numpy")
        scores: list[float] = []
        for first in range(0, len(texts), BATCH):
            rows = self._tokenizer.encode_batch([(query, t) for t in texts[first : first + BATCH]])
            every = {
                "input_ids": [row.ids for row in rows],
                "attention_mask": [row.attention_mask for row in rows],
                "token_type_ids": [row.type_ids for row in rows],
            }
            feed = {
                name: numpy.array(values, dtype=numpy.int64)
                for name, values in every.items()
                if name in self._inputs
            }
            output = self._session.run(None, feed)[0]
            if output.size != len(rows):
                raise RerankEvalError("the model must give one number for each pair")
            scores.extend(float(value) for value in output.reshape(-1))
        return scores


@dataclass(frozen=True)
class OptionResult:
    """The numbers of one option. ``ms`` maps the number of pairs to the median time."""

    name: str
    recall: dict[str, float]
    ms: dict[str, float]
    ram_mb: float
    cpu: str
    embedding_model: str


# One candidate chunk: its act and its text.
type Pair = tuple[str, str]


def measure(
    scorer: Scorer | None, queries: Sequence[Query], candidates: Mapping[str, Sequence[Pair]]
) -> tuple[dict[str, float], dict[str, float]]:
    """Return recall@5 by language and the median time by number of pairs.

    ``None`` as *scorer* keeps the order of the candidates and takes no time.
    """
    if scorer is None:
        rankings = {key: [act for act, _ in pairs] for key, pairs in candidates.items()}
        return recall_by_language(queries, rankings), {str(FEW_PAIRS): 0.0, str(MANY_PAIRS): 0.0}
    scorer.score(queries[0].text, [text for _, text in candidates[queries[0].id]])  # warm up
    few: list[float] = []
    many: list[float] = []
    rankings: dict[str, list[str]] = {}
    for number, query in enumerate(queries):
        pairs = candidates[query.id]
        texts = [text for _, text in pairs]
        start = time.perf_counter()
        scores = scorer.score(query.text, texts)
        many.append(time.perf_counter() - start)
        if number < FEW_RUNS:
            start = time.perf_counter()
            scorer.score(query.text, texts[:FEW_PAIRS])
            few.append(time.perf_counter() - start)
        order = sorted(range(len(pairs)), key=lambda i: -scores[i])
        rankings[query.id] = [pairs[i][0] for i in order]
        print(f"\r{number + 1} of {len(queries)} questions", end="", file=sys.stderr)
    print(file=sys.stderr)
    times = {
        str(FEW_PAIRS): statistics.median(few) * 1000,
        str(MANY_PAIRS): statistics.median(many) * 1000,
    }
    return recall_by_language(queries, rankings), times


def _worst_then_mean(result: OptionResult) -> tuple[float, float]:
    values = [result.recall[lang] for lang in LANGUAGES]
    return min(values), statistics.mean(values)


def choose(results: Sequence[OptionResult]) -> OptionResult:
    """Return the option that the rule of the module docstring picks.

    The best model has the best worst language, then the best mean. Raises ``RerankEvalError``
    when "none" or every model is missing, or when the options had different conditions.
    """
    none = next((r for r in results if r.name == NONE), None)
    models = [r for r in results if r.name != NONE]
    if none is None or not models:
        raise RerankEvalError(f"run '{NONE}' and at least one model first")
    if len({(r.cpu, r.embedding_model) for r in results}) != 1:
        raise RerankEvalError("the options ran on different CPUs or with different candidates")
    best = max(models, key=_worst_then_mean)
    if all(best.recall[lang] - none.recall[lang] <= MARGIN + _EPSILON for lang in LANGUAGES):
        return none
    good = [
        r
        for r in models
        if r.ms[str(MANY_PAIRS)] < LIMIT_MS
        and all(r.recall[lang] >= none.recall[lang] for lang in LANGUAGES)
    ]
    return max(good, key=_worst_then_mean, default=none)


def render(results: Sequence[OptionResult]) -> str:
    """Return the report as Markdown."""
    chosen = choose(results)
    verdict = (
        "**Verdict: no rerank.** The packaging of a rerank model is dropped, and the search "
        "stays full-text and vector search joined by rank."
        if chosen.name == NONE
        else f"**Verdict: `{chosen.name}`.**"
    )
    lines = [
        "# Rerank eval (Polish, English, Ukrainian)",
        "",
        "Generated by `scripts/eval_rerank.py report`. The corpus is `data/eval/sources.md`.",
        "",
        verdict,
        "",
        "| Option | recall@5 pl | en | uk | 20 pairs, ms | 50 pairs, ms | RAM, MB |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in sorted(results, key=lambda r: r.name):
        recall = " | ".join(f"{r.recall[lang]:.2f}" for lang in LANGUAGES)
        times = " | ".join(f"{r.ms[str(n)]:.0f}" for n in (FEW_PAIRS, MANY_PAIRS))
        lines.append(f"| {r.name} | {recall} | {times} | {r.ram_mb:.0f} |")
    lines += [
        "",
        f"- CPU: {results[0].cpu}",
        f"- Candidates: the {MANY_PAIRS} nearest chunks of `{results[0].embedding_model}`",
        f"- Limit: {LIMIT_MS:.0f} ms for {MANY_PAIRS} pairs on this CPU. CI allows "
        f"{2 * LIMIT_MS:.0f} ms.",
        "- The times are medians. RAM is what the model adds to the peak of the process.",
        "",
    ]
    return "\n".join(lines)


def _peak_mb() -> float:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak * (1 if sys.platform == "darwin" else 1024) / 1_000_000  # Linux counts in KiB


def _run(args: argparse.Namespace) -> int:
    if (args.name == NONE) != (args.model_dir is None):
        raise RerankEvalError(f"--model-dir is needed for a model, and only '{NONE}' has none")
    saved = json.loads(args.candidates.read_text(encoding="utf-8"))
    chunks = make_chunks(load_texts(load_sources(), args.corpus))
    texts = {(chunk.document_id, chunk.position): chunk.text for chunk in chunks}
    candidates = {
        key: [(c["act"], texts[c["act"], c["position"]]) for c in found]
        for key, found in saved["candidates"].items()
    }
    before = _peak_mb()
    scorer = None if args.model_dir is None else OnnxScorer(args.model_dir)
    recall, ms = measure(scorer, load_queries(), candidates)
    result = OptionResult(
        args.name, recall, ms, _peak_mb() - before, cpu_model(), saved["result"]["model"]
    )
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"{args.name.replace('/', '_')}.json"
    path.write_text(json.dumps(asdict(result)), encoding="utf-8")
    print(f"{path}: {recall}, {ms} ms")
    return 0


def _report(args: argparse.Namespace) -> int:
    paths = sorted(args.out.glob("*.json"))
    results = [OptionResult(**json.loads(p.read_text(encoding="utf-8"))) for p in paths]
    args.report.write_text(render(results), encoding="utf-8")
    print(f"{args.report}: {choose(results).name}")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    commands = parser.add_subparsers(required=True)
    run = commands.add_parser("run", help="measure one option")
    run.add_argument("--name", required=True, help=f"name of the model, or '{NONE}'")
    run.add_argument("--model-dir", type=Path)
    run.add_argument("--candidates", type=Path, required=True)
    run.add_argument("--corpus", type=Path, default=REPO_ROOT / "data" / "eval" / "corpus")
    run.set_defaults(call=_run)
    report = commands.add_parser("report", help="write the report from all results")
    report.add_argument("--report", type=Path, default=REPORT_PATH)
    report.set_defaults(call=_report)
    for command in (run, report):
        command.add_argument("--out", type=Path, default=OUT_DIR)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return args.call(args)
    except KeyError as exc:
        print(f"eval stopped: the candidates do not fit the corpus: {exc}", file=sys.stderr)
    except (CorpusError, RerankEvalError, OSError) as exc:
        print(f"eval stopped: {exc}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())

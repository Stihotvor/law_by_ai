"""Compare embedding models on the search eval corpus (ADR-0009).

Each model runs alone, so that its memory can be measured. ``run`` embeds the corpus and the
questions through the OpenAI-compatible server of ``EMBEDDING_BASE_URL`` and writes one JSON
file. ``report`` reads all the files, applies the rule and writes
``docs/evals/embedding-multilang.md``.

Usage::

    PYTHONPATH=src uv run python scripts/eval_embeddings.py run \\
        --model text-embedding-embeddinggemma-2 --size 768 \\
        --query-prefix "task: search result | query: " \\
        --document-prefix "title: none | text: " --server-pid 1234
    PYTHONPATH=src uv run python scripts/eval_embeddings.py report

``--server-pid`` reads the peak memory of the model server (Linux). Restart the server before
each model, because the peak covers the whole life of the process. On another system note the
peak by hand and pass ``--ram-mb``.

The chosen model has a recall@5 of 0.80 or more in each language. If several do, the one with
the best worst language wins, and then the one with less memory. Exit code 1 of ``report``
means that no model reaches the target.
"""

import argparse
import heapq
import json
import math
import os
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import quote

from config.settings import Settings
from core.chunks import DocumentChunk
from core.embeddings import EmbeddingClient, EmbeddingConfigError, EmbeddingError, VectorSpace
from evals.search_corpus import (
    LANGUAGES,
    RECALL_K,
    REPO_ROOT,
    TARGET_RECALL,
    CorpusError,
    Query,
    load_queries,
    load_sources,
    load_texts,
    make_chunks,
    recall_by_language,
)

OUT_DIR = REPO_ROOT / "eval-results" / "embeddings"
REPORT_PATH = REPO_ROOT / "docs" / "evals" / "embedding-multilang.md"
# Chunks kept for each question. The rerank eval orders at most 50 of them again.
CANDIDATES = 50
NOTES_HEADING = "## How this run was made"


@dataclass(frozen=True)
class Candidate:
    """One chunk near a question."""

    act: str
    position: int
    similarity: float


@dataclass(frozen=True)
class ModelResult:
    """What the report needs to know about one model."""

    model: str
    size: int
    ram_mb: float
    chunks: int
    recall: dict[str, float]


def _unit(vector: Sequence[float]) -> list[float]:
    norm = math.hypot(*vector)
    return [number / norm for number in vector] if norm else list(vector)


@dataclass(frozen=True)
class Found:
    """The answer of a model to one question."""

    acts: list[str]  # the best acts, each at the place of its best chunk
    chunks: list[Candidate]


def nearest(
    query: Sequence[float], chunks: Sequence[DocumentChunk], vectors: Sequence[Sequence[float]]
) -> Found:
    """Return the best acts and chunks by cosine. *vectors* are unit vectors.

    The acts are ranked over all chunks: one long code can fill all ``CANDIDATES`` places.
    """
    unit = _unit(query)
    scored = [
        Candidate(chunk.document_id, chunk.position, math.sumprod(unit, vector))
        for chunk, vector in zip(chunks, vectors, strict=True)
    ]
    best: dict[str, float] = {}
    for found in scored:
        best[found.act] = max(found.similarity, best.get(found.act, -math.inf))
    acts = heapq.nlargest(RECALL_K, best, key=lambda act: best[act])
    return Found(acts, heapq.nlargest(CANDIDATES, scored, key=lambda found: found.similarity))


def peak_ram_mb(pid: int, proc: Path = Path("/proc")) -> float:
    """Return the peak resident memory of a process in MB. Raises ``OSError``."""
    found = re.search(r"^VmHWM:\s+(\d+) kB$", (proc / str(pid) / "status").read_text(), re.M)
    if found is None:
        raise OSError(f"no peak memory for process {pid}")
    return int(found[1]) * 1024 / 1_000_000


def evaluate(
    client: EmbeddingClient, texts: Mapping[str, str], queries: Sequence[Query]
) -> tuple[int, dict[str, Found]]:
    """Return the number of chunks and what the model finds for each question."""
    chunks = make_chunks(texts)
    vectors: list[list[float]] = []
    for first in range(0, len(chunks), client.batch_size):
        batch = chunks[first : first + client.batch_size]
        vectors.extend(_unit(v) for v in client.embed_documents([chunk.text for chunk in batch]))
        print(f"\r{len(vectors)} of {len(chunks)} chunks", end="", file=sys.stderr)
    print(file=sys.stderr)
    return len(chunks), {
        q.id: nearest(client.embed_query(q.text), chunks, vectors) for q in queries
    }


def choose(results: Sequence[ModelResult]) -> ModelResult | None:
    """Return the model that the rule of the module docstring picks, or ``None``."""
    good = [r for r in results if min(r.recall[lang] for lang in LANGUAGES) >= TARGET_RECALL]
    return max(good, key=lambda r: (min(r.recall.values()), -r.ram_mb), default=None)


def render(results: Sequence[ModelResult]) -> str:
    """Return the report as Markdown."""
    chosen = choose(results)
    lines = [
        "# Embedding eval (Polish, English, Ukrainian)",
        "",
        "Generated by `scripts/eval_embeddings.py report`. The corpus is `data/eval/sources.md`.",
        f"The target is recall@{RECALL_K} of {TARGET_RECALL:.2f} or more in each language.",
        "",
        f"**Chosen model: `{chosen.model}`.**"
        if chosen
        else "**Blocker: no model reaches the target in each language. No model is chosen.**",
        "",
        "| Model | Numbers | Chunks | Peak RAM, MB | pl | en | uk |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in sorted(results, key=lambda r: r.model):
        recall = " | ".join(f"{r.recall[lang]:.2f}" for lang in LANGUAGES)
        lines.append(f"| {r.model} | {r.size} | {r.chunks} | {r.ram_mb:.0f} | {recall} |")
    return "\n".join([*lines, ""])


def _run(args: argparse.Namespace) -> int:
    # The client reads the query prefix from the settings, and the rest from the space.
    os.environ["EMBEDDING_QUERY_PREFIX"] = args.query_prefix
    space = VectorSpace(args.model, args.size, args.document_prefix)
    queries = load_queries()
    texts = load_texts(load_sources(), args.corpus)
    if args.server_pid is not None:
        peak_ram_mb(args.server_pid)  # a wrong id must fail before the long run
    with EmbeddingClient(Settings(), space=space) as client:
        count, answers = evaluate(client, texts, queries)
    ram = args.ram_mb if args.server_pid is None else peak_ram_mb(args.server_pid)
    recall = recall_by_language(queries, {key: found.acts for key, found in answers.items()})
    result = ModelResult(args.model, args.size, ram, count, recall)
    candidates = {key: [asdict(c) for c in found.chunks] for key, found in answers.items()}
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"{quote(args.model, safe='')}.json"  # one file for each model id
    path.write_text(
        json.dumps({"result": asdict(result), "candidates": candidates}), encoding="utf-8"
    )
    print(f"{path}: {result.recall}")
    return 0


def _report(args: argparse.Namespace) -> int:
    paths = sorted(args.out.glob("*.json"))
    if not paths:
        raise CorpusError(f"no results in {args.out}; run a model first")
    results = [ModelResult(**json.loads(p.read_text(encoding="utf-8"))["result"]) for p in paths]
    old = args.report.read_text(encoding="utf-8") if args.report.is_file() else ""
    _, marker, notes = old.partition(NOTES_HEADING)  # written by hand, so keep them
    args.report.write_text(
        render(results) + (f"\n{marker}{notes}" if marker else ""), encoding="utf-8"
    )
    print(args.report)
    return 0 if choose(results) else 1


def _ram(text: str) -> float:
    value = float(text)
    if not (math.isfinite(value) and value >= 0):
        raise argparse.ArgumentTypeError("must be a finite number, 0 or more")
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    commands = parser.add_subparsers(required=True)
    run = commands.add_parser("run", help="evaluate one model")
    run.add_argument("--model", required=True)
    run.add_argument("--size", type=int, required=True, help="numbers in one vector")
    run.add_argument("--query-prefix", default="")
    run.add_argument("--document-prefix", default="")
    run.add_argument("--corpus", type=Path, default=REPO_ROOT / "data" / "eval" / "corpus")
    ram = run.add_mutually_exclusive_group(required=True)
    ram.add_argument("--server-pid", type=int, help="process id of the model server")
    ram.add_argument("--ram-mb", type=_ram, help="peak memory of the server, noted by hand")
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
    except (CorpusError, EmbeddingConfigError, EmbeddingError, OSError) as exc:
        print(f"eval stopped: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

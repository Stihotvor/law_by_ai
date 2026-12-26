"""Benchmark small local language models: peak memory, speed and grounded answers in PL, EN, UK.

Serve one model with an OpenAI-compatible server, then ``run`` it. Every model gets the same
two sources for a question, taken from the act that answers it. A person (or a reviewer)
then marks each answer 1 or 0 in a scores file, and ``report`` writes the table::

    python scripts/bench_llm.py run --model NAME --server-pid 123 --candidates FOUND.json
    python scripts/bench_llm.py report --scores eval-results/llm/scores.json

``--candidates`` is a result of ``scripts/eval_embeddings.py``; it names the chunks that the
search ranked first. The limit of the choice is ``--ram-limit-mb``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from evals.machine import cpu_model
from evals.search_corpus import (
    LANGUAGES,
    Query,
    load_queries,
    load_sources,
    load_texts,
    make_chunks,
)

QUESTIONS = 10  # for each language
SOURCES = 2  # chunks of the answering act that a model reads
SOURCE_CHARS = 1500
MAX_TOKENS = 200
TARGET_QUALITY = 0.8  # below this in a language, the model cannot write answers
RAM_LIMIT_MB = 3000  # the share of the 6 GB budget that the issue proposes for the model
PROMPT = (
    "You answer questions about Polish law. Use only the sources. Answer in the language of the "
    "question in at most three sentences. If the sources do not answer it, say that."
)
Ask = Callable[[list[dict[str, str]]], tuple[str, int]]


def pick_questions(queries: Sequence[Query], count: int = QUESTIONS) -> list[Query]:
    """Return the same *count* questions in each language, in the order of the Polish ones."""
    names = [q.id.removeprefix("pl-") for q in queries if q.lang == "pl"][:count]
    by_id = {q.id: q for q in queries}
    return [by_id[f"{lang}-{name}"] for lang in LANGUAGES for name in names]


def sources_for(
    query: Query, found: Sequence[Mapping[str, Any]], chunks: Mapping[tuple[str, int], str]
) -> list[str]:
    """Return the chunks of the answering act: ranked ones first, else the first of the act."""
    ranked = [(f["act"], f["position"]) for f in found if f["act"] in query.expected]
    first = sorted(key for key in chunks if key[0] in query.expected)
    keys = list(dict.fromkeys([*ranked, *first]))[:SOURCES]
    return [chunks[key][:SOURCE_CHARS] for key in keys]


def peak_ram_mb(pid: int, proc: Path = Path("/proc")) -> float:
    """Return the peak resident memory of the process *pid* in MB (Linux)."""
    status = (proc / str(pid) / "status").read_text(encoding="utf-8")
    found = re.search(r"^VmHWM:\s+(\d+) kB", status, re.MULTILINE)
    if found is None:
        raise ValueError(f"no VmHWM for process {pid}")
    return int(found[1]) * 1024 / 1_000_000


def measure(questions: Sequence[tuple[Query, list[str]]], ask: Ask) -> dict[str, Any]:
    """Ask every question; return the answers and the written tokens per second."""
    answers, tokens, seconds = [], 0, 0.0
    for query, sources in questions:
        text = "\n\n".join(f"[{n}] {s}" for n, s in enumerate(sources, start=1))
        messages = [
            {"role": "system", "content": PROMPT},
            {"role": "user", "content": f"Sources:\n{text}\n\nQuestion: {query.text}"},
        ]
        start = time.monotonic()
        answer, written = ask(messages)
        took = time.monotonic() - start
        tokens, seconds = tokens + written, seconds + took
        answers.append({"id": query.id, "answer": answer, "seconds": round(took, 1)})
    return {
        "answers": answers,
        "tokens_per_second": round(tokens / seconds, 1) if seconds else 0.0,
        "seconds_per_answer": round(seconds / len(answers), 1) if answers else 0.0,
    }


def quality(scores: Sequence[int]) -> float:
    return sum(scores) / len(scores) if scores else 0.0


def choose(rows: Sequence[Mapping[str, Any]], limit_mb: float) -> str | None:
    """Return the model with the best worst language inside the limit, then the smaller one."""
    fitting = [r for r in rows if r["ram_mb"] <= limit_mb]
    if not fitting:
        return None
    return max(fitting, key=lambda r: (min(r["quality"].values()), -r["ram_mb"]))["model"]


def render(rows: Sequence[Mapping[str, Any]], limit_mb: float, cpu: str) -> str:
    chosen = choose(rows, limit_mb)
    lines = [
        "# Small local language models",
        "",
        f"CPU: {cpu}. {QUESTIONS} questions in each language. Quality is the share of answers",
        "marked correct, in the language of the question and backed by the sources.",
        "",
        "| Model | Peak RAM, MB | Tokens/s | Seconds per answer | pl | en | uk |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        q = r["quality"]
        lines.append(
            f"| {r['model']} | {r['ram_mb']:.0f} | {r['tokens_per_second']} |"
            f" {r['seconds_per_answer']} | {q['pl']:.2f} | {q['en']:.2f} | {q['uk']:.2f} |"
        )
    verdict = f"Chosen: `{chosen}`." if chosen else "No model is inside the limit."
    lines += ["", f"{verdict} The limit is {limit_mb:.0f} MB."]
    if not any(min(r["quality"].values()) >= TARGET_QUALITY for r in rows):
        lines += [f"No model reaches {TARGET_QUALITY:.2f} in every language."]
    return "\n".join([*lines, ""])


def _server(url: str) -> Ask:
    def ask(messages: list[dict[str, str]]) -> tuple[str, int]:
        body = {
            "messages": messages,
            "max_tokens": MAX_TOKENS,
            "temperature": 0,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        response = httpx.post(f"{url}/chat/completions", json=body, timeout=600, trust_env=False)
        response.raise_for_status()
        data = response.json()
        return data["choices"][0]["message"]["content"], data["usage"]["completion_tokens"]

    return ask


def _result_path(out: Path, model: str) -> Path:
    return out / f"{quote(model, safe='')}.json"


def _run(args: argparse.Namespace) -> int:
    found = json.loads(args.candidates.read_text(encoding="utf-8"))["candidates"]
    chunks = {(c.document_id, c.position): c.text for c in make_chunks(load_texts(load_sources()))}
    questions = []
    for query in pick_questions(load_queries()):
        pl_id = "pl-" + query.id.split("-", 1)[1]
        questions.append((query, sources_for(query, found.get(pl_id, []), chunks)))
    result = measure(questions, _server(args.server_url))
    result |= {"model": args.model, "ram_mb": peak_ram_mb(args.server_pid), "cpu": cpu_model()}
    args.out.mkdir(parents=True, exist_ok=True)
    path = _result_path(args.out, args.model)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{path}: {result['ram_mb']:.0f} MB, {result['tokens_per_second']} tokens/s")
    return 0


def _report(args: argparse.Namespace) -> int:
    scores = json.loads(args.scores.read_text(encoding="utf-8"))
    rows = []
    for model, marks in scores.items():
        result = json.loads(_result_path(args.out, model).read_text(encoding="utf-8"))
        by_lang = {lang: quality(marks[lang]) for lang in LANGUAGES}
        rows.append(result | {"quality": by_lang})
    cpu = rows[0]["cpu"] if rows else "unknown"
    args.report.write_text(render(rows, args.ram_limit_mb, cpu), encoding="utf-8")
    print(f"{args.report}: chosen {choose(rows, args.ram_limit_mb)}")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="ask a served model the questions")
    run.add_argument("--model", required=True)
    run.add_argument("--server-url", default="http://127.0.0.1:1234/v1")
    run.add_argument("--server-pid", type=int, required=True)
    run.add_argument("--candidates", type=Path, required=True)
    report = commands.add_parser("report", help="write the report from the scores")
    report.add_argument("--scores", type=Path, required=True)
    report.add_argument("--report", type=Path, default=Path("docs/evals/lite-llm.md"))
    report.add_argument("--ram-limit-mb", type=float, default=RAM_LIMIT_MB)
    for command in (run, report):
        command.add_argument("--out", type=Path, default=Path("eval-results/llm"))
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _run(args) if args.command == "run" else _report(args)
    except (OSError, ValueError, KeyError, httpx.HTTPError) as exc:
        print(f"benchmark stopped: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

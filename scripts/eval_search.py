"""Measure recall and speed of the hybrid search: ``docs/evals/search.md`` (ADR-0009).

``load`` saves the eval corpus in the database as shared documents, approves them and writes
their vectors. Use an empty stack: other approved documents take places in the results, and
the acts of the corpus become visible to every tenant. ``run`` asks the 60 questions through
the same search as the app and writes the report. The search has no rerank step. It also asks
``data/eval/search_unanswerable.jsonl`` and ``data/eval/search_heldout.jsonl`` and decides each
question as the page does, to count the wrong answers.

Usage, with the stack up and the ``EMBEDDING_*`` settings of a real model::

    EVAL_LOAD=1 PYTHONPATH=src uv run python scripts/eval_search.py load
    PYTHONPATH=src uv run python scripts/eval_search.py run

The targets are a recall@5 of 0.80 in each language and a p95 below 3 seconds. Exit code 1 of
``run`` means that a target failed, or that English or Ukrainian answers more unanswerable
questions than recorded.
"""

import argparse
import json
import math
import os
import sys
import time
import uuid
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from agents.document_indexer import DocumentIndexer
from config.settings import get_settings
from core.citations import Answer
from core.content_hash import text_digest
from core.embeddings import EmbeddingClient, EmbeddingConfigError
from core.search.cited_answers import CitedAnswer, CitedAnswerService
from core.search.errors import SearchSourceError, SearchUnavailableError
from core.search.hybrid import HybridSearch, SearchResult
from core.security import ADMIN, RequestPrincipal, principal_context
from evals.machine import cpu_model
from evals.search_corpus import (
    LANGUAGES,
    RECALL_K,
    REPO_ROOT,
    TARGET_RECALL,
    CorpusError,
    Query,
    Source,
    load_queries,
    load_sources,
    load_texts,
    recall_by_language,
)
from plugins.relational_db.postgres import PostgreSQLStore
from storage.qdrant import QdrantStore, VectorStoreError

REPORT_PATH = REPO_ROOT / "docs" / "evals" / "search.md"
# "load" runs only when this variable is "1": it writes shared rows that every tenant reads.
ENABLE_VAR = "EVAL_LOAD"
TARGET_P95_S = 3.0  # latency target of ADR-0011
UNANSWERABLE_PATH = REPO_ROOT / "data" / "eval" / "search_unanswerable.jsonl"
HELDOUT_PATH = REPO_ROOT / "data" / "eval" / "search_heldout.jsonl"
PAGE_HITS = 10  # the limit of the Search page (ui.views.search)
# Unanswerable questions (both files) answered in the recorded run; more is a regression.
MAX_UNANSWERABLE_ANSWERED: dict[str, int] = {"en": 1, "uk": 2}
_REVIEWER = RequestPrincipal("search-eval@example.invalid", ADMIN)
# Fixed namespace: the same act always gives the same document id.
_NAMESPACE = uuid.UUID("0c0f4f0e-52a5-4d0c-8f5e-5b1f6d1c7a11")


class SearchEvalError(Exception):
    """The run would not measure the search as it is meant to work."""


@dataclass(frozen=True)
class Measurement:
    """What the report shows."""

    recall: dict[str, float]
    p95_s: float
    missed: tuple[str, ...]  # ids of the questions with no expected act in the first places

    @property
    def passed(self) -> bool:
        """True when every target is met."""
        return (
            min(self.recall[lang] for lang in LANGUAGES) >= TARGET_RECALL
            and self.p95_s < TARGET_P95_S
        )


def p95(seconds: Sequence[float]) -> float:
    """Return the 95th percentile (nearest rank)."""
    if not seconds:
        raise ValueError("no measurements")
    return sorted(seconds)[math.ceil(0.95 * len(seconds)) - 1]


def measure(
    search: Callable[[str], SearchResult], queries: Sequence[Query], acts: Mapping[str, str]
) -> Measurement:
    """Ask every question once. *acts* maps the URL of a document to its act.

    The first question is asked once more before that, so that opening the connections does not
    count. Raises ``SearchEvalError`` when a part of the search is down: the numbers of the
    other part alone would look like a result of the hybrid search.
    """
    if not queries:
        raise SearchEvalError("there are no questions")
    search(queries[0].text)
    seconds: list[float] = []
    rankings: dict[str, list[str]] = {}
    for query in queries:
        start = time.perf_counter()
        result = search(query.text)
        seconds.append(time.perf_counter() - start)
        if result.unavailable:
            raise SearchEvalError(f"search part is down: {', '.join(sorted(result.unavailable))}")
        urls = [hit.document.source_url for hit in result.hits]
        rankings[query.id] = [acts.get(url, url) for url in urls]
    missed = tuple(q.id for q in queries if q.expected.isdisjoint(rankings[q.id]))
    return Measurement(recall_by_language(queries, rankings), p95(seconds), missed)


@dataclass(frozen=True)
class Question:
    """A question of the answer check. No expected act: the corpus does not answer it."""

    id: str
    lang: str
    text: str
    expected: frozenset[str]
    kind: str  # "answerable", "legal" or "off_topic"


def load_questions(path: Path) -> list[Question]:
    """Return the questions of a file; one with no ``expected`` is unanswerable."""
    questions = []
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        expected = frozenset(row.get("expected") or ())
        kind = "answerable" if expected else row["kind"]
        questions.append(Question(row["id"], row["lang"], row["query"], expected, kind))
    return questions


# Row label and the key of its count, in the order of the report.
_COUNTS = (
    ("answerable questions", "answerable"),
    ("expected act cited", "right"),
    ("expected act cited first", "first"),
    ("answered without the expected act", "wrong"),
    ("legal questions the corpus does not answer", "legal"),
    ("of them answered", "legal_answered"),
    ("off-topic questions", "off_topic"),
    ("of them answered", "off_topic_answered"),
    ("citations", "citations"),
    ("citations outside the expected acts", "outside"),
)


def count_answers(
    evaluate: Callable[[str], CitedAnswer], questions: Sequence[Question], acts: Mapping[str, str]
) -> dict[str, Counter[str]]:
    """Decide every question as the page does and count per language."""
    counts = {lang: Counter[str]() for lang in LANGUAGES}
    for question in questions:
        decided = evaluate(question.text)
        if decided.found.unavailable:
            raise SearchEvalError("search part is down")
        result = decided.result
        cited = (
            [acts.get(c.source_url, c.source_url) for c in result.citations]
            if isinstance(result, Answer)
            else []
        )
        count = counts[question.lang]
        count[question.kind] += 1
        count["citations"] += len(cited)
        count["outside"] += sum(act not in question.expected for act in cited)
        if question.kind != "answerable":
            count[f"{question.kind}_answered"] += bool(cited)
        elif question.expected.intersection(cited):
            count["right"] += 1
            count["first"] += cited[0] in question.expected
        else:
            count["wrong"] += bool(cited)
    return counts


def render_answers(title: str, counts: Mapping[str, Counter[str]]) -> str:
    """Return the counts of one question set as a Markdown table."""
    lines = [
        f"## {title}",
        "",
        "| Count | " + " | ".join(LANGUAGES) + " |",
        "|---|" + "---|" * len(LANGUAGES),
        *(
            f"| {label} | " + " | ".join(str(counts[lang][key]) for lang in LANGUAGES) + " |"
            for label, key in _COUNTS
        ),
    ]
    return "\n".join([*lines, ""])


def regressions(sets: Sequence[Mapping[str, Counter[str]]]) -> list[str]:
    """Return the languages that answer more unanswerable questions than recorded."""
    return [
        lang
        for lang, most in MAX_UNANSWERABLE_ANSWERED.items()
        if sum(c[lang]["legal_answered"] + c[lang]["off_topic_answered"] for c in sets) > most
    ]


def render(found: Measurement, model: str, cpu: str, worse: Sequence[str] = ()) -> str:
    """Return the report as Markdown."""
    rows = [
        (f"recall@{RECALL_K}, {lang}", f"{found.recall[lang]:.2f}", f">= {TARGET_RECALL:.2f}")
        for lang in LANGUAGES
    ]
    rows.append(("p95 latency", f"{found.p95_s:.2f} s", f"< {TARGET_P95_S:.0f} s"))
    verdict = "every target is met" if found.passed and not worse else "a target is not met"
    lines = [
        "# Hybrid search eval",
        "",
        "Generated by `scripts/eval_search.py run`. The corpus is `data/eval/sources.md`.",
        "",
        f"**Result: {verdict}.**",
        "",
        "| Measure | Result | Target |",
        "|---|---|---|",
        *(f"| {name} | {value} | {target} |" for name, value, target in rows),
        "",
        f"- Embedding model: `{model}`",
        f"- CPU: {cpu}",
        "- Rerank: none, the search has no rerank step",
        "",
        *(
            [f"more unanswerable questions answered than recorded: {', '.join(worse)}", ""]
            if worse
            else []
        ),
        "## Questions with no expected act in the results",
        "",
        *([f"- {key}" for key in found.missed] or ["None."]),
    ]
    return "\n".join([*lines, ""])


def load(
    store: PostgreSQLStore,
    indexer: DocumentIndexer,
    sources: Sequence[Source],
    texts: Mapping[str, str],
) -> None:
    """Save, approve and index every act. A second run changes nothing."""
    with principal_context(_REVIEWER):
        for number, source in enumerate(sources, start=1):
            text = texts[source.act]
            document_id = store.save_document(
                {
                    "id": str(uuid.uuid5(_NAMESPACE, source.act)),
                    "title": source.title,
                    "content": text,
                    "source": "Search eval",
                    "source_url": source.url,
                }
            )
            store.approve(document_id, expected_hash=text_digest(text))
            indexer.index(document_id)
            print(f"{number} of {len(sources)}: {source.act}")


def _load(args: argparse.Namespace) -> int:
    if os.environ.get(ENABLE_VAR) != "1":
        raise SearchEvalError(f"set {ENABLE_VAR}=1 to confirm that this is an empty test stack")
    sources = load_sources()
    texts = load_texts(sources, args.corpus)
    settings, store = get_settings(), PostgreSQLStore()
    try:
        with EmbeddingClient(settings) as embedder, QdrantStore(settings) as vectors:
            vectors.ensure_collection()
            load(store, DocumentIndexer(store.chunk_store(), embedder, vectors), sources, texts)
    finally:
        store.close()
    return 0


def _run(args: argparse.Namespace) -> int:
    acts = {source.url: source.act for source in load_sources()}
    settings, store = get_settings(), PostgreSQLStore()
    try:
        timeout = settings.search_embedding_timeout  # as the app
        with (
            EmbeddingClient(settings, timeout=timeout) as embedder,
            QdrantStore(settings) as vectors,
        ):
            search = HybridSearch(
                store.search_reader(),
                embedder,
                vectors,
                settings.search_min_similarity,
                foreign_min_similarity=settings.search_foreign_min_similarity,
            )
            found = measure(lambda q: search.search(q, limit=RECALL_K), load_queries(), acts)
            service = CitedAnswerService(search, store.answer_store(), settings.min_confidence)
            evaluate = lambda q: service.evaluate(q, limit=PAGE_HITS)  # noqa: E731
            main_set = [
                *(Question(q.id, q.lang, q.text, q.expected, "answerable") for q in load_queries()),
                *load_questions(UNANSWERABLE_PATH),
            ]
            tables = {
                "Answers, the questions that set the limit": count_answers(
                    evaluate, main_set, acts
                ),
                "Answers, held-out questions": count_answers(
                    evaluate, load_questions(HELDOUT_PATH), acts
                ),
            }
    finally:
        store.close()
    worse = regressions(list(tables.values()))
    report = render(found, settings.embedding_model, cpu_model(), worse)
    report = "\n".join([report, *(render_answers(*item) for item in tables.items())])
    args.report.write_text(report, encoding="utf-8")
    print(f"{args.report}: {found.recall}, p95 {found.p95_s:.2f} s")
    if worse:
        print(f"more unanswerable questions answered than recorded: {worse}", file=sys.stderr)
    return 0 if found.passed and not worse else 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    commands = parser.add_subparsers(required=True)
    load_command = commands.add_parser("load", help="put the corpus into an empty stack")
    load_command.add_argument("--corpus", type=Path, default=REPO_ROOT / "data" / "eval" / "corpus")
    load_command.set_defaults(call=_load)
    run = commands.add_parser("run", help="ask the questions and write the report")
    run.add_argument("--report", type=Path, default=REPORT_PATH)
    run.set_defaults(call=_run)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return args.call(args)
    except (
        CorpusError,
        EmbeddingConfigError,
        OSError,
        SearchEvalError,
        SearchSourceError,
        SearchUnavailableError,
    ) as exc:
        print(f"eval stopped: {exc}", file=sys.stderr)
    except (SQLAlchemyError, VectorStoreError) as exc:
        # The class name only: a database error text can hold a URL or a value.
        print(f"eval stopped: {type(exc).__name__}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())

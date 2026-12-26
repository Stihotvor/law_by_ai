"""Corpus list, query set and recall metric that the search evals share (ADR-0009).

``data/eval/sources.md`` lists the acts, and ``data/eval/queries.jsonl`` holds the questions
with the acts that answer them. The texts are read from ``data/eval/corpus/``, one UTF-8 file
per act (``DU/1964/59`` is ``DU_1964_59.txt``).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from agents.document_processor import DocumentProcessorAgent
from core.chunks import DocumentChunk

REPO_ROOT = Path(__file__).resolve().parents[2]
EVAL_DIR = REPO_ROOT / "data" / "eval"
SOURCES_PATH = EVAL_DIR / "sources.md"
QUERIES_PATH = EVAL_DIR / "queries.jsonl"
CORPUS_DIR = EVAL_DIR / "corpus"

LANGUAGES = ("pl", "en", "uk")
RECALL_K = 5  # the target of the charter is recall@5
TARGET_RECALL = 0.80  # for each language

_ROW = re.compile(
    r"\| (?P<act>DU/\d{4}/\d{1,4}) \| (?P<title>[^|]+) \| (?P<area>[^|]+) \| (?P<url>\S+) \|"
)


class CorpusError(ValueError):
    """The list, the questions or the texts are incomplete or invalid."""


@dataclass(frozen=True)
class Source:
    """One act of the corpus."""

    act: str
    title: str
    area: str
    url: str


@dataclass(frozen=True)
class Query:
    """One question. ``expected`` holds the acts that answer it."""

    id: str
    lang: str
    text: str
    expected: frozenset[str]


def load_sources(path: Path = SOURCES_PATH) -> list[Source]:
    """Return the acts of the table in *path*. Raises ``CorpusError`` for a bad table."""
    sources: list[Source] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.startswith("| DU"):
            continue
        row = _ROW.fullmatch(line)
        if row is None:
            raise CorpusError(f"{path.name}:{number}: not a valid row")
        sources.append(Source(**row.groupdict()))
    if not sources:
        raise CorpusError(f"{path.name}: no acts")
    if len({source.act for source in sources}) != len(sources):
        raise CorpusError(f"{path.name}: an act is listed twice")
    return sources


def load_queries(path: Path = QUERIES_PATH) -> list[Query]:
    """Return the questions. Raises ``CorpusError`` for a bad line or a repeated id."""
    queries: list[Query] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        try:
            row = json.loads(line)
            query = Query(row["id"], row["lang"], row["query"].strip(), frozenset(row["expected"]))
        except (ValueError, KeyError, TypeError, AttributeError):
            raise CorpusError(f"{path.name}:{number}: not a valid question") from None
        if query.lang not in LANGUAGES or not query.text or not query.expected:
            raise CorpusError(f"{path.name}:{number}: not a valid question")
        queries.append(query)
    if len({query.id for query in queries}) != len(queries):
        raise CorpusError(f"{path.name}: an id is used twice")
    return queries


def corpus_file(act: str, folder: Path = CORPUS_DIR) -> Path:
    """Return the text file of *act*."""
    return folder / f"{act.replace('/', '_')}.txt"


def load_texts(sources: Iterable[Source], folder: Path = CORPUS_DIR) -> dict[str, str]:
    """Return the text of every act. Raises ``CorpusError`` when one is missing or blank.

    A part of the corpus would give a recall that is too good, so there is no partial result.
    """
    texts: dict[str, str] = {}
    missing: list[str] = []
    for source in sources:
        path = corpus_file(source.act, folder)
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        if text.strip():
            texts[source.act] = text
        else:
            missing.append(source.act)
    if missing:
        raise CorpusError(f"{len(missing)} acts have no text in {folder}, first: {missing[0]}")
    return texts


def make_chunks(texts: Mapping[str, str]) -> list[DocumentChunk]:
    """Split the texts as the app does. ``document_id`` is the act."""
    processor = DocumentProcessorAgent()
    return [
        chunk
        for act, text in texts.items()
        for chunk in processor.chunk({"id": act, "content": text, "source_url": act})
    ]


def recall_at_k(ranked: Sequence[str], expected: frozenset[str], k: int = RECALL_K) -> float:
    """Return the share of *expected* in the first *k* different entries of *ranked*."""
    if not expected:
        raise ValueError("expected must not be empty")
    if k < 1:
        raise ValueError("k must be at least 1")
    first = list(dict.fromkeys(ranked))[:k]
    return len(expected.intersection(first)) / len(expected)


def recall_by_language(
    queries: Sequence[Query], rankings: Mapping[str, Sequence[str]], k: int = RECALL_K
) -> dict[str, float]:
    """Return the mean recall of each language. *rankings* maps a query id to its acts."""
    values: dict[str, list[float]] = {}
    for query in queries:
        values.setdefault(query.lang, []).append(recall_at_k(rankings[query.id], query.expected, k))
    return {lang: sum(found) / len(found) for lang, found in values.items()}

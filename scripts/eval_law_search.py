"""Measure where the expected article ranks on "Law on a date": ``docs/evals/law-search.md``.

Needs the database, Qdrant and the embedding server of the settings, with the laws of
``data/eval/law_search.json`` and no other law saved and indexed (``update_law_versions``).
It only reads.

    PYTHONPATH=src uv run python scripts/eval_law_search.py --model-note "8-bit ONNX, CPU"

Exit code 2, and no report, when the numbers would mislead.
"""

import argparse
import hashlib
import sys
from collections.abc import Sequence
from pathlib import Path

from sqlalchemy import create_engine

from config.settings import get_settings
from core.embeddings import EmbeddingClient
from core.law_versions.search import LawWordingSearch
from core.search.errors import SearchSourceError
from evals.law_search import (
    GuardedEmbedder,
    GuardedIndex,
    LawSearchEvalError,
    check_ready,
    load_questions,
    measure,
    render,
)
from evals.machine import cpu_model
from plugins.relational_db.law_versions import PostgresLawVersionStore
from storage.qdrant_law import QdrantLawStore

ROOT = Path(__file__).resolve().parents[1]
QUESTIONS = ROOT / "data" / "eval" / "law_search.json"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model-note", required=True, help="which build of the model the server runs"
    )
    parser.add_argument("--report", type=Path, default=ROOT / "docs" / "evals" / "law-search.md")
    args = parser.parse_args(argv)
    settings = get_settings()
    day, questions = load_questions(QUESTIONS)
    engine = create_engine(settings.postgres_url)
    try:
        versions = PostgresLawVersionStore(engine)
        with (
            EmbeddingClient(settings, timeout=settings.search_embedding_timeout) as embedder,
            QdrantLawStore(settings) as vectors,
        ):
            builds, review = check_ready(versions, vectors, day, questions)
            guarded = GuardedEmbedder(embedder)
            guarded.embed_query(questions[0].text)  # a cold model must not stop the first question
            search = LawWordingSearch(
                versions, guarded, GuardedIndex(vectors), settings.search_min_similarity
            )
            results = measure(search, questions, day, review)
    except (LawSearchEvalError, SearchSourceError) as error:  # readiness reads the vector store
        print(f"no report: {error}", file=sys.stderr)
        return 2
    finally:
        engine.dispose()
    facts = {
        "Questions": hashlib.sha256(QUESTIONS.read_bytes()).hexdigest()[:12],
        "Model": f"{settings.embedding_model} ({args.model_note})",
        "Vector size": str(settings.qdrant_vector_size),
        "Query prefix": f"`{settings.embedding_query_prefix}`",
        "Document prefix": f"`{settings.embedding_document_prefix}`",
        "Lowest similarity": str(settings.search_min_similarity),
        "CPU": cpu_model(),
    }
    args.report.write_text(render(results, day, builds, facts), encoding="utf-8")
    print(f"wrote {args.report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

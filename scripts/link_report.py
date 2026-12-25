"""Report on the links between laws, and measure their precision with a person.

    python scripts/link_report.py extract --out DIR [--texts DIR] [--size 100] [--seed 388]
    python scripts/link_report.py score DIR/sample.csv

``extract`` reads the approved laws from PostgreSQL, stores their links and writes
``report.md`` and ``sample.csv``. With ``--texts`` it reads files named like
``DU_2024_400.txt`` instead and does not use a database.

The column ``owner_judgement`` of the sample is empty on purpose. A person who read the
source writes ``correct`` or ``wrong``. Then ``score`` computes the precision.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import math
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

from sqlalchemy import create_engine

from agents.knowledge_graph.extraction import Extraction, FoundLink, extract_links
from config.settings import get_settings
from core.document_links import DocumentLink, LawDocument
from core.law_keys import law_of
from plugins.relational_db.document_links import PostgresDocumentLinkStore
from plugins.relational_db.postgres import apply_tenant_rls

COLUMNS = (
    "nr",
    "relationship",
    "source_key",
    "target_key",
    "quote",
    "source_url",
    "owner_judgement",
    "owner_note",
)
JUDGEMENTS = ("correct", "wrong")
_Z95 = 1.96  # normal quantile of a 95 % interval


def read_texts(folder: Path) -> Iterator[LawDocument]:
    """Law texts from files named ``DU_2024_400.txt``."""
    for path in sorted(folder.glob("*.txt")):
        key = path.stem.replace("_", "/")
        yield LawDocument(path.stem, None, key, path.name, path.read_text(encoding="utf-8"))


def read_store(store: PostgresDocumentLinkStore) -> Iterator[LawDocument]:
    """The laws of the graph from PostgreSQL, one at a time."""
    for document_id in store.current_law_ids():
        document = store.read_law(document_id)
        if document is not None:
            yield document


def cell(value: str) -> str:
    """A CSV cell that a spreadsheet does not run as a formula (the text is untrusted)."""
    return f"'{value}" if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def write_sample(
    path: Path, links: list[tuple[LawDocument, FoundLink]], size: int, seed: int
) -> int:
    """Write a random sample with an empty judgement column; return its size."""

    def draw(item: tuple[LawDocument, FoundLink]) -> str:
        # A hash with the seed gives a fair draw that anyone can repeat.
        edge = item[1].edge
        text = f"{seed}|{edge.source_key}|{edge.relationship}|{edge.target_key}"
        return hashlib.sha256(text.encode()).hexdigest()

    chosen = sorted(links, key=draw)[:size]
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(COLUMNS)
        for number, (document, link) in enumerate(chosen, 1):
            edge = link.edge
            row = (edge.relationship.value, edge.source_key, edge.target_key, link.quote)
            writer.writerow([number, *map(cell, row), cell(document.source_url), "", ""])
    return len(chosen)


def report(results: list[Extraction], sample_size: int, seed: int) -> str:
    """The report as Markdown. It states no precision: only ``score`` can."""
    kinds = Counter(link.edge.relationship.value for r in results for link in r.links)
    reasons = Counter(miss.reason.value for r in results for miss in r.unresolved)
    known = {r.law_key for r in results}
    outside = Counter(
        law_of(link.edge.target_key)
        for r in results
        for link in r.links
        if law_of(link.edge.target_key) not in known
    )
    lines = [
        "# Links between laws: extraction report",
        "",
        f"- Laws read: {len(results)}",
        f"- Articles: {sum(len(r.articles) for r in results)}",
        f"- Links: {sum(kinds.values())}",
        f"- Unresolved references: {sum(reasons.values())}",
        f"- Laws cut by the link limit: {sum(r.truncated for r in results)}",
        f"- Sample: {sample_size} links, seed {seed}",
        "- Precision: **not measured**. It needs the owner judgement in `sample.csv`.",
        "",
        "| Link type | Count |",
        "|---|---|",
        *(f"| {kind} | {count} |" for kind, count in sorted(kinds.items())),
        "",
        "| Unresolved because | Count |",
        "|---|---|",
        *(f"| {reason} | {count} |" for reason, count in sorted(reasons.items())),
        "",
        f"Links to laws that are not in the corpus: {sum(outside.values())}. Most named:",
        "",
        "| Law | Links |",
        "|---|---|",
        *(f"| {law} | {count} |" for law, count in outside.most_common(20)),
    ]
    return "\n".join(lines) + "\n"


def extract(
    documents: Iterable[LawDocument],
    out: Path,
    size: int,
    seed: int,
    save: Callable[[LawDocument, list[DocumentLink]], object] | None = None,
) -> list[Extraction]:
    """Extract the links of all documents, pass them to *save*, and write both files."""
    results: list[Extraction] = []
    links: list[tuple[LawDocument, FoundLink]] = []
    for document in documents:
        found = extract_links(document.law_key, document.content)
        if save is not None:
            save(document, found.rows())
        results.append(found)
        # Keep the id and the URL only: the text of all laws does not fit in memory.
        slim = LawDocument(document.id, None, document.law_key, document.source_url, "")
        links += [(slim, link) for link in found.links]
    out.mkdir(parents=True, exist_ok=True)
    written = write_sample(out / "sample.csv", links, size, seed)
    (out / "report.md").write_text(report(results, written, seed), encoding="utf-8")
    return results


def wilson(correct: int, total: int) -> tuple[float, float]:
    """95 % Wilson interval of a share."""
    share, z2 = correct / total, _Z95**2
    middle = share + z2 / (2 * total)
    spread = _Z95 * math.sqrt(share * (1 - share) / total + z2 / (4 * total**2))
    return (middle - spread) / (1 + z2 / total), (middle + spread) / (1 + z2 / total)


def score(path: Path) -> str:
    """Precision of a judged sample. Raises ``ValueError`` when a judgement is missing."""
    with path.open(encoding="utf-8-sig", newline="") as file:
        # A spreadsheet with Polish settings saves with semicolons.
        delimiter = ";" if ";" in file.readline() else ","
        file.seek(0)
        rows = list(csv.DictReader(file, delimiter=delimiter))
    values = [(row.get("owner_judgement") or "").strip().lower() for row in rows]
    open_rows = [row.get("nr") for row, v in zip(rows, values, strict=True) if v not in JUDGEMENTS]
    if not rows or open_rows:
        raise ValueError(f"{len(open_rows)} of {len(rows)} rows have no correct/wrong judgement")
    correct = values.count("correct")
    low, high = wilson(correct, len(rows))
    return (
        f"Precision: {correct}/{len(rows)} = {correct / len(rows):.1%} "
        f"(95 % interval {low:.1%} to {high:.1%})"
    )


def main(argv: list[str] | None = None) -> int:
    """Run one command; return the exit code."""
    parser = argparse.ArgumentParser(description="Links between laws: report and precision")
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("extract")
    make.add_argument("--out", type=Path, required=True)
    make.add_argument("--texts", type=Path)
    make.add_argument("--size", type=int, default=100)
    make.add_argument("--seed", type=int, default=388)
    judge = commands.add_parser("score")
    judge.add_argument("sample", type=Path)
    args = parser.parse_args(argv)
    if args.command == "score":
        try:
            print(score(args.sample))
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
        return 0
    if args.texts is not None:
        results = extract(read_texts(args.texts), args.out, args.size, args.seed)
    else:
        engine = create_engine(get_settings().postgres_url, pool_size=1, max_overflow=0)
        apply_tenant_rls(engine)
        try:
            store = PostgresDocumentLinkStore(engine)
            results = extract(
                read_store(store), args.out, args.size, args.seed, store.replace_links
            )
        finally:
            engine.dispose()
    print(f"{len(results)} laws, {sum(len(r.links) for r in results)} links: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

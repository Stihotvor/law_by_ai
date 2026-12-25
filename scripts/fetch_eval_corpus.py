"""Download the texts of the search eval corpus from the Sejm ELI API.

Reads the acts of ``data/eval/sources.md``, takes the consolidated text of each one and writes
it to ``data/eval/corpus/`` with the PDF parser of the app. An act that has a file is skipped:
the results of two evals can be compared only when the texts are the same. The Sejm replaces a
consolidated text after a change of the law, so delete a file only to renew the corpus.

Usage::

    PYTHONPATH=src uv run python scripts/fetch_eval_corpus.py
"""

import argparse
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import httpx

from agents.fetch.errors import FetchError
from agents.fetch.formats.pdf import PdfParser
from evals.search_corpus import CORPUS_DIR, CorpusError, Source, corpus_file, load_sources

PAUSE_S = 0.5  # between two acts; the API documents no limit, so stay polite
TIMEOUT_S = 90.0  # the largest codes are PDF files of a few MB
_CONSOLIDATED = "U"  # type of the text "ujednolicony" in the list of the API


def fetch(client: httpx.Client, source: Source) -> str:
    """Return the consolidated text of *source*. Raises ``CorpusError`` when it has none."""
    meta = client.get(source.url).raise_for_status().json()
    files = [text["fileName"] for text in meta.get("texts", []) if text["type"] == _CONSOLIDATED]
    if not files:
        raise CorpusError(f"{source.act}: no consolidated text")
    pdf = client.get(f"{source.url}/text/{_CONSOLIDATED}/{files[0]}").raise_for_status()
    return PdfParser().parse(pdf.content) + "\n"


def fetch_all(
    client: httpx.Client, sources: Sequence[Source], folder: Path, pause: float = PAUSE_S
) -> int:
    """Write the texts that are not in *folder* yet and return how many."""
    folder.mkdir(parents=True, exist_ok=True)
    written = 0
    for source in sources:
        path = corpus_file(source.act, folder)
        if path.exists():
            continue
        text = fetch(client, source)
        path.write_text(text, encoding="utf-8")
        written += 1
        print(f"{source.act}: {len(text)} characters")
        time.sleep(pause)
    return written


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("--out", type=Path, default=CORPUS_DIR)
    args = parser.parse_args(argv)
    try:
        with httpx.Client(timeout=TIMEOUT_S) as client:
            print(f"{fetch_all(client, load_sources(), args.out)} texts written")
    except (httpx.HTTPError, FetchError, CorpusError) as exc:
        print(f"stopped: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

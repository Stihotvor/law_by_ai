"""Replay the amending acts of a law between two consolidated texts and report the result.

    python scripts/law_versions.py DU/1964/93 DU/2023/1610 DU/2024/1061 --out law-versions

Downloads from the Sejm ELI API into ``--out/cache``. Writes ``report.md`` with the share of
instructions applied, the articles that differ from the second text, and a table of amended
articles to check by hand. ``--save`` also stores the versions.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import httpx
from sqlalchemy import create_engine

from config.settings import get_settings
from core.law_versions.amendments import Operation, operations
from core.law_versions.build import ArticleVersion, build_versions
from core.law_versions.html import Unit, parse_act
from core.law_versions.replay import UNCHANGED, articles_of, replay, verify
from plugins.relational_db.law_versions import PostgresLawVersionStore

API = "https://api.sejm.gov.pl/eli/acts"
# An act can bring some of its changes into force long after the date the API lists for it.
LOOK_AROUND = timedelta(days=400)
CHECK_ROWS = 10
CELL = 400  # characters of a wording in the table


def _get(cache: Path, path: str, fresh: bool = False) -> str:
    target = cache / path.replace("/", "-")
    if fresh or not target.exists():
        response = httpx.get(f"{API}/{path}", timeout=60, follow_redirects=True)
        response.raise_for_status()
        target.write_bytes(response.content)
    return target.read_text(encoding="utf-8")


def _meta(cache: Path, act: str, fresh: bool = False) -> dict:
    return json.loads(_get(cache, act, fresh))


def _articles(cache: Path, act: str) -> dict[str, Unit]:
    return articles_of(parse_act(_get(cache, f"{act}/text.html")))


def _operations(cache: Path, law: dict, after: date, until: date) -> tuple[list[Operation], list]:
    ops: list[Operation] = []
    unread = []
    for ref in law["references"].get("Akty zmieniające", []):
        listed = date.fromisoformat(ref["date"]) if ref.get("date") else None
        if listed and not after - LOOK_AROUND <= listed <= until + LOOK_AROUND:
            continue
        act = _meta(cache, ref["id"])
        if not act.get("textHTML") or not act.get("promulgation"):
            if listed is None or listed <= until:  # it can change the wording in the period
                unread.append(ref["id"])
            continue
        published = date.fromisoformat(act["promulgation"])
        units = list(_articles(cache, ref["id"]).values())
        ops.extend(
            replace(op, source=f"{ref['id']} {op.source}")
            for op in operations(units, law["title"], published)
        )
    return ops, unread


def _save(law_id: str, versions: list[ArticleVersion], until: date) -> None:
    engine = create_engine(get_settings().postgres_url)
    try:
        added = PostgresLawVersionStore(engine).save(law_id, versions, until)
    finally:
        engine.dispose()
    print(f"{len(versions)} versions: {'saved' if added else 'already stored'}")


def _cell(text: str | None) -> str:
    text = (text or "(brak)").replace("\n", " ").replace("|", "\\|")
    return text if len(text) <= CELL else text[:CELL] + "…"


def report(law_id: str, first: str, second: str, cache: Path, save: bool = False) -> str:
    law = _meta(cache, law_id, fresh=True)  # its list of amendments grows
    after, until = (
        date.fromisoformat(_meta(cache, act)["legalStatusDate"]) for act in (first, second)
    )
    ops, unread = _operations(cache, law, after, until)
    base, checkpoint = _articles(cache, first), _articles(cache, second)
    result = replay(base, ops, after, until)
    ahead = replay(result.articles, ops, until, date.max)
    mismatched = verify(result.articles, checkpoint, ahead.articles)
    if save:
        if unread:
            raise SystemExit(f"not saved: amending acts without HTML: {', '.join(unread)}")
        printed = [op.article for op, why in ahead.failed if why == UNCHANGED]
        _save(
            law_id,
            build_versions(
                law_id, result, after, [*mismatched, *printed], verify(result.articles, checkpoint)
            ),
            until,
        )
    due = [op for op in ops if op.effective is None or after < op.effective <= until]
    changed = sorted({op.article for op in due if op.article})
    lines = [
        f"# Article versions: {law_id}, {first} ({after}) to {second} ({until})",
        "",
        f"- Operations due in the period: {len(due)}, applied: {len(due) - len(result.failed)}.",
        f"- Articles in the second text: {len(checkpoint)}, different after replay: "
        f"{len(mismatched)}: {', '.join(mismatched) or 'none'}.",
        f"- Articles named by an operation: {len(changed)}, of those different: "
        f"{len(set(changed) & set(mismatched))}.",
        f"- Amending acts without HTML: {', '.join(unread) or 'none'}.",
        "",
        "## Operations that failed",
        "",
        *(f"- {op.source}: {why}: {op.instruction[:200]}" for op, why in result.failed),
        "",
        "## Check by hand",
        "",
        "| Article | From | Before | After | Source | Correct? |",
        "|---|---|---|---|---|---|",
    ]
    rows = [n for n in changed if n not in mismatched and len(result.versions.get(n, [])) > 1]
    for number in rows[:: max(len(rows) // CHECK_ROWS, 1)][:CHECK_ROWS]:
        old, new = result.versions[number][-2:]
        act = new.source.partition(" ")[0]
        link = f"[{new.source}]({API}/{act}/text.html)"
        lines.append(
            f"| {number} | {new.valid_from} | {_cell(old.text)} | {_cell(new.text)} | {link} | |"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("law")
    parser.add_argument("first")
    parser.add_argument("second")
    parser.add_argument("--out", type=Path, default=Path("law-versions"))
    parser.add_argument("--save", action="store_true", help="store the versions in PostgreSQL")
    args = parser.parse_args(argv)
    cache = args.out / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    text = report(args.law, args.first, args.second, cache, args.save)
    name = f"report-{args.second.replace('/', '-')}.md"
    (args.out / name).write_text(text, encoding="utf-8")
    print(text.split("## Check by hand")[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())

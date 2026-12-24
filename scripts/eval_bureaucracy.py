"""Write the eval report of the bureaucracy assistant: ``docs/evals/bureaucracy.md``.

Runs every question of ``evals.bureaucracy_assistant`` on the seed procedures, with no
database and no model. The report lists the result of each question, the steps with their
citations, and the link status of each citation.

The owner fills the ``Judgement`` column with ``correct`` or ``wrong``. The script never
fills it. A rerun keeps a judgement while the expected and the actual result of its
question stay the same, and clears it when one of them changes.

Usage::

    PYTHONPATH=src uv run python scripts/eval_bureaucracy.py                # no network
    PYTHONPATH=src uv run python scripts/eval_bureaucracy.py --check-links  # GET each link

Without ``--check-links`` each link shows "not checked". Exit code 1 means that a checked
link did not return HTTP 200.
"""

import argparse
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import cast

import httpx

from agents.bureaucracy_assistant import BureaucracyAssistantAgent, Checklist
from agents.bureaucracy_assistant.lexical_retriever import LexicalRetriever
from core.llm.errors import LLMNotConfiguredError
from core.procedures import (
    Procedure,
    ProcedureRepository,
    ProcedureService,
    ProcedureSummary,
    parse_procedure_yaml,
)
from evals.bureaucracy_assistant import ADVICE, IN_SCOPE, IN_SCOPE_PL, IN_SCOPE_UK, OFF_TOPIC

REPO_ROOT = Path(__file__).resolve().parents[1]
SEED_DIR = REPO_ROOT / "data" / "procedures"
REPORT_PATH = REPO_ROOT / "docs" / "evals" / "bureaucracy.md"

SUGGESTED_MIN_CONFIDENCE = 0.5
SWEEP = (0.1, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.85, 0.9)
NOT_CHECKED = "not checked"
OK_STATUS = "200"
NO_STEPS = "no steps"
JUDGEMENTS = ("correct", "wrong")
# One slow government page must not hold the run.
LINK_TIMEOUT_S = 20.0

_QUESTION_HEADER = "| # | Set | Question | Expected | Result | Confidence | Judgement |"


@dataclass(frozen=True)
class Case:
    """One eval question. ``expected`` is a procedure slug or ``NO_STEPS``."""

    group: str
    question: str
    expected: str


@dataclass(frozen=True)
class Row:
    """The result of one question. ``judgement`` is empty until the owner fills it."""

    case: Case
    result: str
    confidence: float | None
    judgement: str = ""

    @property
    def matches(self) -> bool:
        return self.result == self.case.expected


CASES: tuple[Case, ...] = (
    *(Case("English", q, slug) for q, slug in IN_SCOPE),
    *(Case("Polish", q, slug) for q, slug in IN_SCOPE_PL),
    *(Case("Ukrainian", q, slug) for q, slug in IN_SCOPE_UK),
    *(Case("Off-topic", q, NO_STEPS) for q in OFF_TOPIC),
    *(Case("Advice", q, NO_STEPS) for q in ADVICE),
)


class _SeedRepository:
    """The read part of the procedure store over the seed files."""

    def __init__(self, procedures: Sequence[Procedure]) -> None:
        self._items = {p.slug: p.model_copy(update={"revision": 1}) for p in procedures}

    def get(self, slug: str) -> Procedure | None:
        return self._items.get(slug)

    def list(self) -> list[ProcedureSummary]:
        now = datetime.now(UTC)
        return [
            ProcedureSummary(
                slug=p.slug, title=p.title, revision=1, updated_at=now, aliases=p.aliases
            )
            for p in self._items.values()
        ]


class _NoModel:
    """No model: a question that names two procedures is refused."""

    def chat(self, agent_name: str, messages: list[dict[str, str]]) -> str:
        raise LLMNotConfiguredError(f"the eval runs without a model for {agent_name}")


def load_procedures(directory: Path = SEED_DIR) -> list[Procedure]:
    """Parse the seed files, sorted by file name."""
    return [
        parse_procedure_yaml(path.read_text(encoding="utf-8"), date.today(), source=path.name)
        for path in sorted(directory.glob("*.yaml"))
    ]


def run_cases(
    procedures: Sequence[Procedure], min_confidence: float, cases: Sequence[Case] = CASES
) -> list[Row]:
    """Answer every case with the real retriever and agent."""
    service = ProcedureService(cast(ProcedureRepository, _SeedRepository(procedures)))
    agent = BureaucracyAssistantAgent(
        LexicalRetriever(service), service, _NoModel(), min_confidence
    )
    rows: list[Row] = []
    for case in cases:
        answer = agent.answer(case.question)
        if isinstance(answer, Checklist):
            rows.append(Row(case, answer.slug, answer.answer.confidence))
        else:
            rows.append(Row(case, NO_STEPS, None))
    return rows


def link_status(url: str, client: httpx.Client) -> str:
    """Return the HTTP status of *url* after redirects, or the error class name."""
    try:
        with client.stream("GET", url) as response:
            return str(response.status_code)
    except httpx.HTTPError as exc:
        return f"failed: {type(exc).__name__}"


def check_links(urls: Sequence[str], client: httpx.Client) -> dict[str, str]:
    """Return the status of each distinct URL."""
    return {url: link_status(url, client) for url in dict.fromkeys(urls)}


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def read_judgements(report: str) -> dict[tuple[str, str, str], str]:
    """Return the filled judgements of an old report by (question, expected, result).

    Raises ``ValueError`` for a value that is not in ``JUDGEMENTS``, so a typing error is
    never dropped without a word.
    """
    found: dict[tuple[str, str, str], str] = {}
    lines = report.splitlines()
    if _QUESTION_HEADER not in lines:
        return found
    for line in lines[lines.index(_QUESTION_HEADER) + 2 :]:
        if not line.startswith("|"):
            break
        _, _, question, expected, result, _, judgement = _cells(line)
        if not judgement:
            continue
        if judgement.lower() not in JUDGEMENTS:
            raise ValueError(f"judgement must be one of {JUDGEMENTS}, got {judgement!r}")
        found[question, expected, result] = judgement.lower()
    return found


def with_judgements(rows: Sequence[Row], old: Mapping[tuple[str, str, str], str]) -> list[Row]:
    """Copy the owner's judgements to the rows whose expected and actual result are the same."""
    return [
        Row(
            r.case,
            r.result,
            r.confidence,
            old.get((r.case.question, r.case.expected, r.result), ""),
        )
        for r in rows
    ]


def _group_table(rows: Sequence[Row]) -> list[str]:
    lines = ["| Set | As expected | No steps instead | Wrong steps |", "|---|---|---|---|"]
    for group in dict.fromkeys(r.case.group for r in rows):
        own = [r for r in rows if r.case.group == group]
        good = sum(r.matches for r in own)
        refused = sum(not r.matches and r.result == NO_STEPS for r in own)
        wrong = len(own) - good - refused
        lines.append(f"| {group} | {good} of {len(own)} | {refused} | {wrong} |")
    return lines


def _sweep_table(procedures: Sequence[Procedure]) -> list[str]:
    lines = ["| `min_confidence` | As expected | Wrong steps |", "|---|---|---|"]
    for value in SWEEP:
        rows = run_cases(procedures, value)
        good = sum(r.matches for r in rows)
        wrong = sum(not r.matches and r.result != NO_STEPS for r in rows)
        lines.append(f"| {value} | {good} of {len(rows)} | {wrong} |")
    return lines


def _question_table(rows: Sequence[Row]) -> list[str]:
    lines = [_QUESTION_HEADER, "|---|---|---|---|---|---|---|"]
    for number, row in enumerate(rows, start=1):
        confidence = "" if row.confidence is None else f"{row.confidence:.2f}"
        lines.append(
            f"| {number} | {row.case.group} | {row.case.question} | {row.case.expected} "
            f"| {row.result} | {confidence} | {row.judgement} |"
        )
    return lines


def _step_tables(procedures: Sequence[Procedure], links: Mapping[str, str]) -> list[str]:
    lines: list[str] = []
    for procedure in procedures:
        lines += [
            f"### {procedure.slug}: {procedure.title}",
            "",
            "| Step | Text | Citation | Last checked | Link status |",
            "|---|---|---|---|---|",
        ]
        lines += [
            f"| `{s.key}` | {s.text} | <{s.source_url}> | {s.last_checked} "
            f"| {links.get(s.source_url, NOT_CHECKED)} |"
            for s in procedure.steps
        ]
        lines.append("")
    return lines


def _link_summary(urls: Sequence[str], links: Mapping[str, str]) -> list[str]:
    distinct = list(dict.fromkeys(urls))
    unchecked = [u for u in distinct if u not in links]
    failed = [u for u in distinct if u in links and links[u] != OK_STATUS]
    good = len(distinct) - len(unchecked) - len(failed)
    return [
        f"{len(distinct)} distinct links: {good} returned 200, {len(failed)} failed, "
        f"{len(unchecked)} not checked.",
        *([""] if failed else []),
        *(f"- <{url}>: {links[url]}" for url in failed),
    ]


def render(procedures: Sequence[Procedure], rows: Sequence[Row], links: Mapping[str, str]) -> str:
    """Return the report as Markdown."""
    urls = [s.source_url for p in procedures for s in p.steps]
    judged = [r for r in rows if r.judgement]
    correct = sum(r.judgement == "correct" for r in judged)
    lines = [
        "# Bureaucracy assistant eval",
        "",
        "Generated by `scripts/eval_bureaucracy.py`. Only the Judgement column is edited by hand.",
        "The run uses the seed procedures and no model.",
        "",
        "## Owner judgement",
        "",
        f"Judged: {len(judged)} of {len(rows)}. Judged correct: {correct} of {len(rows)} "
        "(the target is 90 percent).",
        "Write `correct` or `wrong` in the Judgement column of the question table. Judge what the",
        "user gets, not whether it equals the Expected column.",
        "",
        "## Result by set",
        "",
        *_group_table(rows),
        "",
        "## Suggested `min_confidence`",
        "",
        f"Suggested value: **{SUGGESTED_MIN_CONFIDENCE}** (the current default).",
        "",
        "The score depends on the number of matched question words: 0.67 for one, 0.80 for two,",
        "0.86 for three. A procedure that explains the question less well than another one gets",
        "half of that, always below 0.5. A question that matches no alias scores 0. So 0.5 lies",
        "between the weaker readings and the weakest real match. A value above 0.67 refuses every",
        "question that names only PESEL, NIP or MOS.",
        "",
        "This question set gives the same result from 0.1 to 0.6. It shows that 0.7 is too high,",
        "but it cannot show that 0.5 is better than 0.4 or 0.6.",
        "",
        *_sweep_table(procedures),
        "",
        "## Questions",
        "",
        *_question_table(rows),
        "",
        "## Links",
        "",
        *_link_summary(urls, links),
        "",
        "## Steps and citations",
        "",
        "An answer shows all steps of its procedure, each with its citation.",
        "",
        *_step_tables(procedures, links),
    ]
    return "\n".join(lines).rstrip() + "\n"


def _client() -> httpx.Client:
    return httpx.Client(timeout=LINK_TIMEOUT_S, follow_redirects=True)


def main(
    argv: Sequence[str],
    *,
    path: Path = REPORT_PATH,
    make_client: Callable[[], httpx.Client] = _client,
) -> int:
    """Write the report to *path*. Return 1 if a checked link did not return 200."""
    parser = argparse.ArgumentParser(description="Write the bureaucracy assistant eval report.")
    parser.add_argument("--check-links", action="store_true", help="GET each cited link")
    args = parser.parse_args(argv)
    old = read_judgements(path.read_text(encoding="utf-8")) if path.exists() else {}
    procedures = load_procedures()
    rows = with_judgements(run_cases(procedures, SUGGESTED_MIN_CONFIDENCE), old)
    links: dict[str, str] = {}
    if args.check_links:
        with make_client() as client:
            links = check_links([s.source_url for p in procedures for s in p.steps], client)
    path.write_text(render(procedures, rows, links), encoding="utf-8")
    print(f"wrote {path.name}: {len(rows)} questions, {len(links)} links checked")
    return int(any(status != OK_STATUS for status in links.values()))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

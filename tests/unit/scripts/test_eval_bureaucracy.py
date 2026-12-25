"""The bureaucracy eval report: results, link status and the owner's judgement column."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "eval_bureaucracy.py"
REPORT = ROOT / "docs" / "evals" / "bureaucracy.md"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("eval_bureaucracy", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ev = _load()
PROCEDURES = ev.load_procedures()
URLS = [s.source_url for p in PROCEDURES for s in p.steps]


def _client(handler: object) -> httpx.Client:
    transport = httpx.MockTransport(handler)  # type: ignore[arg-type]
    return httpx.Client(transport=transport, follow_redirects=True)


def _no_network() -> httpx.Client:
    pytest.fail("the network must not be used")


def _question_line(report: str, question: str) -> str:
    return next(line for line in report.splitlines() if f"| {question} |" in line)


def _fill(path: Path, question: str, judgement: str) -> None:
    report = path.read_text(encoding="utf-8")
    line = _question_line(report, question)
    path.write_text(report.replace(line, line[: -len(" |")] + f"{judgement} |"), encoding="utf-8")


def test_default_run_checks_no_link_and_leaves_the_judgement_empty(tmp_path: Path) -> None:
    path = tmp_path / "report.md"
    assert ev.main([], path=path, make_client=_no_network) == 0
    report = path.read_text(encoding="utf-8")
    assert f"0 returned 200, 0 failed, {len(set(URLS))} not checked" in report
    assert "| 200 |" not in report
    assert f"Judged: 0 of {len(ev.CASES)}. Judged correct: 0 of" in report
    assert ev.read_judgements(report) == {}


def test_report_lists_every_question_and_every_step_with_its_citation(tmp_path: Path) -> None:
    path = tmp_path / "report.md"
    ev.main([], path=path)
    report = path.read_text(encoding="utf-8")
    for case in ev.CASES:
        assert case.expected in _question_line(report, case.question)
    for step in (s for p in PROCEDURES for s in p.steps):
        assert f"| `{step.key}` | {step.text} | <{step.source_url}> |" in report


def test_failed_links_are_listed_and_set_the_exit_code(tmp_path: Path) -> None:
    missing, down = URLS[0], URLS[-1]

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == down:
            raise httpx.ConnectError("secret detail")
        return httpx.Response(404 if str(request.url) == missing else 200)

    path = tmp_path / "report.md"
    assert ev.main(["--check-links"], path=path, make_client=lambda: _client(handler)) == 1
    report = path.read_text(encoding="utf-8")
    assert f"- <{missing}>: 404" in report
    assert f"- <{down}>: failed: ConnectError" in report
    assert f"{len(set(URLS)) - 2} returned 200, 2 failed, 0 not checked" in report
    assert "secret detail" not in report


def test_all_links_ok_after_a_redirect(tmp_path: Path) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/moved":
            seen.append(str(request.url))
            return httpx.Response(301, headers={"Location": "https://example.org/moved"})
        return httpx.Response(200)

    path = tmp_path / "report.md"
    assert ev.main(["--check-links"], path=path, make_client=lambda: _client(handler)) == 0
    assert sorted(seen) == sorted(set(URLS))  # each distinct link once


def test_rerun_keeps_the_judgement_of_an_unchanged_result(tmp_path: Path) -> None:
    path = tmp_path / "report.md"
    ev.main([], path=path)
    first, second = ev.CASES[0].question, ev.CASES[1].question
    _fill(path, first, "correct")
    _fill(path, second, "Wrong")
    ev.main([], path=path)
    report = path.read_text(encoding="utf-8")
    assert _question_line(report, first).endswith("| correct |")
    assert _question_line(report, second).endswith("| wrong |")
    assert "Judged: 2 of" in report
    assert "Judged correct: 1 of" in report


def test_judgement_is_cleared_when_the_result_changes() -> None:
    row = ev.Row(ev.Case("English", "Q", "pesel"), "tax-id", 0.8)
    kept = ev.with_judgements([row], {("Q", "pesel", "tax-id"): "wrong"})
    cleared = ev.with_judgements([row], {("Q", "pesel", "pesel"): "correct"})
    assert (kept[0].judgement, cleared[0].judgement) == ("wrong", "")


def test_unknown_judgement_stops_the_run_and_keeps_the_file(tmp_path: Path) -> None:
    path = tmp_path / "report.md"
    ev.main([], path=path)
    _fill(path, ev.CASES[0].question, "corect")
    before = path.read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="corect"):
        ev.main([], path=path)
    assert path.read_text(encoding="utf-8") == before


def test_text_without_a_question_table_has_no_judgements() -> None:
    assert ev.read_judgements("# Something else\n") == {}


def test_suggested_min_confidence_is_the_best_of_the_sweep() -> None:
    """The reason in the report must stay true when the data or the score changes."""

    def quality(value: float) -> tuple[int, int]:
        rows = ev.run_cases(PROCEDURES, value)
        wrong = sum(not r.matches and r.result != ev.NO_STEPS for r in rows)
        return sum(r.matches for r in rows), -wrong

    best = max(quality(value) for value in ev.SWEEP)
    assert quality(ev.SUGGESTED_MIN_CONFIDENCE) == best
    assert quality(0.1) == quality(0.6) == best
    assert quality(0.7) < best


def test_committed_report_is_current(tmp_path: Path) -> None:
    """Results in the committed file equal a fresh run; judgements and links are not compared."""
    path = tmp_path / "report.md"
    ev.main([], path=path)

    def results(report: str) -> list[list[str]]:
        return [ev._cells(li)[:-1] for li in report.splitlines() if li.count("|") == 8]

    committed = results(REPORT.read_text(encoding="utf-8"))
    assert len(committed) > len(ev.CASES)
    assert committed == results(path.read_text(encoding="utf-8"))

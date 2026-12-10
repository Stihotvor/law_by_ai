"""Static QA checks for e2e-auth-smoke that need no Docker (QA-037, 040, 042, 043)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
E2E = ROOT / "tests" / "e2e"


def test_qa_040_no_fixed_sleeps_in_e2e_files() -> None:
    pattern = re.compile(r"time\.sleep|asyncio\.sleep|wait_for_timeout|\bsleep\(")
    hits = [
        f"{p.name}:{n}"
        for p in E2E.rglob("*.py")
        for n, line in enumerate(p.read_text().splitlines(), 1)
        if pattern.search(line)
    ]
    assert hits == []


def test_qa_042_docs_name_command_exit_codes_and_triggers() -> None:
    contributing = (ROOT / "CONTRIBUTING.md").read_text()
    claude = (ROOT / "CLAUDE.md").read_text()
    assert "scripts/e2e.sh" in contributing
    assert "scripts/e2e.sh" in claude
    for code in ("0 pass", "1 to 5", "2 ", "3 ", "4 ", "6 ", "130"):
        assert code in contributing
    assert "`src/ui/`" in claude
    assert "`src/core/security/`" in claude


def test_qa_043_placeholder_removed() -> None:
    names = {p.name for p in E2E.glob("*.py")}
    assert "test_auth_flows.py" in names
    assert not {n for n in names if "placeholder" in n}


def test_qa_037_script_generates_seven_48_hex_secrets() -> None:
    text = (ROOT / "scripts" / "e2e.sh").read_text()
    match = re.search(r"for v in ([A-Z_ ]+); do\s+export \"\$v=\$\(openssl rand -hex 24\)\"", text)
    assert match is not None
    names = match.group(1).split()
    assert len(names) == 7
    assert len(set(names)) == 7


def test_qa_031_script_exits_2_on_missing_env() -> None:
    text = (ROOT / "scripts" / "e2e.sh").read_text()
    assert "docker/.env not found" in text
    assert "exit 2" in text

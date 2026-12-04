"""ADR-0010 must link the health check module."""

from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_ADR = _ROOT / "docs" / "adr" / "0010-health-checks.md"
_MODULE = "src/core/health.py"


def test_adr_links_module() -> None:
    assert _MODULE in _ADR.read_text(encoding="utf-8")
    assert (_ROOT / _MODULE).is_file()


def test_adr_status_still_proposed() -> None:
    assert _ADR.read_text(encoding="utf-8").startswith("---\nstatus: proposed\n")

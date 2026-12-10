"""Static and collection checks for the e2e runner (T1 of e2e-auth-smoke)."""

import os
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _ignore_all_but_e2e() -> list[str]:
    """Skip every other test directory; the tests/conftest.py guard still decides on e2e."""
    others = sorted(p.name for p in (ROOT / "tests").iterdir() if p.is_dir() and p.name != "e2e")
    return [f"--ignore=tests/{name}" for name in others]


def _collect(extra_env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "E2E_BASE_URL"}
    env.update(extra_env)
    return subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "tests/",
            *_ignore_all_but_e2e(),
            "--collect-only",
            "-p",
            "no:cacheprovider",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )


def test_unit_run_skips_e2e() -> None:
    result = _collect({})
    assert result.returncode == 5  # pytest: no tests collected
    assert "test_auth_flows" not in result.stdout


def test_leaked_variable_without_playwright_skips_e2e(tmp_path: Path) -> None:
    # Hide Playwright in the child even when the e2e extra is installed:
    # importlib.util.find_spec returns None for a None entry in sys.modules.
    (tmp_path / "sitecustomize.py").write_text('import sys\nsys.modules["playwright"] = None\n')
    pythonpath = os.pathsep.join(filter(None, [str(tmp_path), os.environ.get("PYTHONPATH")]))
    result = _collect({"E2E_BASE_URL": "http://app:8501", "PYTHONPATH": pythonpath})
    assert result.returncode == 5  # pytest: no tests collected
    assert "test_auth_flows" not in result.stdout


def test_lock_and_pyproject_declare_e2e_extra() -> None:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text())
    extras = data["project"]["optional-dependencies"]
    assert any(d.startswith("playwright==") for d in extras["e2e"])
    assert any(d.startswith("pytest-playwright==") for d in extras["e2e"])
    assert not any("playwright" in d for d in extras["dev"])
    assert any(m.startswith("e2e:") for m in data["tool"]["pytest"]["ini_options"]["markers"])
    lock = (ROOT / "uv.lock").read_text()
    assert 'name = "playwright"' in lock


def test_pyright_excludes_e2e() -> None:
    assert "tests/e2e" in (ROOT / "pyrightconfig.json").read_text()


def test_gitignore_and_script() -> None:
    assert "test-results/" in (ROOT / ".gitignore").read_text().splitlines()
    script = ROOT / "scripts" / "e2e.sh"
    assert os.access(script, os.X_OK)
    assert "law-by-ai-e2e" in script.read_text()

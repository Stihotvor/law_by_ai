"""Smoke tests for the repo skeleton and Docker setup (issue #6)."""

import re
import tomllib
from fnmatch import fnmatchcase
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]

PACKAGES = (
    "core",
    "core/security",
    "core/observability",
    "plugins",
    "agents",
    "agents/fetch",
    "tasks",
    "ui",
    "ui/views",
    "ui/components",
    "config",
    "data",
    "storage",
    "bootstrap",
)


def test_src_layout_packages_have_init():
    """Check that every source package has an __init__.py file."""
    for pkg in PACKAGES:
        assert (ROOT / "src" / pkg / "__init__.py").exists(), f"missing src/{pkg}/__init__.py"


def test_pyproject_uses_src_layout():
    """Check that pyproject.toml finds packages under src."""
    text = (ROOT / "pyproject.toml").read_text()
    assert 'where = ["src"]' in text


def test_dockerfile_uses_python313_slim_and_nonroot():
    """Check that the Dockerfile uses a pinned Python 3.13 slim image and a non-root user."""
    text = (ROOT / "docker" / "Dockerfile").read_text()
    assert "python:3.13" in text
    assert "-slim" in text
    assert "@sha256:" in text
    assert "appuser" in text
    assert "USER appuser" in text


def test_dockerfile_pins_images_uid_and_uv():
    """Check that the Dockerfile pins every base image and sets a fixed user ID."""
    text = (ROOT / "docker" / "Dockerfile").read_text()
    for line in text.splitlines():
        internal = ("FROM base", "FROM builder")
        if line.startswith("FROM ") and not line.startswith(internal):
            assert "@sha256:" in line
    assert "COPY --from=ghcr.io" not in text
    assert ":latest" not in text
    assert "--uid 10001" in text
    assert "PYTHONDONTWRITEBYTECODE=1" in text


def test_dockerignore_keeps_local_secret_files_out_of_context():
    """Check that .dockerignore keeps local secret files out of the build context."""
    lines = (ROOT / ".dockerignore").read_text().splitlines()
    for entry in (".env", "docker/.env", ".claude"):
        assert entry in lines
    assert not any(line.strip() in ("*.env*", ".env*", "*.example") for line in lines)


def test_dockerignore_excludes_env_files_in_every_folder():
    """Check that .env is ignored at any depth, never re-included, and .env.example is kept."""
    lines = [line.strip() for line in (ROOT / ".dockerignore").read_text().splitlines()]
    patterns = [line for line in lines if line and not line.startswith("#")]
    assert "**/.env" in patterns
    # A later "!" pattern could put an ignored file back into the context.
    assert not any(pattern.startswith("!") for pattern in patterns)
    last_parts = [pattern.rstrip("/").split("/")[-1] for pattern in patterns]
    assert not any(fnmatchcase(".env.example", part) for part in last_parts)


def test_dockerfile_has_runtime_and_test_targets():
    """Check that the Dockerfile has runtime and test targets and only test has dev extras."""
    text = (ROOT / "docker" / "Dockerfile").read_text()
    assert "AS runtime" in text
    assert "AS test" in text
    # dev extras are only installed in the test target, never in runtime
    assert "--extra dev" in text
    runtime_section = text.split("AS runtime")[1].split("AS test")[0]
    assert "--extra dev" not in runtime_section


def _stage(name: str) -> str:
    """Return the instructions of one Dockerfile stage, without the comments."""
    text = (ROOT / "docker" / "Dockerfile").read_text()
    body = re.split(rf"^FROM \S+ AS {name}$", text, flags=re.MULTILINE)[1]
    body = re.split(r"^FROM ", body, flags=re.MULTILINE)[0]
    return "\n".join(line for line in body.splitlines() if not line.startswith("#"))


def test_dockerfile_installs_dependencies_before_any_source_copy():
    """Check that a source change reuses the dependency layers of every stage."""
    assert re.findall(r"^COPY (?!--from).*$", _stage("builder"), re.MULTILINE) == [
        "COPY pyproject.toml uv.lock ./"
    ]
    for name in ("test", "e2e"):
        stage = _stage(name)
        lock = stage.index("COPY pyproject.toml uv.lock ./")
        deps = stage.index("--no-install-project")
        assert lock < deps < stage.index("COPY --chown=appuser:appuser . /app"), name


def test_dockerfile_runtime_copies_only_named_files():
    """Check that a change in tests/ or docs/ cannot rebuild the runtime image."""
    copies = re.findall(r"^COPY .*$", _stage("runtime"), re.MULTILINE)
    from_stage = [line for line in copies if "--from=" in line]
    assert from_stage == ["COPY --from=builder --chown=appuser:appuser /app/.venv /app/.venv"]
    sources = {line.split()[-2] for line in copies if line not in from_stage}
    assert sources == {
        "src",
        "alembic.ini",
        "migrations",
        "data/procedures",
        ".streamlit",
        "THIRD_PARTY_NOTICES.md",
    }
    assert copies[-1] == "COPY --chown=appuser:appuser src /app/src"


def test_dockerignore_excludes_python_caches_at_any_depth():
    """Check that local cache files never reach the source layers."""
    lines = (ROOT / ".dockerignore").read_text().splitlines()
    assert {"**/__pycache__", "**/*.py[cod]", "**/*.egg-info"} <= set(lines)


LONG_RUNNING = ("postgres", "redis", "s3", "app", "celery-worker")


def _compose() -> dict:
    """Return the parsed docker-compose file."""
    return yaml.safe_load((ROOT / "docker" / "docker-compose.yml").read_text())


def test_compose_prod_services_use_lean_runtime_target():
    """Check that the long-running services and init build the lean runtime target."""
    text = (ROOT / "docker" / "docker-compose.yml").read_text()
    services = _compose()["services"]
    for service in (*LONG_RUNNING, "init", "test"):
        assert service in services
    assert "service_healthy" in text
    assert "service_completed_successfully" in text
    # init, seed-demo, app and celery-worker build the lean `runtime` target (no dev extras)
    assert text.count("target: runtime") == 4
    assert text.count("target: test") == 1
    assert ":latest" not in text


def test_compose_long_running_services_are_hardened():
    """Check that long-running services drop capabilities, cap memory and have health checks."""
    services = _compose()["services"]
    for name in LONG_RUNNING:
        svc = services[name]
        assert svc["cap_drop"] == ["ALL"], name
        assert "no-new-privileges:true" in svc["security_opt"], name
        assert svc["mem_limit"] == svc["memswap_limit"], name
        assert svc["restart"] == "unless-stopped", name
        assert "healthcheck" in svc, name


def test_compose_ports_bind_to_localhost_only():
    """Check that every published port binds to localhost only."""
    for name, svc in _compose()["services"].items():
        for port in svc.get("ports", []):
            assert str(port).startswith("127.0.0.1:"), f"{name}: {port}"


def test_compose_env_file_only_on_test_service():
    """Check that only the test service reads an env file."""
    services = _compose()["services"]
    assert [n for n, svc in services.items() if "env_file" in svc] == ["test"]


def test_compose_test_service_is_profiled_and_lean():
    """Check that the test service runs only under its profile and needs no compose extras."""
    text = (ROOT / "docker" / "docker-compose.yml").read_text()
    assert "test:" in text
    assert 'profiles: ["test"]' in text
    assert "target: test" in text
    # dev extras come from the build target, never from compose
    assert "--extra dev" not in text
    assert text.count("healthcheck:") >= 5


def test_dockerignore_present():
    """Check that the .dockerignore file exists."""
    assert (ROOT / ".dockerignore").exists()


def test_env_example_and_runtime_stubs_present():
    """Check that the env example and the runtime entry points exist."""
    assert (ROOT / "src" / "config" / ".env.example").exists()
    assert (ROOT / "src" / "ui" / "app.py").exists()
    assert (ROOT / "src" / "tasks" / "celery_app.py").exists()


def test_readme_in_each_skeleton_dir():
    """Check that each skeleton directory has a README."""
    for rel in ("src", *(f"src/{p}" for p in PACKAGES), "src/evals", "scripts", "docker", "tests"):
        assert (ROOT / rel / "README.md").exists(), f"missing {rel}/README.md"


_EXACT_PIN = re.compile(
    r"^(?P<name>[A-Za-z0-9_.\-]+)(\[[^\]]+\])?==(?P<version>[A-Za-z0-9_.+\-]+)"
    r"(?:\s*;\s*(?P<marker>\S.*))?$"
)


@pytest.mark.parametrize(
    "spec",
    [
        "ruff==1.2.*",
        "ruff==*",
        "ruff>=1.2",
        "ruff==1.2.*; python_version=='3.13'",
        "ruff==1.2;",
        "ruff",
    ],
)
def test_exact_pin_matcher_rejects_non_exact_specs(spec: str):
    """Check that the pin pattern rejects specs without an exact version."""
    assert _EXACT_PIN.match(spec) is None


@pytest.mark.parametrize(
    "spec",
    [
        "ruff==0.16.1",
        "bandit[toml]==1.9.4",
        "types-PyYAML==6.0.12.20250915",
        "x==1.0+local",
        "ruff==1.2; python_version=='3.13'",
    ],
)
def test_exact_pin_matcher_accepts_exact_specs(spec: str):
    """Check that the pin pattern accepts specs with an exact version."""
    assert _EXACT_PIN.match(spec) is not None


def test_every_dev_tool_is_pinned_with_exact_version():
    """Check that every dev tool has an exact version pin."""
    extras = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"][
        "optional-dependencies"
    ]
    unpinned = [d for d in extras["dev"] if not _EXACT_PIN.match(d)]
    assert unpinned == []


def test_precommit_revs_match_pinned_dev_tools():
    """Check that the pre-commit hook versions match the pinned dev tools."""
    dev = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["optional-dependencies"][
        "dev"
    ]
    matches = [_EXACT_PIN.match(d) for d in dev]
    pins = {m["name"]: m["version"] for m in matches if m}
    config = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text())
    revs = {r["repo"].rsplit("/", 1)[-1]: r["rev"].removeprefix("v") for r in config["repos"]}
    assert revs["ruff-pre-commit"] == pins["ruff"]
    assert revs["pyright-python"] == pins["pyright"]
    assert revs["bandit"] == pins["bandit"]


def _workflows() -> dict[str, dict]:
    """Return every GitHub workflow, parsed and keyed by file name."""
    paths = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
    return {p.name: yaml.safe_load(p.read_text()) for p in paths}


def test_every_workflow_job_has_timeout():
    """Check that every workflow job sets a timeout."""
    for name, wf in _workflows().items():
        for job, spec in wf["jobs"].items():
            assert "timeout-minutes" in spec, f"{name}:{job} lacks timeout-minutes"


def _uses(node: object) -> list[str]:
    """Return every action reference found in a parsed workflow."""
    if isinstance(node, dict):
        found = [v for k, v in node.items() if k == "uses" and isinstance(v, str)]
        return found + [u for v in node.values() for u in _uses(v)]
    if isinstance(node, list):
        return [u for v in node for u in _uses(v)]
    return []


def test_every_action_is_pinned_to_a_full_sha():
    """Check that every external action is pinned to a full commit SHA."""
    for name, wf in _workflows().items():
        for ref in _uses(wf):
            if ref.startswith("./"):
                continue
            assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", ref), f"{name}: {ref}"


def test_docs_workflow_triggers_on_build_inputs():
    """Check that the docs workflow runs when any build input changes."""
    wf = _workflows()["docs.yml"]
    expected = {".github/workflows/docs.yml", "pyproject.toml", "uv.lock", "docs/**"}
    for event in ("push", "pull_request"):
        assert expected <= set(wf[True][event]["paths"])


def test_required_check_covers_every_ci_job():
    """Check that `ci-ok`, the required check, waits for every job on every PR."""
    wf = _workflows()["ci.yml"]
    gate = wf["jobs"]["ci-ok"]
    assert gate["if"] == "always()"
    assert set(gate["needs"]) == set(wf["jobs"]) - {"ci-ok"}
    pull_request = wf[True]["pull_request"] or {}
    assert not {"paths", "paths-ignore"} & set(pull_request)


def test_coverage_floors_are_enforced():
    """Check that the coverage floors are set and enforced in CI."""
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert cfg["tool"]["coverage"]["report"]["fail_under"] >= 88
    steps = _workflows()["ci.yml"]["jobs"]["unit-test"]["steps"]
    runs = " ".join(s.get("run", "") for s in steps)
    assert "--include='src/agents/*' --fail-under=100" in runs


def test_mutation_job_fails_instead_of_skipping_when_target_missing():
    """Check that the mutation job fails, not skips, when its target is missing."""
    job = _workflows()["ci.yml"]["jobs"]["mutation"]
    for step in job["steps"]:
        assert "steps.target" not in str(step.get("if", ""))
    check = next(s for s in job["steps"] if s.get("name") == "Check mutation target")
    assert "exit 1" in check["run"]
    assert "skipping" not in check["run"]

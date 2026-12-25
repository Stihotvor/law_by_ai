"""The memory budget script: parsing, peaks, the report and the exit codes."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "measure_budget.py"
MIB = 2**20


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("measure_budget", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


budget = _load()


@pytest.mark.parametrize(
    ("text", "size"),
    [("0B", 0), ("512B", 512), ("1.5KiB", 1536), ("12.5MiB", 13107200), ("2GiB ", 2 * 2**30)],
)
def test_parse_size(text: str, size: int) -> None:
    assert budget.parse_size(text) == size


@pytest.mark.parametrize("text", ["", "--", "MiB"])
def test_parse_size_rejects_other_text(text: str) -> None:
    with pytest.raises(ValueError, match="not a memory size"):
        budget.parse_size(text)


def _fake_docker(monkeypatch: pytest.MonkeyPatch, *answers: str) -> list[tuple[str, ...]]:
    calls: list[tuple[str, ...]] = []
    left = list(answers)

    def run(*args: str) -> str:
        calls.append(args)
        return left.pop(0)

    monkeypatch.setattr(budget, "_docker", run)
    return calls


def test_one_shot_programs_and_test_runners_do_not_count(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _fake_docker(monkeypatch, "p-app-1\tapp\np-init-1\tinit\np-e2e-run-1\te2e\n")
    assert budget.find_services("p") == {"p-app-1": "app"}
    assert "label=com.docker.compose.project=p" in calls[0]


def test_sampler_adds_the_containers_of_one_service(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [("a1", "10MiB / 1GiB"), ("a2", "5MiB / 1GiB"), ("r", "1MiB / 32MiB")]
    out = "\n".join(json.dumps({"Name": n, "MemUsage": m}) for n, m in rows)
    calls = _fake_docker(monkeypatch, "a1\tapp\na2\tapp\nr\tredis\n", out)
    assert budget.docker_sampler("p")() == {"app": 15 * MIB, "redis": MIB}
    assert calls[1][-3:] == ("a1", "a2", "r")


def test_sampler_reads_nothing_when_nothing_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _fake_docker(monkeypatch, "")
    assert budget.docker_sampler("p")() == {}
    assert [call[0] for call in calls] == ["ps"]


@pytest.mark.parametrize("ended", [True, False])
def test_sampler_forgives_only_a_container_that_ended(
    ended: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    found = [{"a": "app", "r": "redis"}, {"r": "redis"} if ended else {"a": "app", "r": "redis"}]

    def fail(*_args: str) -> str:
        raise subprocess.CalledProcessError(1, "docker")

    monkeypatch.setattr(budget, "find_services", lambda _project: found.pop(0))
    monkeypatch.setattr(budget, "_docker", fail)
    sample = budget.docker_sampler("p")
    if ended:
        assert sample() == {}
    else:
        with pytest.raises(subprocess.CalledProcessError):
            sample()


def test_peaks_keeps_the_highest_value_of_each_service() -> None:
    samples: list[Mapping[str, int]] = [{"a": 1, "b": 9}, {"a": 5}, {"a": 3, "b": 2}]
    left = [True, True, False]
    assert budget.peaks(lambda: samples.pop(0), lambda: left.pop(0), 0) == {"a": 5, "b": 9}
    assert samples == []


def test_cpu_model(tmp_path: Path) -> None:
    info = tmp_path / "cpuinfo"
    info.write_text("processor\t: 0\nmodel name\t: Test CPU @ 2.80GHz\nmodel name\t: other\n")
    assert budget.cpu_model(info) == "Test CPU @ 2.80GHz"
    info.write_text("processor\t: 0\n")
    assert budget.cpu_model(info) == "unknown"
    assert budget.cpu_model(tmp_path / "missing") == "unknown"


def test_report_shows_services_total_and_cpu() -> None:
    text = budget.report({"redis": 10 * MIB, "app": 300 * MIB}, "Test CPU")
    lines = text.splitlines()
    assert lines[0].split() == ["app", "300.0", "MiB"]
    assert lines[1].split() == ["redis", "10.0", "MiB"]
    assert lines[2].split() == ["total", "310.0", "MiB", "(0.33", "GB)"]
    assert lines[3] == "5.67 GB below the limit of 6 GB"
    assert lines[4] == "CPU: Test CPU"


def test_report_says_by_how_much_the_total_is_above() -> None:
    assert "0.20 GB ABOVE the limit of 6 GB" in budget.report({"app": 6_200_000_000}, "x")


@pytest.fixture
def stack(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(budget, "SAMPLE_EVERY_S", 0)
    monkeypatch.setattr(budget, "find_services", lambda _project: {"p-app-1": "app"})
    monkeypatch.setattr(budget, "docker_sampler", lambda _project: lambda: {"app": MIB})


@pytest.mark.usefixtures("stack")
def test_main_samples_for_a_time(capsys: pytest.CaptureFixture[str]) -> None:
    assert budget.main(["--seconds", "0"]) == 0
    assert "total" in capsys.readouterr().out


@pytest.mark.usefixtures("stack")
@pytest.mark.parametrize(("code", "result"), [(0, 0), (3, 1)])
def test_main_runs_the_load(code: int, result: int, capfd: pytest.CaptureFixture[str]) -> None:
    assert budget.main(["--", sys.executable, "-c", f"raise SystemExit({code})"]) == result
    out, err = capfd.readouterr()
    assert "total" in out
    assert ("exit code 3" in err) == (code == 3)


@pytest.mark.usefixtures("stack")
@pytest.mark.parametrize(
    ("used", "flags", "result"),
    [
        (6_200_000_000, ["--check"], 1),
        (6_000_000_000, ["--check"], 0),
        (5_400_000_000, ["--check"], 0),
        (6_200_000_000, [], 0),
    ],
)
def test_check_fails_above_the_limit(
    used: int,
    flags: list[str],
    result: int,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(budget, "docker_sampler", lambda _project: lambda: {"app": used})
    assert budget.main(["--seconds", "0", *flags]) == result
    out = capsys.readouterr().out
    assert f"{used / 1e9:.2f} GB" in out
    assert "limit of 6 GB" in out


@pytest.mark.usefixtures("stack")
def test_an_empty_measurement_fails(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(budget, "docker_sampler", lambda _project: dict)
    assert budget.main(["--seconds", "0", "--check"]) == 1
    assert "nothing was measured" in capsys.readouterr().err


@pytest.mark.usefixtures("stack")
@pytest.mark.parametrize(("flags", "result"), [([], 0), (["--check"], 1)])
def test_a_container_that_ended_is_named_and_fails_a_check(
    flags: list[str],
    result: int,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    found = [{"p-app-1": "app", "p-redis-1": "redis"}, {"p-app-1": "app"}]
    monkeypatch.setattr(budget, "find_services", lambda _project: found.pop(0))
    assert budget.main(["--seconds", "0", *flags]) == result
    out, err = capsys.readouterr()
    assert "total" in out
    assert "started or ended in the measurement: p-redis-1" in err


@pytest.mark.usefixtures("stack")
def test_failed_sampling_stops_the_load(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[subprocess.Popen[str]] = []
    real = subprocess.Popen

    def popen(*args: object, **kwargs: object) -> subprocess.Popen[str]:
        started.append(real(*args, **kwargs))  # type: ignore[call-overload]
        return started[-1]

    def fail() -> dict[str, int]:
        raise subprocess.CalledProcessError(1, "docker")

    monkeypatch.setattr(budget.subprocess, "Popen", popen)
    monkeypatch.setattr(budget, "docker_sampler", lambda _project: fail)
    with pytest.raises(subprocess.CalledProcessError):
        budget.main(["--", sys.executable, "-c", "import time; time.sleep(60)"])
    assert [process.returncode for process in started] == [-15]


def test_main_fails_when_nothing_runs(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(budget, "find_services", lambda _project: {})
    assert budget.main([]) == 1
    assert "no running service" in capsys.readouterr().err


def test_docker_output_is_read(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = tmp_path / "docker"
    fake.write_text('#!/bin/sh\necho "$@"\n')
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    assert budget._docker("ps", "-q") == "ps -q\n"

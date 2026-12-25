"""The CPU name in the eval reports."""

from pathlib import Path

from evals.machine import cpu_model


def test_the_cpu_name_comes_from_the_system(tmp_path: Path) -> None:
    info = tmp_path / "cpuinfo"
    info.write_text("processor\t: 0\nmodel name\t: Test CPU\nmodel name\t: Test CPU\n")
    assert cpu_model(info) == "Test CPU"
    assert cpu_model(tmp_path / "missing")

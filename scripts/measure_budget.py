"""Measure the peak memory of each service of a running stack, and the total.

Usage: python scripts/measure_budget.py [--project NAME] [--seconds N] [--check]
                                         [--process NAME=PID] [-- COMMAND ...]

Start the stack first. Give a COMMAND that puts load on it: the script samples until the
command ends. Without one it samples for ``--seconds``. It only reads from Docker.

A sample is what ``docker stats`` shows: the memory of the container without the inactive
file cache, which the kernel gives back when it needs it. The total is the sum of the highest
samples, so it is at least the total of each sample. A short peak between two samples is
missed: a total below the limit is a good estimate, not a proof.

With ``--check`` the exit code is 1 when the total is above the limit, or when a container
started or ended in the measurement, because the total may then be incomplete.

``--process`` adds a program that runs outside Docker, such as a model server (Linux only).
Its memory is the PSS and swap of the process and its children, where a shared page counts
once. This is not the same measure as ``docker stats``: it includes mapped files.

Search time is not measured here: see ``scripts/eval_law_search.py --times``.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess  # nosec B404
import sys
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path

LIMIT_GB = 6  # upper end of the budget of ADR-0011, in GB of 1000^3 bytes
SAMPLE_EVERY_S = 1.0
# Programs that run once and exit, and the test runners. They are not part of the stack.
NOT_SERVICES = frozenset({"init", "seed-demo", "test", "e2e"})

_UNITS = {"B": 1, "KiB": 2**10, "MiB": 2**20, "GiB": 2**30}
_SIZE = re.compile(r"([\d.]+)\s*([KMG]i)?B")

Sampler = Callable[[], Mapping[str, int]]


def parse_size(text: str) -> int:
    """Return the bytes of a size as ``docker stats`` prints it, such as ``12.5MiB``."""
    match = _SIZE.match(text.strip())
    if match is None:
        raise ValueError(f"not a memory size: {text!r}")
    return round(float(match[1]) * _UNITS[f"{match[2] or ''}B"])


def _docker(*args: str) -> str:
    result = subprocess.run(  # noqa: S603  # nosec B603 B607
        ["docker", *args],  # noqa: S607
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def find_services(project: str) -> dict[str, str]:
    """Return ``{container name: service}`` of the running services of a Compose project."""
    out = _docker(
        "ps",
        "--filter",
        f"label=com.docker.compose.project={project}",
        "--format",
        '{{.Names}}\t{{.Label "com.docker.compose.service"}}',
    )
    pairs = (line.split("\t") for line in out.splitlines())
    return {name: service for name, service in pairs if service not in NOT_SERVICES}


def docker_sampler(project: str) -> Sampler:
    """Return a function that reads the memory of each running service once."""

    def sample() -> dict[str, int]:
        containers = find_services(project)
        if not containers:  # without a name, docker stats reads every container of the host
            return {}
        try:
            out = _docker("stats", "--no-stream", "--format", "{{json .}}", *containers)
        except subprocess.CalledProcessError:
            if find_services(project) == containers:
                raise
            return {}  # a container ended after the lookup: keep the samples so far
        used: dict[str, int] = {}
        for line in out.splitlines():
            row = json.loads(line)
            service = containers[row["Name"]]
            size = parse_size(row["MemUsage"].split("/")[0])
            used[service] = used.get(service, 0) + size
        return used

    return sample


def peaks(sample: Sampler, running: Callable[[], bool], pause: float) -> dict[str, int]:
    """Sample at least once and while *running*; return the highest value per service."""
    highest: dict[str, int] = {}
    while True:
        for service, size in sample().items():
            highest[service] = max(size, highest.get(service, 0))
        if not running():
            return highest
        time.sleep(pause)


def process_start(pid: int, proc: Path = Path("/proc")) -> tuple[int, str] | None:
    """Return the parent and the start time of a live process, else None."""
    try:
        stat = (proc / str(pid) / "stat").read_text(encoding="utf-8", errors="replace")
    except (FileNotFoundError, ProcessLookupError):
        return None
    fields = stat.rsplit(")", 1)[1].split()  # the name before it may hold spaces
    return None if fields[0] in ("Z", "X") else (int(fields[1]), fields[19])


def watch(specs: Sequence[str], proc: Path = Path("/proc")) -> dict[str, tuple[int, str]]:
    """Return ``{name: (pid, start time)}`` of the ``NAME=PID`` arguments."""
    watched: dict[str, tuple[int, str]] = {}
    for spec in specs:
        name, _, pid = spec.partition("=")
        found = process_start(int(pid), proc) if pid.isdecimal() else None
        if not name or name in watched or found is None:
            raise ValueError(f"--process {spec}: needs a new NAME and a running PID")
        watched[name] = (int(pid), found[1])
    pids = [pid for pid, _ in watched.values()]
    for pid in pids:  # a process in two rows would count twice in the total
        if sum(other in _tree(pid, proc) for other in pids) > 1:
            raise ValueError(f"--process: the tree of PID {pid} holds another named process")
    return watched


def ended(watched: Mapping[str, tuple[int, str]], proc: Path = Path("/proc")) -> set[str]:
    """Return the names whose process is gone; another process can have its PID."""
    now = {name: process_start(pid, proc) for name, (pid, _) in watched.items()}
    return {name for name, (_, start) in watched.items() if (now[name] or (0, ""))[1] != start}


def _tree(root: int, proc: Path) -> Iterator[int]:
    children: dict[int, list[int]] = {}
    for entry in proc.iterdir():
        if entry.name.isdecimal() and (found := process_start(int(entry.name), proc)):
            children.setdefault(found[0], []).append(int(entry.name))
    left = [root]
    while left:
        pid = left.pop()
        yield pid
        left.extend(children.get(pid, []))


def _pss(pid: int, proc: Path) -> int:
    """Return PSS plus swapped PSS. Only a process that is gone counts as nothing."""
    try:
        lines = (proc / str(pid) / "smaps_rollup").read_text(encoding="utf-8").splitlines()
    except (FileNotFoundError, ProcessLookupError):
        return 0
    return sum(int(x.split()[1]) * 1024 for x in lines if x.startswith(("Pss:", "SwapPss:")))


def with_processes(
    sample: Sampler, watched: Mapping[str, tuple[int, str]], proc: Path = Path("/proc")
) -> Sampler:
    """Add each watched process to *sample*. Its children are looked up in each sample."""

    def both() -> dict[str, int]:
        used = dict(sample())
        gone = ended(watched, proc)
        for name, (pid, _) in watched.items():
            if name not in gone:
                used[name] = sum(_pss(child, proc) for child in _tree(pid, proc))
        return used

    return both


def cpu_model(cpuinfo: Path = Path("/proc/cpuinfo")) -> str:
    """Return the CPU model name, or ``unknown``."""
    try:
        lines = cpuinfo.read_text(encoding="utf-8").splitlines()
    except OSError:
        return "unknown"
    names = (line.split(":", 1)[1].strip() for line in lines if line.startswith("model name"))
    return next(names, "unknown")


def report(highest: Mapping[str, int], cpu: str, outside: Iterable[str] = ()) -> str:
    """Return the table: one line per service, the total, the limit and the CPU.

    The names in *outside* are marked: they are processes, measured as PSS.
    """
    total = sum(highest.values())
    limit = LIMIT_GB * 1000**3
    rows = sorted(highest.items(), key=lambda item: -item[1])
    lines = [
        f"{service:<16}{size / 2**20:>9.1f} MiB" + (" (PSS)" if service in outside else "")
        for service, size in rows
    ]
    lines.append(f"{'total':<16}{total / 2**20:>9.1f} MiB ({total / 1000**3:.2f} GB)")
    word = "below" if within_limit(highest) else "ABOVE"
    lines.append(f"{abs(limit - total) / 1000**3:.2f} GB {word} the limit of {LIMIT_GB} GB")
    lines.append(f"CPU: {cpu}")
    return "\n".join(lines)


def within_limit(highest: Mapping[str, int]) -> bool:
    """Return whether the sum of the peaks is at most the limit."""
    return sum(highest.values()) <= LIMIT_GB * 1000**3


@contextmanager
def _load(
    command: Sequence[str], seconds: float
) -> Iterator[tuple[Callable[[], bool], Callable[[], int]]]:
    """Start the load; give ``running()`` and a function that returns its exit code.

    A load that still runs when the block ends, because the sampling failed, is stopped.
    """
    if not command:
        end = time.monotonic() + seconds
        yield (lambda: time.monotonic() < end), (lambda: 0)
        return
    # The table goes to stdout, so the output of the load goes to stderr.
    with subprocess.Popen(command, stdout=sys.stderr) as process:  # noqa: S603  # nosec B603 B607
        try:
            yield (lambda: process.poll() is None), process.wait
        finally:
            if process.poll() is None:
                process.terminate()


def _arguments(argv: Iterable[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Peak memory of each service of a stack.")
    parser.add_argument("--project", default="law-by-ai", help="Compose project name")
    parser.add_argument("--seconds", type=float, default=30, help="time without a COMMAND")
    parser.add_argument("--check", action="store_true", help="fail when above the limit")
    parser.add_argument(
        "--process", action="append", default=[], help="NAME=PID of a program outside Docker"
    )
    parser.add_argument("command", nargs="*", help="load to run, after --")
    return parser.parse_args(list(argv))


def main(argv: Sequence[str]) -> int:
    """Measure and print the table; return 1 when nothing runs, the load fails or a check fails."""
    args = _arguments(argv)
    containers = find_services(args.project)
    if not containers:
        print(f"no running service in the Compose project {args.project}", file=sys.stderr)
        return 1
    try:
        watched = watch(args.process)
        if taken := sorted(watched.keys() & set(containers.values())):
            raise ValueError(f"--process {taken[0]}: a service has this name")
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    sample = with_processes(docker_sampler(args.project), watched) if watched else None
    with _load(args.command, args.seconds) as (running, exit_code):
        highest = peaks(sample or docker_sampler(args.project), running, SAMPLE_EVERY_S)
        code = exit_code()
    print(report(highest, cpu_model(), watched.keys()))
    gone = ended(watched)
    if changed := (containers.keys() ^ find_services(args.project).keys()) | gone:
        names = ", ".join(sorted(changed))
        print(f"warning: started or ended in the measurement: {names}", file=sys.stderr)
    if code:
        print(f"the load command failed with exit code {code}", file=sys.stderr)
        return 1
    if not highest:  # else an empty total would pass the check
        print("nothing was measured", file=sys.stderr)
        return 1
    # A check needs every service: one that ended may be missing from the total.
    return 1 if args.check and (changed or not within_limit(highest)) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

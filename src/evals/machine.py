"""What an eval report says about the computer that ran it."""

import platform
from pathlib import Path


def cpu_model(path: Path = Path("/proc/cpuinfo")) -> str:
    """Return the name of the CPU of this computer."""
    lines = path.read_text().splitlines() if path.is_file() else []
    names = [line.partition(":")[2].strip() for line in lines if line.startswith("model name")]
    return names[0] if names else platform.processor() or "unknown"

"""Check the Streamlit upload limit and that the runtime image ships the config."""

import re
import tomllib
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]


def _runtime_stage() -> str:
    text = (_ROOT / "docker" / "Dockerfile").read_text(encoding="utf-8")
    start = text.index("FROM base AS runtime")
    nxt = re.search(r"^FROM ", text[start + 1 :], re.MULTILINE)
    return text[start : start + 1 + nxt.start()] if nxt else text[start:]


def test_max_upload_size_leaves_room_for_one_upload() -> None:
    with (_ROOT / ".streamlit" / "config.toml").open("rb") as fh:
        config = tomllib.load(fh)
    # A 2 MB file plus the multipart framing; each uploader has its own lower limit.
    assert config["server"]["maxUploadSize"] == 3


def test_runtime_stage_copies_streamlit_config() -> None:
    stage = _runtime_stage()
    assert re.search(r"^COPY\b.*\s\.streamlit\s+/app/\.streamlit\s*$", stage, re.MULTILINE)


def test_start_directory_unchanged() -> None:
    text = (_ROOT / "docker" / "Dockerfile").read_text(encoding="utf-8")
    base = text[text.index(" AS base") : text.index("FROM base AS runtime")]
    stage = _runtime_stage()
    assert re.search(r"^WORKDIR /app\s*$", base, re.MULTILINE)
    assert "WORKDIR" not in stage
    assert re.search(r'^CMD \["streamlit", "run", "src/ui/app\.py"', stage, re.MULTILINE)

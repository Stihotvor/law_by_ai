"""Layout checks: no auto-discovered pages folder, client options set."""

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_legacy_pages_folder_is_gone() -> None:
    assert not (ROOT / "src" / "ui" / "pages").exists()
    for name in ("fetch.py", "procedures.py", "users.py"):
        assert (ROOT / "src" / "ui" / "views" / name).is_file()


def test_client_options_are_set() -> None:
    config = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text())
    client = config["client"]
    assert client["toolbarMode"] == "viewer"
    assert client["showErrorDetails"] == "none"
    assert "showSidebarNavigation" not in client


def test_docs_name_the_new_folder() -> None:
    for rel in ("CLAUDE.md", "docs/architecture.md", "src/ui/README.md"):
        assert "ui/pages" not in (ROOT / rel).read_text(), rel

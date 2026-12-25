"""scripts/link_report.py: the report, the sample with no judgement, and the score."""

from __future__ import annotations

import csv
import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from core.document_links import DocumentLink, LawDocument

ROOT = Path(__file__).resolve().parents[3]
LAWS = ROOT / "tests" / "fixtures" / "laws"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "link_report", ROOT / "scripts" / "link_report.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tool = _load()


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def _judge(path: Path, values: list[str], delimiter: str = ",") -> None:
    rows = _rows(path)
    for row, value in zip(rows, values, strict=False):
        row["owner_judgement"] = value
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, tool.COLUMNS, delimiter=delimiter)
        writer.writeheader()
        writer.writerows(rows)


def test_sample_has_no_judgement_and_the_report_no_precision(tmp_path: Path) -> None:
    out = tmp_path / "out"
    assert tool.main(["extract", "--texts", str(LAWS), "--out", str(out), "--size", "10"]) == 0
    rows = _rows(out / "sample.csv")
    assert len(rows) == 10
    assert {(row["owner_judgement"], row["owner_note"]) for row in rows} == {("", "")}
    text = (out / "report.md").read_text(encoding="utf-8")
    assert "- Laws read: 2" in text
    assert "Precision: **not measured**" in text
    # The same seed gives the same sample.
    first = (out / "sample.csv").read_bytes()
    assert tool.main(["extract", "--texts", str(LAWS), "--out", str(out), "--size", "10"]) == 0
    assert (out / "sample.csv").read_bytes() == first


def test_links_of_each_document_are_saved(tmp_path: Path) -> None:
    saved: dict[str, list[DocumentLink]] = {}

    def save(law: LawDocument, links: list[DocumentLink]) -> None:
        saved[law.id] = links

    results = tool.extract(tool.read_texts(LAWS), tmp_path, 5, 1, save)
    assert list(saved) == ["DU_2024_400", "DU_2024_900"]
    assert list(saved.values()) == [found.rows() for found in results]


@pytest.mark.parametrize("delimiter", [",", ";"])
def test_score_of_a_judged_sample(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], delimiter: str
) -> None:
    tool.extract(tool.read_texts(LAWS), tmp_path, 10, 1)
    sample = tmp_path / "sample.csv"
    _judge(sample, ["correct"] * 8 + [" Wrong ", "wrong"], delimiter)
    assert tool.main(["score", str(sample)]) == 0
    assert capsys.readouterr().out.strip() == (
        "Precision: 8/10 = 80.0% (95 % interval 49.0% to 94.3%)"
    )


def test_score_refuses_an_open_judgement(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tool.extract(tool.read_texts(LAWS), tmp_path, 3, 1)
    sample = tmp_path / "sample.csv"
    _judge(sample, ["correct", "maybe"])
    assert tool.main(["score", str(sample)]) == 1
    assert "2 of 3 rows" in capsys.readouterr().err


@pytest.mark.parametrize("value", ["=1+1", "+1", "-1", "@x", "\tx"])
def test_untrusted_text_is_no_formula(value: str) -> None:
    assert tool.cell(value) == f"'{value}"
    assert tool.cell("art. 5") == "art. 5"

"""Deterministic CI coverage of the OCR eval (issue #106): the CER function only.

The engine comparison itself (`scripts/eval_ocr.py run`) needs Docker containers
and a Gemini API key, so it is a manual run, documented in `docs/evals/ocr-pl.md`,
not part of CI.
"""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "eval_ocr.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("eval_ocr", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Registered before exec: the module's frozen dataclasses (`from __future__
    # import annotations`) resolve their field types against sys.modules[__name__].
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


eval_ocr = _load()


def test_cer_of_identical_strings_is_zero() -> None:
    assert eval_ocr.cer("ala ma kota", "ala ma kota") == 0.0


def test_cer_counts_edits_over_reference_length() -> None:
    # "ala ma kota" -> "ala ma kotka": one inserted character, 11-char reference.
    assert eval_ocr.cer("ala ma kota", "ala ma kotka") == 1 / 11


def test_cer_of_completely_wrong_hypothesis_is_one() -> None:
    assert eval_ocr.cer("abc", "xyz") == 1.0


def test_cer_of_empty_reference_and_hypothesis_is_zero() -> None:
    assert eval_ocr.cer("", "") == 0.0


def test_cer_of_empty_reference_with_extra_text_is_one() -> None:
    assert eval_ocr.cer("", "unexpected") == 1.0


def test_cer_of_empty_hypothesis_is_one() -> None:
    assert eval_ocr.cer("abc", "") == 1.0

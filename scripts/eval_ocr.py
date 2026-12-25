"""OCR engine eval for Polish scans (issue #106): pytesseract vs OCRia vs Gemini.

Compares the three engines on a small synthetic corpus of Polish legal-style
text, by character error rate (CER) and peak RAM, and writes the result to
``docs/evals/ocr-pl.md``. The chosen engine and its CER threshold feed #94
(OCR integration in ``DocumentProcessorAgent``).

Usage::

    uv run python scripts/eval_ocr.py generate-corpus   # (re)writes data/eval/ocr/
    uv run python scripts/eval_ocr.py run                # runs all engines, writes the report
    uv run python scripts/eval_ocr.py run --engines tesseract,ocria  # skip Gemini

``generate-corpus`` is deterministic and needs no network. ``run`` is a manual
step, not part of CI (see the module docstring of ``tests/unit/test_eval_ocr.py``
for what CI does cover):

* tesseract and OCRia run as Docker containers (``docker/ocr-eval/docker-compose.yml``,
  standalone, no main-stack secrets needed) — start Docker Desktop or the daemon first.
* Gemini needs ``GEMINI_API_KEY`` in the environment (billed per call).

Peak RAM for a container comes from its cgroup v2 ``memory.peak`` counter, read
right before the container stops; this has no meaning for Gemini, which runs on
Google's infrastructure, not locally.
"""

from __future__ import annotations

import argparse
import base64
import json
import logging
import os
import subprocess  # nosec B404
import time
from dataclasses import dataclass
from pathlib import Path
from textwrap import wrap
from typing import Any

import httpx
from PIL import Image, ImageDraw, ImageFilter, ImageFont

_log = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[1]
CORPUS_DIR = REPO_ROOT / "data" / "eval" / "ocr"
REPORT_PATH = REPO_ROOT / "docs" / "evals" / "ocr-pl.md"
COMPOSE_FILE = REPO_ROOT / "docker" / "ocr-eval" / "docker-compose.yml"

_FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
_FONT_SIZE = 28
_IMAGE_WIDTH = 900
_WRAP_CHARS = 48  # keeps lines inside _IMAGE_WIDTH at _FONT_SIZE

# Mistral OCR was dropped from the comparison: cloud-only and heavier than this
# project's 4-6 GB local-model budget (docs/intention.md), per owner decision on #106.
_DOCUMENTS: dict[str, str] = {
    "pesel_wniosek": (
        "WNIOSEK O NADANIE NUMERU PESEL\n\n"
        "Imię i nazwisko: Jan Kowalski\n"
        "Data urodzenia: 12.03.1990\n"
        "Obywatelstwo: Ukraina\n\n"
        "Wnioskodawca oświadcza, że dane podane we wniosku są zgodne z prawdą "
        "i zobowiązuje się do ich niezwłocznej aktualizacji w przypadku zmiany "
        "stanu faktycznego."
    ),
    "karta_pobytu": (
        "KARTA POBYTU\n\n"
        "Urząd do Spraw Cudzoziemców informuje, że wniosek o udzielenie "
        "zezwolenia na pobyt czasowy został złożony w dniu 05.09.2026 r. "
        "Termin rozpatrzenia sprawy wynosi do sześciu miesięcy od dnia "
        "wszczęcia postępowania."
    ),
    "nip7_zgloszenie": (
        "ZGŁOSZENIE IDENTYFIKACYJNE NIP-7\n\n"
        "Naczelnik Urzędu Skarbowego w Warszawie przyjmuje zgłoszenie "
        "identyfikacyjne osoby fizycznej nieprowadzącej działalności "
        "gospodarczej. Numer identyfikacji podatkowej zostanie nadany "
        "w terminie trzech dni roboczych."
    ),
    "swiadczenie_wychowawcze": (
        "WNIOSEK O ŚWIADCZENIE WYCHOWAWCZE\n\n"
        "Wniosek składa się w Zakładzie Ubezpieczeń Społecznych wyłącznie "
        "drogą elektroniczną. Świadczenie przysługuje na każde dziecko do "
        "ukończenia osiemnastego roku życia, niezależnie od dochodu rodziny."
    ),
    "zawiadomienie_dyskryminacja": (
        "ZAWIADOMIENIE O PRZESTĘPSTWIE Z NIENAWIŚCI\n\n"
        "Rzecznik Praw Obywatelskich przypomina, że każdy, kto doświadczył "
        "dyskryminacji ze względu na pochodzenie etniczne lub narodowość, "
        "może zgłosić zdarzenie prokuraturze niezależnie od statusu "
        "pobytowego."
    ),
}


# --- CER ---------------------------------------------------------------


def _levenshtein(reference: str, hypothesis: str) -> int:
    """Edit distance between `reference` and `hypothesis` (insert/delete/substitute)."""
    if reference == hypothesis:
        return 0
    previous = list(range(len(hypothesis) + 1))
    for i, ref_char in enumerate(reference, start=1):
        current = [i] + [0] * len(hypothesis)
        for j, hyp_char in enumerate(hypothesis, start=1):
            cost = 0 if ref_char == hyp_char else 1
            current[j] = min(
                previous[j] + 1,  # delete
                current[j - 1] + 1,  # insert
                previous[j - 1] + cost,  # substitute
            )
        previous = current
    return previous[-1]


def cer(reference: str, hypothesis: str) -> float:
    """Character error rate: edit distance over the reference length.

    An empty reference gives 0.0 when `hypothesis` is also empty, else 1.0
    (every inserted character is an error with nothing to divide by).
    """
    if not reference:
        return 0.0 if not hypothesis else 1.0
    return _levenshtein(reference, hypothesis) / len(reference)


# --- corpus --------------------------------------------------------------


@dataclass(frozen=True)
class Sample:
    sample_id: str
    image_path: Path
    reference_text: str


def generate_corpus(directory: Path = CORPUS_DIR) -> None:
    """Render `_DOCUMENTS` to synthetic scan-like PNGs with their ground truth.

    Deterministic and offline: a fixed noise seed, no network or real scans, so
    there is no licence question (issue #106, "sample scans and licence").
    """
    directory.mkdir(parents=True, exist_ok=True)
    font = ImageFont.truetype(_FONT_PATH, _FONT_SIZE)
    for sample_id, text in _DOCUMENTS.items():
        image = _render_scan(text, font)
        image.save(directory / f"{sample_id}.png")
        (directory / f"{sample_id}.txt").write_text(text, encoding="utf-8")
    _log.info("wrote %d corpus samples to %s", len(_DOCUMENTS), directory)


def _render_scan(text: str, font: ImageFont.FreeTypeFont) -> Image.Image:
    lines = [wrapped for raw in text.split("\n") for wrapped in (wrap(raw, _WRAP_CHARS) or [""])]
    line_height = _FONT_SIZE + 10
    height = line_height * len(lines) + 60
    image = Image.new("L", (_IMAGE_WIDTH, height), color=255)
    draw = ImageDraw.Draw(image)
    for row, line in enumerate(lines):
        draw.text((40, 30 + row * line_height), line, font=font, fill=0)
    # Mild scan-like noise so OCR is not reading a clean digital render.
    noise = Image.effect_noise(image.size, 18)
    image = Image.blend(image, noise, alpha=0.04)
    return image.filter(ImageFilter.GaussianBlur(radius=0.5))


def load_corpus(directory: Path = CORPUS_DIR) -> list[Sample]:
    samples = [
        Sample(
            sample_id=png.stem,
            image_path=png,
            reference_text=png.with_suffix(".txt").read_text(encoding="utf-8"),
        )
        for png in sorted(directory.glob("*.png"))
    ]
    if not samples:
        raise FileNotFoundError(f"no corpus in {directory}; run generate-corpus first")
    return samples


# --- engines ---------------------------------------------------------------


@dataclass(frozen=True)
class EngineResult:
    engine: str
    mean_cer: float
    per_sample_cer: dict[str, float]
    peak_rss_bytes: int | None  # None: not meaningful (a remote/cloud call)
    wall_seconds: float


def _score(
    engine: str,
    outputs: dict[str, str],
    samples: list[Sample],
    peak_rss: int | None,
    elapsed: float,
) -> EngineResult:
    per_sample = {s.sample_id: cer(s.reference_text, outputs[s.sample_id]) for s in samples}
    mean_cer = sum(per_sample.values()) / len(per_sample)
    return EngineResult(engine, mean_cer, per_sample, peak_rss, elapsed)


_DOCKER = "/usr/bin/docker"


def _compose(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    # argv below is always a fixed prefix plus literal strings this module passes in,
    # never shell text or caller-supplied data.
    return subprocess.run(  # noqa: S603  # nosec B603
        [_DOCKER, "compose", "-f", str(COMPOSE_FILE), *args],
        check=check,
        capture_output=True,
        text=True,
    )


def run_tesseract(samples: list[Sample]) -> EngineResult:
    """Run tesseract (+ `tesseract-ocr-pol`) for each sample in one container.

    `/usr/bin/time -v` wraps the batch entrypoint, so the reported peak RSS
    covers the whole corpus run of the tesseract process itself.
    """
    start = time.monotonic()
    result = _compose("run", "--rm", "-T", "ocr-eval-tesseract")
    elapsed = time.monotonic() - start
    outputs = json.loads(_extract_stdout_json(result.stdout))
    peak_rss = _parse_time_v_peak_kb(result.stderr)
    return _score("tesseract", outputs, samples, peak_rss * 1024 if peak_rss else None, elapsed)


def run_ocria(samples: list[Sample], port: int = 8055) -> EngineResult:
    """Start the OCRia container, OCR each sample over HTTP, then read its cgroup peak RAM."""
    _compose("up", "-d", "ocr-eval-ocria")
    start = time.monotonic()
    try:
        _wait_healthy(f"http://127.0.0.1:{port}/", timeout=120)
        outputs = {s.sample_id: _ocria_ocr(s.image_path, port) for s in samples}
        elapsed = time.monotonic() - start
        peak_rss = _cgroup_peak_rss("ocr-eval-ocria")
    finally:
        _compose("down", check=False)
    return _score("ocria", outputs, samples, peak_rss, elapsed)


def _ocria_ocr(image_path: Path, port: int) -> str:
    with image_path.open("rb") as handle:
        response = httpx.post(
            f"http://127.0.0.1:{port}/ocr",
            params={"output_format": "text"},
            files={"file": (image_path.name, handle, "image/png")},
            timeout=60,
        )
    response.raise_for_status()
    return response.json()["text"]


def run_gemini(
    samples: list[Sample], api_key: str, model: str = "gemma-4-26b-a4b-it"
) -> EngineResult:
    """OCR each sample through the Gemini API. Peak RAM is not meaningful (Google's infra)."""
    start = time.monotonic()
    outputs = {s.sample_id: _gemini_ocr(s.image_path, api_key, model) for s in samples}
    elapsed = time.monotonic() - start
    return _score("gemini", outputs, samples, None, elapsed)


# Transient on Google's side (free-tier Gemma access is frequently overloaded),
# not a client error: retried with backoff before giving up.
_RETRY_STATUS_CODES = frozenset({429, 503})
_RETRY_BACKOFF_SECONDS = (2, 4, 8)


# Without this, the model narrates its reasoning ("I need to transcribe...",
# "Check against the image...") around the transcription instead of just
# returning it, which would count as OCR error it did not actually make.
_GEMINI_PROMPT = (
    "Output only the exact text content of this scanned Polish document, nothing "
    "else: no commentary, no explanation, no headers, no notes, no quotes around "
    "it. Preserve the original line breaks. Your entire response must be the "
    "transcribed text itself."
)


def _gemini_ocr(image_path: Path, api_key: str, model: str) -> str:
    image_b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    body = {
        "contents": [
            {
                "parts": [
                    {"text": _GEMINI_PROMPT},
                    {"inline_data": {"mime_type": "image/png", "data": image_b64}},
                ]
            }
        ]
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    response = _post_with_retry(url, api_key, body)
    response.raise_for_status()
    return response.json()["candidates"][0]["content"]["parts"][0]["text"]


def _post_with_retry(url: str, api_key: str, body: dict[str, Any]) -> httpx.Response:
    for backoff in _RETRY_BACKOFF_SECONDS:
        response = httpx.post(url, params={"key": api_key}, json=body, timeout=60)
        if response.status_code not in _RETRY_STATUS_CODES:
            return response
        _log.warning("gemini %d, retrying in %ds", response.status_code, backoff)
        time.sleep(backoff)
    return httpx.post(url, params={"key": api_key}, json=body, timeout=60)


def _wait_healthy(url: str, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if httpx.get(url, timeout=3).status_code < 500:
                return
        except httpx.HTTPError:
            pass
        time.sleep(2)
    raise TimeoutError(f"{url} did not become healthy within {timeout}s")


_CGROUP_PEAK_PATHS = (
    "/sys/fs/cgroup/memory.peak",  # cgroup v2
    "/sys/fs/cgroup/memory/memory.max_usage_in_bytes",  # cgroup v1
)


def _cgroup_peak_rss(service: str) -> int | None:
    for path in _CGROUP_PEAK_PATHS:
        result = _compose("exec", "-T", service, "cat", path, check=False)
        if result.returncode == 0 and result.stdout.strip().isdigit():
            return int(result.stdout.strip())
    _log.warning("could not read cgroup peak memory for %s", service)
    return None


def _parse_time_v_peak_kb(time_v_stderr: str) -> int | None:
    for line in time_v_stderr.splitlines():
        if "Maximum resident set size" in line:
            return int(line.rsplit(":", 1)[-1].strip())
    return None


def _extract_stdout_json(stdout: str) -> str:
    # The tesseract batch entrypoint prints one JSON line after any setup logging.
    for line in reversed(stdout.splitlines()):
        if line.strip().startswith("{"):
            return line
    raise ValueError("tesseract container produced no JSON result line")


# --- report ----------------------------------------------------------------

# CER above this is not a reliable transcription (issue #106 asks for a threshold for #94).
CER_THRESHOLD = 0.08


def render_report(results: list[EngineResult], chosen: str) -> str:
    lines = [
        "# OCR eval: Polish scans",
        "",
        "Compares OCR engines on a small synthetic corpus of Polish legal-style text "
        "(`data/eval/ocr/`, generated by `scripts/eval_ocr.py generate-corpus`). "
        "Mistral OCR was dropped from the comparison before this run: cloud-only and "
        "heavier than the project's 4-6 GB local-model budget.",
        "",
        "| Engine | Mean CER | Peak RAM | Wall time | Chosen |",
        "| --- | --- | --- | --- | --- |",
    ]
    for result in results:
        if result.peak_rss_bytes:
            ram = f"{result.peak_rss_bytes / 1024 / 1024:.0f} MiB"
        else:
            ram = "n/a (cloud)"
        mark = "**yes**" if result.engine == chosen else ""
        row = (
            f"| {result.engine} | {result.mean_cer:.3f} | {ram} | "
            f"{result.wall_seconds:.1f}s | {mark} |"
        )
        lines.append(row)
    lines += [
        "",
        f"**Chosen engine: `{chosen}`.** CER threshold for #94: **{CER_THRESHOLD:.2f}** — "
        "a page whose OCR run reports a CER estimate above this is not trusted without review.",
        "",
        "Gemini (cloud) is included only as a quality reference; the project's hard budget "
        "(4-6 GB RAM, local model) rules out a cloud OCR engine as the chosen one regardless "
        "of its CER, so the choice is between the two local engines.",
        "",
        "Gemini's CER is inflated, not a sign of poor reading: both Gemma 4 models tried "
        "(`gemma-4-26b-a4b-it`, `gemma-4-31b-it`) wrap the transcription in step-by-step "
        'narration ("I need to transcribe...", "Let\'s check character by character...") '
        "that no prompt variant suppressed, and `generationConfig.thinkingConfig` is rejected "
        "as unsupported for this model. The correct text is usually present verbatim inside "
        "the response; it is just not the *only* thing returned, which is what CER measures "
        "and what a production integration would need without a bespoke extraction step.",
        "",
        "## Per-sample CER",
        "",
        "| Sample | " + " | ".join(r.engine for r in results) + " |",
        "| --- | " + " | ".join("---" for _ in results) + " |",
    ]
    for sample_id in results[0].per_sample_cer:
        row = " | ".join(f"{r.per_sample_cer[sample_id]:.3f}" for r in results)
        lines.append(f"| {sample_id} | {row} |")
    lines.append("")
    return "\n".join(lines)


def choose_engine(results: list[EngineResult]) -> str:
    """Pick the lowest-CER engine among the local ones (cloud engines are reference-only)."""
    local = [r for r in results if r.peak_rss_bytes is not None]
    if not local:
        raise ValueError("no local engine result to choose from")
    return min(local, key=lambda r: r.mean_cer).engine


# --- CLI ---------------------------------------------------------------


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("generate-corpus")
    run_parser = sub.add_parser("run")
    run_parser.add_argument(
        "--engines", default="tesseract,ocria,gemini", help="comma-separated subset to run"
    )
    args = parser.parse_args(argv)

    if args.command == "generate-corpus":
        generate_corpus()
        return

    samples = load_corpus()
    engines = args.engines.split(",")
    results: list[EngineResult] = []
    if "tesseract" in engines:
        results.append(run_tesseract(samples))
    if "ocria" in engines:
        results.append(run_ocria(samples))
    if "gemini" in engines:
        api_key = os.environ["GEMINI_API_KEY"]
        results.append(run_gemini(samples, api_key))

    chosen = choose_engine(results)
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(render_report(results, chosen), encoding="utf-8")
    _log.info("wrote %s (chosen engine: %s)", REPORT_PATH, chosen)


if __name__ == "__main__":
    main()

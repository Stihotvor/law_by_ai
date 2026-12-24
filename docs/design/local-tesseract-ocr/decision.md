# Decision: local OCR with Tesseract

## Requirements
- R1. A scanned PDF and a PNG give text with a character error rate (CER) at or below 0.08.
- R2. A PDF with a text layer does not call OCR.
- R3. A corrupt image gives a clear error, and nothing is saved.
- R4. A document that OCR read is marked as `scan` and starts as `needs_review`.
- R5. Mistral stays as an option (owner decision, recorded in ADR-0016).

Non-goals: new layout analysis, rotation of sideways pages, other languages.

## Contract
| Call | Input | Output | Error |
|---|---|---|---|
| `TesseractOcrProvider(timeout, max_bytes)` | settings `OCR_TIMEOUT`, `OCR_MAX_BYTES` | provider with `destination` None | `OcrConfigError` when `tesseract`, `pdftoppm` or `prlimit` is missing |
| `ocr_image(data, media_type)` | PNG or JPEG bytes | text | `OcrInputError` (empty, too large, wrong type, corrupt), `OcrProviderError` (no text, timeout, program does not start) |
| `ocr_pdf(data)` | PDF bytes | text of all pages, blank pages skipped | the same |
| `DocumentFetcherAgent.parse_document(bytes, name, mime)` | as `parse` | `ParsedText(text, origin)`, origin `text` or `scan` | as `parse` |
| `DocumentFetcherAgent.parse(bytes, name, mime)` | unchanged | `parse_document(...).text` | unchanged |
| `Settings.ocr_provider` | `OCR_PROVIDER` | `tesseract` (default) or `mistral` | `ValueError` for any other value |

The fetch task adds `"origin": "scan"` to the metadata of a scan. `save_document` already gives a new row `needs_review`, so the store does not change. No migration.

## Decisions
- D1. Start the programs with `subprocess`. No new Python dependency. The input goes in on stdin and never to a file. The argument list is fixed.
- D2. Render PDF pages with `pdftoppm`, not from the embedded images. Rendering handles rotation, strips and all image codecs.
- D3. Each program runs under `prlimit --as=512 MiB`. The worker container has 640 MiB. An image of 900 million pixels in under 1 MB ends the program in about 0.1 s.
- D4. One deadline (`OCR_TIMEOUT`, 120 s by default) for the whole document. A page takes about 1 s here, so the default is enough for tens of pages. A longer scan needs a higher value.
- D5. `OCR_ENABLED` stays false by default. The default provider is the local one, and there is no fallback to Mistral.

## Result
Measured in the Docker test image on the fixtures (Debian Tesseract):

| Fixture | CER | Limit |
|---|---|---|
| `tests/fixtures/scan.png` (1 page) | 0.0112 | 0.08 |
| `tests/fixtures/scan.pdf` (2 pages, no text layer) | 0.0141 | 0.08 |

The fixtures are synthetic: text drawn with DejaVu Sans, noise, blur and a skew of about 0.5 degrees, made from the texts of `scripts/eval_ocr.py`. No personal data and no licence question. Real scans (stamps, handwriting, bad paper) can be much worse. The CER of a real document is not known at run time, so the review by an admin is the control.

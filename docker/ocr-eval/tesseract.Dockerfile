# OCR eval sidecar (issue #106, profile "ocr-eval"): tesseract + the Polish
# language pack. Batch-OCRs the whole corpus in one `run --rm` call so
# scripts/eval_ocr.py can wrap the entrypoint with `/usr/bin/time -v` for one
# peak-RSS reading. Manual run only, never started by `docker compose up`.
FROM python:3.13.18-slim-trixie@sha256:ae14d4ce8771606477a81446e7ef429edd6762305fc50c84507c1041fa8285d1

RUN apt-get update && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-pol time \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir --break-system-packages pytesseract==0.3.13 pillow==13.0.0

RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin appuser
WORKDIR /app
COPY docker/ocr-eval/run_tesseract.py .
USER appuser

ENTRYPOINT ["/usr/bin/time", "-v", "python3", "run_tesseract.py"]

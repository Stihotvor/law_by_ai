# OCR eval sidecar (issue #106, profile "ocr-eval"): the OCRia-nano-1 example
# service (github.com/Stihotvor/OCRia-nano-1-example, code MIT; the
# OCRia-nano-1 model weights carry a RAIL-M-based licence — see
# docs/evals/ocr-pl.md before any production use). Needs Python 3.14 (installed
# by uv) and network at build time (git clone, uv sync) and on first run
# (ONNX weights, ~35 MB, cached in ocria_cache). Manual run only, never
# started by `docker compose up`.
FROM ghcr.io/astral-sh/uv:0.13.6@sha256:af22a52f5eafef3d78e551599d405c02df61919d18028f0cea8eda93bc9986d0 AS uv

FROM python:3.13.18-slim-trixie@sha256:ae14d4ce8771606477a81446e7ef429edd6762305fc50c84507c1041fa8285d1

COPY --from=uv /uv /uv/bin/uv
ENV PATH="/uv/bin:$PATH"

RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
# Installed under /app, not uv's default (root-owned, outside /app): appuser
# below must be able to traverse the Python 3.14 interpreter the venv symlinks to.
ENV UV_PYTHON_INSTALL_DIR=/app/.uv-python
RUN git clone --depth 1 https://github.com/Stihotvor/OCRia-nano-1-example . \
    && uv python install 3.14 \
    && uv sync --locked

RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin appuser \
    && chown -R appuser:appuser /app \
    # the ocria_cache volume copies this dir's ownership on first mount (Docker
    # seeds a new empty named volume from the image path it overlays)
    && mkdir -p /home/appuser/.cache \
    && chown -R appuser:appuser /home/appuser/.cache
USER appuser
ENV HOME=/home/appuser \
    OCRIA_AUTO_PULL=1 \
    PORT=8055 \
    # the root filesystem is read-only at runtime (compose `read_only: true`);
    # the venv was already synced at build time, so `uv run` must not re-check it
    UV_NO_SYNC=1
EXPOSE 8055

CMD ["uv", "run", "ocria-api"]

FROM ghcr.io/astral-sh/uv:0.13.6@sha256:af22a52f5eafef3d78e551599d405c02df61919d18028f0cea8eda93bc9986d0 AS uv

# ---------- runtime dependencies ----------
# Only pyproject.toml and uv.lock are copied here, so a change in src/, tests/ or
# docs/ never rebuilds the virtualenv.
FROM python:3.13.18-slim-trixie@sha256:ae14d4ce8771606477a81446e7ef429edd6762305fc50c84507c1041fa8285d1 AS builder

COPY --from=uv /uv /uv/bin/uv

ENV PATH="/uv/bin:$PATH" \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-install-project

# ---------- shared base ----------
FROM python:3.13.18-slim-trixie@sha256:ae14d4ce8771606477a81446e7ef429edd6762305fc50c84507c1041fa8285d1 AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH"

# git stores the document versions (ADR-0007).
# Local OCR: Tesseract with Polish, and pdftoppm (poppler-utils) to render scanned PDFs.
RUN apt-get update && apt-get install -y --no-install-recommends \
        git poppler-utils tesseract-ocr tesseract-ocr-pol \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin appuser \
    && install -d -o appuser -g appuser -m 0700 /var/lib/law-by-ai/versions

WORKDIR /app

# ---------- lean runtime (production / dev) ----------
# Only the virtualenv and the files named here are copied; tests, docs, and other
# repo content are intentionally excluded. The files come from the build context, not
# from another stage, so a change in tests/ or docs/ rebuilds nothing.
FROM base AS runtime

# The project itself is not installed: its packages are read from src/.
ENV PYTHONPATH=/app/src

COPY --from=builder --chown=appuser:appuser /app/.venv /app/.venv
# Alembic config + migration scripts are needed at runtime: the init service runs
# alembic upgrade head with the owner URL, and the app only checks that the
# database is at head (it reads the head from migrations/).
COPY --chown=appuser:appuser alembic.ini /app/alembic.ini
COPY --chown=appuser:appuser migrations /app/migrations
COPY --chown=appuser:appuser data/procedures /app/data/procedures
COPY --chown=appuser:appuser .streamlit /app/.streamlit
# Licence notice of Morfeusz 2 and its dictionary data.
COPY --chown=appuser:appuser THIRD_PARTY_NOTICES.md /app/THIRD_PARTY_NOTICES.md
# Last: src/ changes most often.
COPY --chown=appuser:appuser src /app/src

USER appuser
EXPOSE 8501

CMD ["streamlit", "run", "src/ui/app.py", "--server.port=8501", "--server.address=0.0.0.0"]

# ---------- test target (CI) ----------
# Full repo + dev extras so the entire test suite (including repo-structure
# smoke tests that read docs/ and .github/) runs against the live stack.
# Dependencies first, the source last, as in the e2e target.
FROM base AS test

COPY --from=uv /uv /uv/bin/uv
ENV PATH="/uv/bin:$PATH" \
    UV_LINK_MODE=copy

COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    UV_COMPILE_BYTECODE=1 uv sync --locked --no-install-project --extra dev
COPY --chown=appuser:appuser . /app
# Installs the project only: the dependencies are in the layer above.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --extra dev

USER appuser
CMD ["pytest"]

# ---------- e2e target (browser tests) ----------
# Dependencies and Chromium first, the source last: a code change then reuses
# the Chromium layer (about 1.3 GB) instead of building a new one. Needs network
# at build time.
FROM base AS e2e
COPY --from=uv /uv /uv/bin/uv
ENV PATH="/uv/bin:$PATH" \
    UV_LINK_MODE=copy \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-install-project --extra dev --extra e2e
# The Playwright Node driver needs libatomic1 before it can install the other deps.
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && /app/.venv/bin/playwright install --with-deps chromium \
    && chmod -R a+rX /ms-playwright \
    && rm -rf /var/lib/apt/lists/*
COPY --chown=appuser:appuser . /app
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --extra dev --extra e2e
USER appuser

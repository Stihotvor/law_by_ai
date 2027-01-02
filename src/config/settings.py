"""Environment-based application configuration (issue #7).

Loads ``.env`` from the repository root (if present) and exposes typed
settings derived from environment variables with sensible defaults.

Environment variable scheme — consistent *component prefix* + *subject*,
with connection strings ending in ``_URL``:

================================  ==================================  =============================
Variable                          Purpose                             Default
================================  ==================================  =============================
``POSTGRES_URL``                  App URL (role ``lawbyai_app``)      assembled from ``POSTGRES_*``
``POSTGRES_OWNER_URL``            Migration URL (role                 assembled from ``POSTGRES_*``
                                  ``lawbyai_owner``)
``LAWBYAI_APP_PASSWORD``          ``lawbyai_app`` password            *(empty)*
``LAWBYAI_OWNER_PASSWORD``        ``lawbyai_owner`` password          *(empty)*
``POSTGRES_USER``                 bootstrap superuser (postgres       ``lawbyai``
                                  only)
``POSTGRES_PASSWORD``             bootstrap superuser password        ``lawbyai``
``POSTGRES_DB``                   PostgreSQL database name            ``lawbyai``
``POSTGRES_HOST``                 PostgreSQL host                     ``localhost``
``POSTGRES_PORT``                 PostgreSQL port                     ``5432``
``REDIS_URL``                     Full Redis URL                      assembled from ``REDIS_*``
``REDIS_USER``                    Redis user                          *(empty)*
``REDIS_PASSWORD``                Redis password                      *(empty)*
``REDIS_HOST``                    Redis host                          ``localhost``
``REDIS_PORT``                    Redis port                          ``6379``
``REDIS_DB``                      Redis database number               ``0``
``CELERY_BROKER_URL``             Celery broker URL                   ``REDIS_URL``
``CELERY_RESULT_BACKEND_URL``     Celery result backend URL           ``REDIS_URL``
``APP_PORT``                      Streamlit port (Compose only)       ``8501``
``LLM_BASE_URL``                  OpenAI-compatible LLM/SLM base URL  ``http://localhost:11434/v1``
``LLM_API_KEY``                   LLM API key (empty for local)       ``(empty)``
``LLM_MODEL``                     default model (all agents unless    ``(empty)``
                                  overridden)
``LLM_MODEL_<AGENT>``             per-agent model override            ``(LLM_MODEL)``
                                  (``LLM_MODEL_LEGAL_RESEARCH``)
``LLM_<FIELD>_<AGENT>``           per-agent override of               ``(LLM_<FIELD>)``
                                  ``BASE_URL``, ``MODEL``, ``API_KEY``
                                  (``llm_setting``)
``LLM_TIMEOUT``                   seconds per LLM request             ``60.0``
``LLM_TIMEOUT_<AGENT>``           per-agent timeout override          ``(LLM_TIMEOUT)``
                                  (``llm_agent_timeout``)
``MODEL_CA_BUNDLE``               PEM file of extra certificate     *(empty)*
                                  authorities for the LLM and
                                  embedding servers
``MODEL_HOST_ALLOWLIST``          hosts the LLM and embedding     *(empty: any host)*
                                  clients may call, comma
                                  separated
``EMBEDDING_BASE_URL``            embedding provider base URL         ``http://localhost:1234/v1``
``EMBEDDING_API_KEY``             embedding API key (empty for        ``(empty)``
                                  local)
``EMBEDDING_MODEL``               embedding model name                EmbeddingGemma 2
``EMBEDDING_QUERY_PREFIX``        text before a query (empty: none)   task prefix of the model
``EMBEDDING_DOCUMENT_PREFIX``     text before a document              title prefix of the model
                                  (empty: none)
``EMBEDDING_BATCH_SIZE``          texts per embedding request         ``32``
                                  (1 to 512)
``EMBEDDING_TIMEOUT``             seconds per embedding request       ``60``
``RERANK_MODEL_NAME``             local rerank model name             *(empty)*
``RERANK_MODEL_PATH``             local rerank model path             *(empty)*
``QDRANT_URL``                    Qdrant URL                          ``http://localhost:6333``
``QDRANT_API_KEY``                Qdrant API key                      *(empty)*
``QDRANT_ALLOW_HTTP_KEY``         send the key over plain http        ``false``
``QDRANT_COLLECTION``             Qdrant collection name              ``legal_documents``
``QDRANT_VECTOR_SIZE``            Qdrant vector size (>= 1)           ``768``
``QDRANT_TIMEOUT``                Qdrant request timeout (s, > 0)     ``10``
``MEMGRAPH_URL``                  Memgraph Bolt URL                   ``bolt://localhost:7687``
``MEMGRAPH_USER``                 Memgraph user                       *(empty)*
``MEMGRAPH_PASSWORD``             Memgraph password                   *(empty)*
``MEMGRAPH_TIMEOUT``              seconds per Memgraph call (> 0)     ``10``
``MEMGRAPH_ALLOW_PLAINTEXT``      send the password over plain bolt   ``false``
``MIN_CONFIDENCE``                minimum confidence (0.1..1)         ``0.5``
``SEARCH_MIN_SIMILARITY``        lowest cosine of a vector match     ``0.3``
``SEARCH_FOREIGN_MIN_SIMILARITY``  cosine that scores 0.5 for a     ``0.72``
                                  question that is not Polish
``SEARCH_WEAK_MATCH_SIMILARITY``  Search warns when no hit of a    ``0.75``
                                  Polish question is this near (0: never)
``SEARCH_EMBEDDING_TIMEOUT``     seconds to embed one search query   ``5.0``
``OTEL_EXPORTER_OTLP_ENDPOINT``   OTLP endpoint (empty: export off)   *(empty)*
``OTEL_SERVICE_NAME``             OTel service name                   ``law-by-ai``
``APP_HEALTH_URL``                health URL of the app, for the      *(empty)*
                                  metric that the worker exports
``OCR_ENABLED``                   send documents to the OCR provider  ``false``
``MISTRAL_API_KEY``               Mistral API key (OCR)               ``(empty)``
``MISTRAL_BASE_URL``              Mistral API base URL                ``https://api.mistral.ai/v1``
``MISTRAL_OCR_MODEL``             Mistral OCR model name              ``mistral-ocr-latest``
``OCR_TIMEOUT``                   total seconds per OCR request       ``120.0``
``OCR_MAX_BYTES``                 max OCR input size in bytes         ``20971520``
``FETCH_HTTP_TIMEOUT``            total seconds per fetch HTTP        ``10.0``
                                  request
``FETCH_TOTAL_TIMEOUT``           total seconds to read one body      ``60.0``
``FETCH_MAX_BYTES``               max fetched body size in bytes      ``52428800``
``MINIO_ENDPOINT``                MinIO ``host:port`` (no scheme)     ``localhost:9000``
``MINIO_ACCESS_KEY``              MinIO access key                    *(empty)*
``MINIO_SECRET_KEY``              MinIO secret key                    *(empty)*
``MINIO_BUCKET``                  MinIO bucket for legal documents    ``legal-documents``
``MINIO_SECURE``                  use TLS for MinIO                   ``true``
``TAVILY_API_KEY``                Tavily API key                      *(empty)*
``TAVILY_TIMEOUT``                seconds per Tavily request          ``60.0``
``TAVILY_MAX_PAGES``              pages per Tavily map call           ``20``
``SEJM_MIN_INTERVAL``             seconds between Sejm requests       ``0.5``
``WEB_MIN_INTERVAL``              seconds between web requests        ``1.0``
``INIT_TENANT_ID``                first tenant id (init program)      ``platform``
``INIT_TENANT_NAME``              first tenant name (init program)    ``Platform``
``INIT_ADMIN_EMAIL``              first admin email (init program)    *(empty)*
``INIT_ADMIN_NAME``               first admin display name            ``Admin``
``INIT_ADMIN_PASSWORD``           first admin password (init          *(empty)*
                                  program)
``AUTH_COOKIE_KEY``               auth cookie signing key (32+        *(required)*
                                  chars)
``AUTH_COOKIE_NAME``              auth cookie name                    ``law_by_ai_auth``
``AUTH_COOKIE_EXPIRY_DAYS``       auth cookie lifetime in days        ``30``
``DOCUMENT_VERSIONS_PATH``        Git repository of document texts    ``var/document-versions``
                                                                      in the repo root
``ANSWER_RETENTION_DAYS``         days a stored answer is kept        ``90``
                                  (30 to 3650)
``FAILED_TASK_RETENTION_DAYS``    days a failed-task record is kept   ``30``
                                  (30 to 3650)
``LOGIN_MAX_FAILURES``            failed logins that lock further     ``5``
                                  logins
``LOGIN_WINDOW_SECONDS``          seconds in which failures are       ``900``
                                  counted
``LOGIN_LOCKOUT_SECONDS``         seconds an email stays locked       ``900``
``USER_CREATE_MAX``               user-create attempts per admin in   ``10``
                                  the window
``USER_CREATE_WINDOW_SECONDS``    seconds in which user-create        ``3600``
                                  attempts are counted
``ASK_QUESTIONS_MAX``             questions per user on the Ask page  ``20``
                                  in the window
``ASK_QUESTIONS_WINDOW_SECONDS``  seconds in which the questions of   ``3600``
                                  a user are counted
``POSTGRES_POOL_SIZE``            app DB pool size (min 1)            ``3``
``POSTGRES_MAX_OVERFLOW``         app DB pool overflow (min 0)        ``2``
``WORKER_POSTGRES_POOL_SIZE``     worker DB pool size (min 1)         ``1``
``WORKER_POSTGRES_MAX_OVERFLOW``  worker DB pool overflow (min 0)     ``1``
``MIGRATION_LOCK_TIMEOUT_S``      seconds to wait for the migration   ``300``
                                  lock
``DOCUMENTS_SEARCH_THROTTLE_MAX_HITS``  Documents-search attempts per  ``30``
                                  actor in the window
``DOCUMENTS_SEARCH_THROTTLE_WINDOW_S``  seconds in which Documents-    ``10``
                                  search attempts are counted
``DOCUMENTS_SEARCH_STATEMENT_TIMEOUT_MS``  ms before a Documents list  ``300``
                                  query is canceled
================================  ==================================  =============================

Usage::

    from config.settings import get_settings

    settings = get_settings()
    print(settings.postgres_url)        # app, worker, tests: lawbyai_app
    print(settings.postgres_owner_url)  # Alembic migrations: lawbyai_owner
    print(settings.celery_broker_url)
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from dotenv import load_dotenv

from core.citations import MIN_CONFIDENCE_FLOOR
from core.law_keys import is_law_key

# Repository root: <repo>/src/config/settings.py -> <repo>/
ROOT_DIR = Path(__file__).resolve().parents[2]

# Fixed login roles (docker/initdb/00-roles.sh). Only the passwords come from env.
APP_ROLE = "lawbyai_app"
OWNER_ROLE = "lawbyai_owner"

# Defaults for LLM fields read by ``llm_setting`` (keys are lower-case field names).
_LLM_DEFAULTS: dict[str, str] = {"base_url": "http://localhost:11434/v1"}


def load_env(env_file: str | Path | None = None, *, override: bool = False) -> None:
    """Load a ``.env`` file into the environment if it exists.

    Defaults to ``<repo root>/.env``. Existing environment variables take
    precedence unless ``override=True``.
    """
    load_dotenv(dotenv_path=env_file or ROOT_DIR / ".env", override=override)


def _positive[N: (int, float)](name: str, default: str, kind: type[N]) -> N:
    """Read env ``name`` as a positive, finite number or raise ``ValueError``."""
    raw = os.getenv(name, default)
    try:
        value = kind(raw)
    except ValueError:
        raise ValueError(f"{name} must be a number, got {raw!r}") from None
    if not 0 < value < float("inf"):
        raise ValueError(f"{name} must be positive and finite, got {raw!r}")
    return value


def _int_at_least(name: str, default: int, minimum: int) -> int:
    """Read env ``name`` as an integer of at least ``minimum`` or raise ``ValueError``.

    An unset or empty value gives ``default``. This differs from
    :func:`_positive`, which raises on an empty value.
    """
    raw = os.getenv(name, "")
    if raw == "":
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from None
    if value < minimum:
        raise ValueError(f"{name} must be at least {minimum}, got {raw!r}")
    return value


def _float_in_range(name: str, default: float, low: float, high: float) -> float:
    """Read env ``name`` as a float in ``low..high`` (both ends valid) or raise ``ValueError``.

    An unset or empty value gives ``default``. A value with only whitespace
    raises. Surrounding whitespace is stripped; ``nan`` and ``inf`` are rejected.
    """
    raw = os.getenv(name, "")
    if raw == "":
        return default
    try:
        value = float(raw.strip())
    except ValueError:
        raise ValueError(f"{name} must be a number, got {raw!r}") from None
    if not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}, got {raw!r}")
    return value


def positive_float(name: str, raw: str, default: float) -> float:
    """Parse ``raw`` (the value of env ``name``) as a positive, finite float.

    An empty ``raw`` gives ``default``. Surrounding whitespace is stripped;
    a non-number, ``nan``, ``inf``, zero or a negative value raises
    ``ValueError``. The message names ``name`` but not the raw value.
    """
    if raw == "":
        return default
    try:
        value = float(raw.strip())
    except ValueError:
        raise ValueError(f"{name} must be a number") from None
    if not 0 < value < float("inf"):
        raise ValueError(f"{name} must be positive and finite")
    return value


@dataclass(frozen=True)
class PoolConfig:
    """SQLAlchemy ``QueuePool`` sizing for one process role."""

    size: int
    max_overflow: int

    def __post_init__(self) -> None:
        """Reject a pool size below 1 or a negative overflow."""
        if self.size < 1:
            raise ValueError(f"pool size must be at least 1, got {self.size}")
        if self.max_overflow < 0:
            raise ValueError(f"pool max_overflow must be at least 0, got {self.max_overflow}")


class Settings:
    """Typed access to environment-based configuration.

    Values are read lazily from ``os.environ`` on each access, so a single
    :class:`Settings` instance always reflects the current environment.
    """

    def __init__(self) -> None:
        """Load the .env file into the environment."""
        load_env()

    # --- PostgreSQL ----------------------------------------------------------
    @property
    def postgres_user(self) -> str:
        """Return the bootstrap superuser name (postgres service and init script only)."""
        return os.getenv("POSTGRES_USER", "lawbyai")

    @property
    def postgres_password(self) -> str:
        """Return the bootstrap superuser password (postgres service and init script only)."""
        return os.getenv("POSTGRES_PASSWORD", "lawbyai")

    @property
    def postgres_app_password(self) -> str:
        """Return the ``lawbyai_app`` password."""
        return os.getenv("LAWBYAI_APP_PASSWORD", "")

    @property
    def postgres_owner_password(self) -> str:
        """Return the ``lawbyai_owner`` password."""
        return os.getenv("LAWBYAI_OWNER_PASSWORD", "")

    @property
    def postgres_db(self) -> str:
        """Return the Postgres database name."""
        return os.getenv("POSTGRES_DB", "lawbyai")

    @property
    def postgres_host(self) -> str:
        """Return the Postgres host."""
        return os.getenv("POSTGRES_HOST", "localhost")

    @property
    def postgres_port(self) -> str:
        """Return the Postgres port."""
        return os.getenv("POSTGRES_PORT", "5432")

    @property
    def postgres_url(self) -> str:
        """App SQLAlchemy URL (role ``lawbyai_app``): app, worker and tests.

        ``POSTGRES_URL`` wins when set; otherwise the URL is assembled from
        ``LAWBYAI_APP_PASSWORD`` and ``POSTGRES_*`` with URL-quoted credentials.
        """
        if url := os.getenv("POSTGRES_URL"):
            return url
        return self._postgres_role_url(APP_ROLE, self.postgres_app_password)

    @property
    def postgres_owner_url(self) -> str:
        """Migration SQLAlchemy URL (role ``lawbyai_owner``): Alembic only.

        ``POSTGRES_OWNER_URL`` wins when set; otherwise the URL is assembled from
        ``LAWBYAI_OWNER_PASSWORD`` and ``POSTGRES_*`` with URL-quoted credentials.
        """
        if url := os.getenv("POSTGRES_OWNER_URL"):
            return url
        return self._postgres_role_url(OWNER_ROLE, self.postgres_owner_password)

    def _postgres_role_url(self, role: str, password: str) -> str:
        """Assemble a URL for one login role with URL-quoted credentials."""
        user = quote(role, safe="")
        secret = quote(password, safe="")
        return f"postgresql+psycopg://{user}:{secret}@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"

    @property
    def postgres_pool_size(self) -> int:
        """App DB pool size (``POSTGRES_POOL_SIZE``, at least 1)."""
        return _int_at_least("POSTGRES_POOL_SIZE", 3, 1)

    @property
    def postgres_max_overflow(self) -> int:
        """App DB pool overflow (``POSTGRES_MAX_OVERFLOW``, at least 0)."""
        return _int_at_least("POSTGRES_MAX_OVERFLOW", 2, 0)

    @property
    def worker_postgres_pool_size(self) -> int:
        """Worker DB pool size (``WORKER_POSTGRES_POOL_SIZE``, at least 1)."""
        return _int_at_least("WORKER_POSTGRES_POOL_SIZE", 1, 1)

    @property
    def worker_postgres_max_overflow(self) -> int:
        """Worker DB pool overflow (``WORKER_POSTGRES_MAX_OVERFLOW``, at least 0)."""
        return _int_at_least("WORKER_POSTGRES_MAX_OVERFLOW", 1, 0)

    def app_pool_config(self) -> PoolConfig:
        """Return the app DB pool config; ``ValueError`` names a bad variable."""
        return PoolConfig(self.postgres_pool_size, self.postgres_max_overflow)

    def worker_pool_config(self) -> PoolConfig:
        """Return the worker DB pool config; ``ValueError`` names a bad variable."""
        return PoolConfig(self.worker_postgres_pool_size, self.worker_postgres_max_overflow)

    @property
    def migration_lock_timeout_s(self) -> float:
        """Seconds the Alembic run waits for the migration advisory lock."""
        return _positive("MIGRATION_LOCK_TIMEOUT_S", "300", float)

    # --- Redis / Celery ------------------------------------------------------
    @property
    def redis_user(self) -> str:
        """Return the Redis user name."""
        return os.getenv("REDIS_USER", "")

    @property
    def redis_password(self) -> str:
        """Return the Redis password."""
        return os.getenv("REDIS_PASSWORD", "")

    @property
    def redis_host(self) -> str:
        """Return the Redis host."""
        return os.getenv("REDIS_HOST", "localhost")

    @property
    def redis_port(self) -> str:
        """Return the Redis port."""
        return os.getenv("REDIS_PORT", "6379")

    @property
    def redis_db(self) -> str:
        """Return the Redis database number."""
        return os.getenv("REDIS_DB", "0")

    @property
    def redis_url(self) -> str:
        """Full Redis URL.

        ``REDIS_URL`` wins when set; otherwise the URL is assembled from
        ``REDIS_*`` with URL-quoted credentials.
        """
        if url := os.getenv("REDIS_URL"):
            return url
        user = quote(self.redis_user, safe="")
        password = quote(self.redis_password, safe="")
        auth = f"{user}:{password}@" if user or password else ""
        return f"redis://{auth}{self.redis_host}:{self.redis_port}/{self.redis_db}"

    @property
    def celery_broker_url(self) -> str:
        """Celery broker; falls back to ``REDIS_URL``."""
        return os.getenv("CELERY_BROKER_URL", self.redis_url)

    @property
    def celery_result_backend_url(self) -> str:
        """Celery result backend; falls back to ``REDIS_URL``."""
        return os.getenv("CELERY_RESULT_BACKEND_URL", self.redis_url)

    # --- LLM / embeddings (ADR-0014) -----------------------------------------
    @property
    def llm_base_url(self) -> str:
        """Base URL of the OpenAI-compatible LLM/SLM endpoint."""
        return os.getenv("LLM_BASE_URL", _LLM_DEFAULTS["base_url"])

    @property
    def llm_api_key(self) -> str:
        """API key for the LLM endpoint (empty for local SLMs)."""
        return os.getenv("LLM_API_KEY", "")

    @property
    def llm_model(self) -> str:
        """Default LLM/SLM model name; per-agent ``LLM_MODEL_<AGENT>``
        variables override this for individual agents."""
        return os.getenv("LLM_MODEL", "")

    @property
    def llm_model_document_fetcher(self) -> str:
        """Model for the DocumentFetcher agent (falls back to ``LLM_MODEL``)."""
        return os.getenv("LLM_MODEL_DOCUMENT_FETCHER", self.llm_model)

    @property
    def llm_model_document_processor(self) -> str:
        """Model for the DocumentProcessor agent (falls back to ``LLM_MODEL``)."""
        return os.getenv("LLM_MODEL_DOCUMENT_PROCESSOR", self.llm_model)

    @property
    def llm_model_legal_research(self) -> str:
        """Model for the LegalResearch agent (falls back to ``LLM_MODEL``)."""
        return os.getenv("LLM_MODEL_LEGAL_RESEARCH", self.llm_model)

    @property
    def llm_model_change_tracker(self) -> str:
        """Model for the ChangeTracker agent (falls back to ``LLM_MODEL``)."""
        return os.getenv("LLM_MODEL_CHANGE_TRACKER", self.llm_model)

    @property
    def llm_model_knowledge_graph(self) -> str:
        """Model for the KnowledgeGraph agent (falls back to ``LLM_MODEL``)."""
        return os.getenv("LLM_MODEL_KNOWLEDGE_GRAPH", self.llm_model)

    @property
    def llm_model_analysis(self) -> str:
        """Model for the Analysis agent (falls back to ``LLM_MODEL``)."""
        return os.getenv("LLM_MODEL_ANALYSIS", self.llm_model)

    @property
    def llm_model_bureaucracy_assistant(self) -> str:
        """Model for the BureaucracyAssistant agent (falls back to ``LLM_MODEL``)."""
        return os.getenv("LLM_MODEL_BUREAUCRACY_ASSISTANT", self.llm_model)

    @staticmethod
    def llm_var_name(field: str, agent: str | None) -> str:
        """Return ``LLM_<FIELD>_<AGENT>``, or ``LLM_<FIELD>`` when ``agent`` is ``None``."""
        name = f"LLM_{field.upper()}"
        return f"{name}_{agent.upper()}" if agent is not None else name

    def llm_setting(self, field: str, agent: str) -> str:
        """Return ``LLM_<FIELD>_<AGENT>``, else ``LLM_<FIELD>``, else the default.

        The default comes from ``_LLM_DEFAULTS`` (``""`` when the field has none).
        ``field`` and ``agent`` are upper-cased. An empty value counts as unset.
        """
        per_agent = os.getenv(self.llm_var_name(field, agent))
        global_value = os.getenv(self.llm_var_name(field, None))
        return per_agent or global_value or _LLM_DEFAULTS.get(field.lower(), "")

    def llm_agent_timeout(self, agent: str) -> float:
        """Seconds per LLM request for ``agent``: ``LLM_TIMEOUT_<AGENT>``, else ``llm_timeout``.

        The global value is read only when the per-agent value is empty, so a
        bad global value does not break a valid per-agent value.
        """
        name = self.llm_var_name("timeout", agent)
        raw = os.getenv(name, "")
        if raw == "":
            return self.llm_timeout
        # raw is not empty here, so the default is never used.
        return positive_float(name, raw, default=0.0)

    @property
    def llm_timeout(self) -> float:
        """Seconds per LLM request (``LLM_TIMEOUT``, positive, default 60)."""
        name = self.llm_var_name("timeout", None)
        return positive_float(name, os.getenv(name, ""), 60.0)

    @property
    def model_ca_bundle(self) -> str:
        """PEM file of extra authorities for the model servers (``MODEL_CA_BUNDLE``)."""
        return os.getenv("MODEL_CA_BUNDLE", "")

    @property
    def model_host_allowlist(self) -> str:
        """Hosts that the LLM and embedding clients may call (``MODEL_HOST_ALLOWLIST``)."""
        return os.getenv("MODEL_HOST_ALLOWLIST", "")

    @property
    def embedding_base_url(self) -> str:
        """Base URL of the embedding provider (may differ from the LLM)."""
        return os.getenv("EMBEDDING_BASE_URL", "http://localhost:1234/v1")

    @property
    def embedding_api_key(self) -> str:
        """API key for the embedding provider (empty for local endpoints)."""
        return os.getenv("EMBEDDING_API_KEY", "")

    @property
    def embedding_model(self) -> str:
        """Embedding model name (``EMBEDDING_MODEL``).

        The default is the choice of the owner, EmbeddingGemma 2, with the id of LM Studio.
        No evaluation has measured it. Set ``QDRANT_VECTOR_SIZE`` and the two prefixes
        together with the model.
        """
        return os.getenv("EMBEDDING_MODEL", "text-embedding-embeddinggemma-2")

    @property
    def embedding_query_prefix(self) -> str:
        """Text that the model needs before a query (``EMBEDDING_QUERY_PREFIX``; empty: none)."""
        return os.getenv("EMBEDDING_QUERY_PREFIX", "task: search result | query: ")

    @property
    def embedding_document_prefix(self) -> str:
        """Text that the model needs before a document (``EMBEDDING_DOCUMENT_PREFIX``)."""
        return os.getenv("EMBEDDING_DOCUMENT_PREFIX", "title: none | text: ")

    @property
    def embedding_batch_size(self) -> int:
        """Texts in one embedding request (``EMBEDDING_BATCH_SIZE``, 1 to 512)."""
        value = _int_at_least("EMBEDDING_BATCH_SIZE", 32, 1)
        if value > 512:
            raise ValueError(f"EMBEDDING_BATCH_SIZE must be at most 512, got {value}")
        return value

    @property
    def embedding_timeout(self) -> float:
        """Total seconds for one embedding request (``EMBEDDING_TIMEOUT``, above 0)."""
        return positive_float("EMBEDDING_TIMEOUT", os.getenv("EMBEDDING_TIMEOUT", ""), 60.0)

    # --- Local rerank model ----------------------------------------------------
    @property
    def rerank_model_name(self) -> str:
        """Local rerank model name (empty when unset)."""
        return os.getenv("RERANK_MODEL_NAME") or ""

    @property
    def rerank_model_path(self) -> str:
        """Local rerank model path (empty when unset)."""
        return os.getenv("RERANK_MODEL_PATH") or ""

    # --- Document versions (ADR-0007) ----------------------------------------
    @property
    def document_versions_path(self) -> Path:
        """Directory of the Git repository that holds the document versions."""
        raw = os.getenv("DOCUMENT_VERSIONS_PATH")
        return Path(raw) if raw else ROOT_DIR / "var" / "document-versions"

    # --- Qdrant and retrieval ------------------------------------------------
    @property
    def qdrant_url(self) -> str:
        """Qdrant URL (plain string, no scheme check)."""
        return os.getenv("QDRANT_URL") or "http://localhost:6333"

    @property
    def qdrant_api_key(self) -> str:
        """Qdrant API key (secret, env only, empty when unset)."""
        return os.getenv("QDRANT_API_KEY") or ""

    @property
    def qdrant_allow_http_key(self) -> bool:
        """Whether the Qdrant key may cross plain http (private network only)."""
        value = os.getenv("QDRANT_ALLOW_HTTP_KEY", "false")
        return value.strip().lower() in {"1", "true", "yes", "on"}

    @property
    def qdrant_collection(self) -> str:
        """Qdrant collection that holds legal documents."""
        return os.getenv("QDRANT_COLLECTION") or "legal_documents"

    @property
    def qdrant_vector_size(self) -> int:
        """Qdrant vector size (``QDRANT_VECTOR_SIZE``, at least 1)."""
        return _int_at_least("QDRANT_VECTOR_SIZE", 768, 1)

    @property
    def qdrant_timeout(self) -> float:
        """Qdrant request timeout in seconds (``QDRANT_TIMEOUT``, above 0)."""
        return _positive("QDRANT_TIMEOUT", "10", float)

    # --- Memgraph ----------------------------------------------------------
    @property
    def memgraph_url(self) -> str:
        """Memgraph Bolt URL (plain string, the store checks it)."""
        return os.getenv("MEMGRAPH_URL") or "bolt://localhost:7687"

    @property
    def memgraph_user(self) -> str:
        """Memgraph user (empty when unset)."""
        return os.getenv("MEMGRAPH_USER") or ""

    @property
    def memgraph_password(self) -> str:
        """Memgraph password (secret, env only, empty when unset)."""
        return os.getenv("MEMGRAPH_PASSWORD") or ""

    @property
    def memgraph_timeout(self) -> float:
        """Deadline of one Memgraph call in seconds (``MEMGRAPH_TIMEOUT``, above 0)."""
        return _positive("MEMGRAPH_TIMEOUT", "10", float)

    @property
    def memgraph_allow_plaintext(self) -> bool:
        """Whether the password may cross plain bolt (private network only)."""
        value = os.getenv("MEMGRAPH_ALLOW_PLAINTEXT", "false")
        return value.strip().lower() in {"1", "true", "yes", "on"}

    @property
    def min_confidence(self) -> float:
        """Minimum answer confidence (``MIN_CONFIDENCE``, floor to 1.0)."""
        return _float_in_range("MIN_CONFIDENCE", 0.5, MIN_CONFIDENCE_FLOOR, 1.0)

    # --- Document search --------------------------------------------------------
    @property
    def search_min_similarity(self) -> float:
        """Lowest cosine of a vector match (``SEARCH_MIN_SIMILARITY``, 0.0 to 1.0).

        The default is a start value. It depends on the embedding model and has not been
        evaluated.
        """
        return _float_in_range("SEARCH_MIN_SIMILARITY", 0.3, 0.0, 1.0)

    @property
    def search_foreign_min_similarity(self) -> float:
        """Cosine of a hit that scores 0.5 for a question that is not Polish.

        ``SEARCH_FOREIGN_MIN_SIMILARITY``, 0.5 to 1.0. It belongs to the embedding model: the
        default was measured with EmbeddingGemma 2 (``docs/evals/search.md``).
        """
        return _float_in_range("SEARCH_FOREIGN_MIN_SIMILARITY", 0.72, 0.5, 1.0)

    @property
    def search_weak_match_similarity(self) -> float:
        """Cosine under which the Search page warns that the quotes may not answer.

        ``SEARCH_WEAK_MATCH_SIMILARITY``, 0.0 to 1.0, 0 turns the warning off. It belongs to
        the embedding model: the default was measured with EmbeddingGemma 2
        (``docs/evals/search.md``).
        """
        return _float_in_range("SEARCH_WEAK_MATCH_SIMILARITY", 0.75, 0.0, 1.0)

    @property
    def search_embedding_timeout(self) -> float:
        """Total seconds to embed one query (``SEARCH_EMBEDDING_TIMEOUT``, above 0).

        After it the search goes on with full-text search only.
        """
        name = "SEARCH_EMBEDDING_TIMEOUT"
        return positive_float(name, os.getenv(name, ""), 5.0)

    # --- Observability (OpenTelemetry) ---------------------------------------
    @property
    def otel_exporter_otlp_endpoint(self) -> str:
        """OTLP exporter endpoint; empty means export off."""
        return os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT") or ""

    @property
    def otel_service_name(self) -> str:
        """Service name reported to OpenTelemetry."""
        return os.getenv("OTEL_SERVICE_NAME") or "law-by-ai"

    @property
    def app_health_url(self) -> str:
        """URL the worker asks for the health metric of the app (empty: not reported)."""
        return os.getenv("APP_HEALTH_URL") or ""

    # --- OCR ---------------------------------------------------------------
    @property
    def ocr_enabled(self) -> bool:
        """Whether scans are read with OCR (``OCR_PROVIDER`` picks the engine)."""
        return os.getenv("OCR_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}

    @property
    def ocr_provider(self) -> str:
        """OCR engine: ``tesseract`` (local, default) or ``mistral`` (cloud API)."""
        value = (os.getenv("OCR_PROVIDER") or "tesseract").strip().lower()
        if value not in {"tesseract", "mistral"}:
            raise ValueError("OCR_PROVIDER must be 'tesseract' or 'mistral'")
        return value

    @property
    def mistral_api_key(self) -> str:
        """API key for the Mistral OCR provider."""
        return os.getenv("MISTRAL_API_KEY", "")

    @property
    def mistral_base_url(self) -> str:
        """Base URL of the Mistral API."""
        return os.getenv("MISTRAL_BASE_URL", "https://api.mistral.ai/v1")

    @property
    def mistral_ocr_model(self) -> str:
        """Mistral OCR model name."""
        return os.getenv("MISTRAL_OCR_MODEL", "mistral-ocr-latest")

    @property
    def ocr_timeout(self) -> float:
        """Total timeout in seconds for the OCR of one document."""
        return _positive("OCR_TIMEOUT", "120.0", float)

    @property
    def ocr_max_bytes(self) -> int:
        """Maximum size in bytes of one OCR input (before base64)."""
        return _positive("OCR_MAX_BYTES", "20971520", int)

    # --- Document fetch ------------------------------------------------------
    @property
    def fetch_http_timeout(self) -> float:
        """Total timeout in seconds for one fetch HTTP request."""
        return _positive("FETCH_HTTP_TIMEOUT", "10.0", float)

    @property
    def fetch_total_timeout(self) -> float:
        """Wall-clock seconds allowed for reading one response body."""
        return _positive("FETCH_TOTAL_TIMEOUT", "60.0", float)

    @property
    def fetch_max_bytes(self) -> int:
        """Maximum size in bytes of one fetched document body."""
        return _positive("FETCH_MAX_BYTES", "52428800", int)

    @property
    def minio_endpoint(self) -> str:
        """MinIO endpoint as ``host:port`` without a scheme."""
        return os.getenv("MINIO_ENDPOINT", "localhost:9000")

    @property
    def minio_access_key(self) -> str:
        """MinIO access key (no default secret)."""
        return os.getenv("MINIO_ACCESS_KEY", "")

    @property
    def minio_secret_key(self) -> str:
        """MinIO secret key (no default secret)."""
        return os.getenv("MINIO_SECRET_KEY", "")

    @property
    def minio_bucket(self) -> str:
        """MinIO bucket that holds legal documents."""
        return os.getenv("MINIO_BUCKET", "legal-documents")

    @property
    def minio_secure(self) -> bool:
        """Whether to use TLS when talking to MinIO."""
        return os.getenv("MINIO_SECURE", "true").strip().lower() in {"1", "true", "yes", "on"}

    # --- Tavily and source politeness ---------------------------------------
    @property
    def tavily_api_key(self) -> str:
        """Tavily API key (secret, env only, empty when unset)."""
        return os.getenv("TAVILY_API_KEY", "")

    @property
    def tavily_timeout(self) -> float:
        """Seconds allowed for one Tavily request."""
        return _positive("TAVILY_TIMEOUT", "60.0", float)

    @property
    def tavily_max_pages(self) -> int:
        """Maximum pages one Tavily map call may return."""
        return _positive("TAVILY_MAX_PAGES", "20", int)

    @property
    def sejm_min_interval(self) -> float:
        """Minimum seconds between two outbound Sejm requests."""
        return _positive("SEJM_MIN_INTERVAL", "0.5", float)

    @property
    def web_min_interval(self) -> float:
        """Minimum seconds between two outbound requests to the same web host."""
        return _positive("WEB_MIN_INTERVAL", "1.0", float)

    # --- Init program (first tenant and admin) -------------------------------
    @property
    def init_tenant_id(self) -> str:
        """Id of the tenant the init program creates if it is missing."""
        return os.getenv("INIT_TENANT_ID", "platform")

    @property
    def init_tenant_name(self) -> str:
        """Name of the tenant the init program creates if it is missing."""
        return os.getenv("INIT_TENANT_NAME", "Platform")

    @property
    def init_admin_email(self) -> str:
        """Email of the first admin (no default)."""
        return os.getenv("INIT_ADMIN_EMAIL", "")

    @property
    def init_admin_name(self) -> str:
        """Display name of the first admin."""
        return os.getenv("INIT_ADMIN_NAME", "Admin")

    @property
    def init_admin_password(self) -> str:
        """Password of the first admin (secret, env only, no default)."""
        return os.getenv("INIT_ADMIN_PASSWORD", "")

    # --- Auth cookie -----------------------------------------------------------
    @property
    def auth_cookie_key(self) -> str:
        """Key that signs the auth cookie (secret, env only, 32+ chars)."""
        key = os.getenv("AUTH_COOKIE_KEY", "")
        # The length check also rejects the library default "some_key".
        if len(key) < 32 or key.startswith("change-me"):
            raise ValueError("AUTH_COOKIE_KEY must be a real secret of at least 32 characters")
        return key

    @property
    def auth_cookie_name(self) -> str:
        """Name of the auth cookie."""
        return os.getenv("AUTH_COOKIE_NAME", "law_by_ai_auth")

    @property
    def auth_cookie_expiry_days(self) -> int:
        """Days before the auth cookie expires."""
        return _positive("AUTH_COOKIE_EXPIRY_DAYS", "30", int)

    @property
    def law_answers_written(self) -> bool:
        """Let a model write a text above the dated quotes (``LAW_ANSWERS_WRITTEN``).

        Off by default. On, the question is sent to the server of the ``legal_research``
        model, which may be outside the host.
        """
        value = os.getenv("LAW_ANSWERS_WRITTEN", "false")
        return value.strip().lower() in {"1", "true", "yes", "on"}

    # --- Answer retention --------------------------------------------------------
    @property
    def law_versions(self) -> list[tuple[str, str]]:
        """Laws whose article versions are kept, as ``law:first consolidated text`` pairs.

        ``LAW_VERSIONS="DU/1964/93:DU/2022/1360,..."``; empty means none.
        """
        pairs: list[tuple[str, str]] = []
        for entry in filter(None, (e.strip() for e in os.getenv("LAW_VERSIONS", "").split(","))):
            law, _, first = entry.partition(":")
            if not (is_law_key(law) and is_law_key(first)):
                raise ValueError("LAW_VERSIONS entries look like DU/1964/93:DU/2022/1360")
            pairs.append((law, first))
        return pairs

    @property
    def answer_retention_days(self) -> int:
        """Days an answer or an idle checklist is kept (30 to 3650); then the purge deletes it."""
        raw = os.getenv("ANSWER_RETENTION_DAYS", "")
        if raw == "":
            return 90
        try:
            value = int(raw)
        except ValueError:
            raise ValueError(f"ANSWER_RETENTION_DAYS must be an integer, got {raw!r}") from None
        if not 30 <= value <= 3650:
            raise ValueError(f"ANSWER_RETENTION_DAYS must be 30 to 3650, got {raw!r}")
        return value

    # --- Failed-task retention ---------------------------------------------------
    @property
    def failed_task_retention_days(self) -> int:
        """Days a failed-task record is kept (30 to 3650); the purge deletes older ones."""
        raw = os.getenv("FAILED_TASK_RETENTION_DAYS", "")
        if raw == "":
            return 30
        try:
            value = int(raw)
        except ValueError:
            raise ValueError(
                f"FAILED_TASK_RETENTION_DAYS must be an integer, got {raw!r}"
            ) from None
        if not 30 <= value <= 3650:
            raise ValueError(f"FAILED_TASK_RETENTION_DAYS must be 30 to 3650, got {raw!r}")
        return value

    # --- Login throttle ----------------------------------------------------------
    @property
    def login_max_failures(self) -> int:
        """Failed logins (per email and per session), or own-password attempts of an admin,
        that lock further attempts."""
        return _positive("LOGIN_MAX_FAILURES", "5", int)

    @property
    def login_window_seconds(self) -> int:
        """Seconds in which failed logins and own-password attempts are counted."""
        return _positive("LOGIN_WINDOW_SECONDS", "900", int)

    @property
    def login_lockout_seconds(self) -> int:
        """Seconds an email stays locked after the failure that reaches the limit."""
        return _positive("LOGIN_LOCKOUT_SECONDS", "900", int)

    # --- User create limit -------------------------------------------------------
    @property
    def user_create_max(self) -> int:
        """User-create attempts per acting admin allowed in the window."""
        return _positive("USER_CREATE_MAX", "10", int)

    @property
    def user_create_window_seconds(self) -> int:
        """Seconds in which the user-create attempts of an admin are counted."""
        return _positive("USER_CREATE_WINDOW_SECONDS", "3600", int)

    # --- Ask page question limit --------------------------------------------------
    @property
    def ask_questions_max(self) -> int:
        """Questions per user allowed on the Ask page in the window."""
        return _positive("ASK_QUESTIONS_MAX", "20", int)

    @property
    def ask_questions_window_seconds(self) -> int:
        """Seconds in which the questions of a user are counted."""
        return _positive("ASK_QUESTIONS_WINDOW_SECONDS", "3600", int)

    # --- Documents search throttle and statement timeout (issue #333) -----------
    @property
    def documents_search_throttle_max_hits(self) -> int:
        """Documents-search requests per actor allowed in the window."""
        return _positive("DOCUMENTS_SEARCH_THROTTLE_MAX_HITS", "30", int)

    @property
    def documents_search_throttle_window_s(self) -> int:
        """Seconds in which the Documents-search attempts of an actor are counted."""
        return _positive("DOCUMENTS_SEARCH_THROTTLE_WINDOW_S", "10", int)

    @property
    def documents_search_statement_timeout_ms(self) -> int:
        """Milliseconds a Documents list query may run before PostgreSQL cancels it."""
        return _positive("DOCUMENTS_SEARCH_STATEMENT_TIMEOUT_MS", "300", int)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide :class:`Settings` instance."""
    return Settings()


__all__ = [
    "ROOT_DIR",
    "PoolConfig",
    "Settings",
    "get_settings",
    "load_env",
    "positive_float",
]

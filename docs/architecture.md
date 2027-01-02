---
status: draft
---

# System Architecture

> **Status:** Draft (Rev. 2) — reflects the revised architecture plan defined in
> the [Intention doc](intention.md) and tracked as **ADRs** in the
> [ADR Register](#adr-register) below.

---

## Overview

Law by AI is a self-hosted, multi-tenant platform for legal document ingestion,
processing, retrieval, and analysis. PostgreSQL is a **direct, hardcoded
integration** (ADR-0014). Each backend is, or will be, a direct integration.

All services run under Docker-Compose and communicate over the internal network.

> **Efficiency budget:** the whole stack must run **fast on ~4–6 GB RAM with a
> small local model (SLM)**. This constrains model choices, integrations,
> and task design.

---

## Architecture Principles

1. **Direct integrations** — PostgreSQL (and later each store/model) is a
   hardcoded dependency. (ADR-0014)
2. **Single provider per concern** — one relational store, one graph store, one
   vector store; avoid multi-backend abstractions a one-person project cannot
   maintain.
3. **Efficiency first** — the RAM/SLM budget governs every decision.
4. **Observable by default** — `structlog` JSON + OTel metrics/traces, shipped
   via Grafana Alloy → Grafana Cloud, anonymized. (ADR-0005)
5. **Tenant-safe by construction** — multi-tenant isolation with automated
   leak tests. (ADR-0003)
6. **Resilient tasks** — Celery tasks with retry policies and in-DB failure
   monitoring. (ADR-0006)

---

## PostgreSQL Integration (hardcoded, ADR-0014)

PostgreSQL is the single relational store, accessed directly via
`PostgreSQLStore` (`plugins/relational_db/postgres.py`) — no protocol
indirection. Schema is managed by **Alembic migrations**; see
[Migrations](migrations.md) for commands.

### `PostgreSQLStore` (`plugins/relational_db/postgres.py`)

```mermaid
classDiagram
    class PostgreSQLStore {
        +save_document()
        +get_document()
        +search_documents()
        +facet_counts()
        +get_recent_changes()
        +delete_document()
        +update_document()
        +create_tenant()
        +create_user()
        +get_user_by_email()
        +list_users()
        +find_user()
        +list_tenants()
    }
```

**MVP note**: shared document storage; per-tenant notes/states/chats isolated
via RLS (`tenant_id`). (ADR-0003)

### Document search

`search_documents` is a Polish full-text search.

- **Base forms**: Morfeusz 2 (`core/polish_text.py`) reduces each word of a
  document and of a query to its base forms, so "dzieci" finds "dziecko".
- **Index**: the store writes the forms to `legal_document.search_vector`
  (title weight A, content weight D). The column has a GIN index. The function
  `search_document_ids` reads it, because PostgreSQL does not use this index
  under row-level security. A title and a
  content share 900,000 bytes of terms. The store does not index the words after
  that, so a search for them can miss the document.
- **Match**: the search reads the first 1,000 characters of a query and at most
  32 distinct words. Each of these words must be present, in any of its base forms.
- **Ranking**: `ts_rank`, reduced for long documents, then the newest
  `last_updated`, then `id`.
- **Tenant rule**: a tenant gets its own and shared documents. A caller with no
  tenant gets shared documents only. The filter applies before the limit.
- **Filters**: `DocumentFilters` (`core/documents.py`) filters by area of law,
  jurisdiction, document type, review status and `last_updated`, joined with AND.
  `facet_counts` counts the matching documents for each area, jurisdiction and
  document type. An admin sets the area at approve. The fetch task saves the
  document type. Nothing sets the jurisdiction yet.

Known limits:

- There is no arm64 Linux install, because `morfeusz2` has no build for it.
- Plain SQL does not maintain the vector. An inserted row has none, so the search
  does not find it. An update of the text leaves the old vector.
- Stop words are not removed, so a word such as "na" must be in the document.
- Ranking is coarse for very long documents.
- The filter on the Documents page is a substring match.

### Hybrid search

`HybridSearch` (`core/search/hybrid.py`) joins the full-text ranking and the vector ranking
of Qdrant by rank. It returns approved documents only, one hit per document, with a quote and
a provisional score. PostgreSQL checks each candidate again, so an old vector cannot show a
document that the user may not read. When one source is down, the other one answers and the
result names the missing one. There is no rerank step yet.

`CitedAnswerService` (`core/search/cited_answers.py`) turns the hits into an answer with
quotes, or into a refusal, and saves it for the user. No language model writes text here.

## Direct integrations (ADR-0014)

- **Graph** (built): **Memgraph Community**, self-hosted. (ADR-0019)
- **Vector** (built): Qdrant.
- **Document versions** (built): a bare Git repository (`src/storage/git_versions.py`)
  and the table `document_version`. The fetch task writes them. (ADR-0007)
- **Knowledge sources** (built): the document fetcher (`src/agents/fetch/`). Git
  and filesystem ETL modules are planned.
- **Embedding** (built): a client for OpenAI-compatible endpoints
  (`src/core/embeddings.py`). It may differ from the LLM provider. The model waits
  for an evaluation.
- **LLM/SLM** (built): a client for OpenAI-compatible endpoints
  (`src/core/llm/`); **each agent may use its own model**.
- **Reranking** (planned): local model (ADR-0014).

---

## Services

```mermaid
graph TB
    subgraph Client
        User[User browser]
    end
    subgraph LawAI[Law by AI]
        UI[Streamlit UI]
        Auth[streamlit-authenticator + RBAC]
        Agents[Agents Layer]
        Store[PostgreSQLStore]
        Celery[Celery + Redis]
    end
    subgraph Stores
        PG[(PostgreSQL)]
        VDB[(Qdrant)]
        GDB[(Memgraph)]
        EMB[Embedding Models]
        OCR[OCR Models]
    end
    subgraph Obs[Observability]
        Logs[structlog JSON]
        OTel[OpenTelemetry]
        Alloy[Grafana Alloy]
        Cloud[Grafana Cloud]
    end

    User -->|HTTPS Streamlit| UI
    UI --> Auth
    UI --> Celery
    UI --> Agents
    Agents --> Store
    Agents --> VDB
    Agents --> GDB
    Agents --> EMB
    Agents --> OCR
    Store --> PG
    Celery -->|queues| Agents
    UI -->|spans/metrics| OTel
    Agents -->|spans/metrics| OTel
    OTel --> Alloy --> Cloud
```

### 1. Streamlit UI

- **Role**: Primary user interface — fetch, browse, search, analysis, knowledge
  graph, changes tracking, bureaucracy assistant.
- **Pages planned**:
  - **Fetch Documents** (P1) — trigger ETL, upload files
  - **Browse Documents** (P1) — list, filter, view metadata
  - **Search** (P1) — keyword + semantic + hybrid, **faceted filters**
    (document type, dates, jurisdiction), **citations with confidence**
  - **Analysis** (P2) — impact, compliance, citation
  - **Knowledge Graph** (P2) — visual exploration
  - **Changes Tracking** (P2) — **Git-backed diff-based** version comparison
  - **Bureaucracy Assistant** (P1) — step-by-step administrative procedures
- **Auth**: all pages behind **streamlit-authenticator** (login widget,
  bcrypt, signed session cookie); **RBAC** limits data management to
  `admin` (users read-only). (ADR-0013, ADR-0004)
  Run order in `src/ui/app.py`, one `st.navigation` call per run: auth settings,
  cookie, `current_user`, `_page_list(role)`, navigation (`hidden` when anonymous),
  then the login gate (anonymous, after `remember_target`) or `enter_session`,
  health status, `follow_target` and `page.run()`. Pages a role may not open are
  hidden no-access pages.
- **Frameworks**: Streamlit + custom components.
- **No public API** — API clients fetch data from the UI/backend directly.

### 2. Agents Layer

Each agent is a Python class that consumes the direct integrations
(`PostgreSQLStore` today; later Qdrant, Memgraph, LLM/embedding clients). Agents
are invoked by Celery tasks (async) or directly from the UI (synchronous).

```mermaid
classDiagram
    class DocumentFetcherAgent {
        +fetch_documents()
        +run_ocr()
        +store_raw_text()
    }
    class DocumentProcessorAgent {
        +chunk_text()
        +embed_text()
        +store_vectors()
        +build_graph_edges()
    }
    class LegalResearchAgent {
        +answer_question()
        +retrieve_citations()
    }
    class ChangeTrackerAgent {
        +track_changes()
        +generate_diff()
    }
    class KnowledgeGraphAgent {
        +parse_citations()
        +build_dependency_graph()
    }
    class AnalysisAgent {
        +analyze_impact()
        +check_compliance()
        +analyze_citations()
    }
    class BureaucracyAssistantAgent {
        +get_procedure_steps()
        +generate_documents()
        +track_progress()
    }

    DocumentFetcherAgent --> KnowledgeSource
    DocumentFetcherAgent --> PostgreSQLStore
    DocumentProcessorAgent --> PostgreSQLStore
    DocumentProcessorAgent --> Qdrant
    DocumentProcessorAgent --> Memgraph
    DocumentProcessorAgent --> Embeddings
    LegalResearchAgent --> Qdrant
    LegalResearchAgent --> Memgraph
    LegalResearchAgent --> Embeddings
    ChangeTrackerAgent --> PostgreSQLStore
    ChangeTrackerAgent --> Memgraph
    KnowledgeGraphAgent --> Memgraph
    KnowledgeGraphAgent --> PostgreSQLStore
    AnalysisAgent --> Qdrant
    AnalysisAgent --> Memgraph
    AnalysisAgent --> Embeddings
    BureaucracyAssistantAgent --> PostgreSQLStore
    BureaucracyAssistantAgent --> Qdrant
```

- **Execution model**: Human-in-the-loop — user triggers or approves each step.
- **Pre-configured pipelines** for the MVP.
- **MVP priority**: citations in LegalResearch/Analysis output; bureaucracy
  assistant delivered in MVP. (ADR-0008)

### 3. Celery + Redis

- **Role**: Async task queue for long-running operations (document fetching,
  processing, analysis).
- **Broker**: Redis.
- **Result backend**: Redis (MVP) → PostgreSQL (production).
- **Tasks**: Wrappers around agent methods (e.g., `fetch_document`,
  `process_document`, `track_changes`).
- **Efficiency**: task weights, timeouts, and concurrency tuned for the
  RAM budget.
- **Reliability (ADR-0006)**:
  - Retry policies with exponential backoff.
  - Failed tasks persisted to a **PostgreSQL `failed_tasks` table**.
  - UI exposes "re-run failed task" for any unprocessed/stuck in-DB task.

### 4. PostgreSQL (direct, ADR-0014)

- **Role**: Primary relational store.
- **Stores**: Users, tenants, document metadata, text chunks, annotations,
  processing state, **failed-task registry**, full-text search index,
  per-tenant notes/chats.
- **Multi-tenancy**: row-level security (RLS) with `tenant_id`. (ADR-0003)
- **Schema**: managed by **Alembic migrations** — see
  [Migrations](migrations.md).
- **Accessed via**: `PostgreSQLStore` directly.
- **Answers**: tables `answer` (parent) and `citation` (child). See
  "Answer and citation tables" below.

### 5. Qdrant

- **Role**: Vector store for semantic search.
- **Data**: Document chunk embeddings.
- **Multi-tenant**: one shared collection. Every point has a `tenant` payload key.
  A read returns own and shared points (`*shared*`). A write needs a tenant or
  the explicit shared marker.
- **Integration**: built. `QdrantStore` in `src/storage/qdrant.py` (ADR-0014).
- **Alias**: `QDRANT_COLLECTION` is an alias. `rebuild_document_vectors` fills the collection of
  another embedding model and then moves the alias (see "Change the embedding model" in
  `docs/operations.md`).
  Compose service `qdrant` on the backend network.

### 6. Memgraph

- **Role**: Graph store for cross-reference tracking.
- **Data**: Law articles and their relationships (amends, refers-to, depends-on,
  cited-by). It is derived data: PostgreSQL stays the source of truth. A trigger
  on `legal_document` queues each change, and a job each minute brings the graph
  up to date. `rebuild_graph` builds it again from PostgreSQL
  (`docs/design/graph-removal-rebuild/`).
- **Hosting**: self-hosted **Memgraph Community**, a Docker Compose service with
  a set memory limit. (ADR-0019) Until 2026-12-24 the plan was Neo4j AuraDB
  Free, cloud-managed (ADR-0002, superseded).
- **Multi-tenant**: the graph holds shared law only (ADR-0020). The links of a
  tenant document are in the table `document_link` under row level security.
- **Integration**: direct client, the `neo4j` Python driver over Bolt (ADR-0014,
  ADR-0019). Built: `MemgraphStore` in `src/storage/memgraph.py` and the Compose
  service `memgraph` on the backend network. `KnowledgeGraphAgent`
  (`src/agents/knowledge_graph/`) reads it. `GraphSync` in the same package
  writes it for the tasks in `src/tasks/graph.py`. No page calls the agent yet.

### 7. Embedding, Reranking & LLM

- **Embedding** — dedicated embedding provider (may differ from the LLM
  provider); chosen by **evaluation on Polish legal texts**. (ADR-0009)
- **Reranking** — local model (ADR-0014).
- **LLM/SLM** — **OpenAI-compatible endpoints**; each agent may use its own
  model (ADR-0014).
- **OCR** — local Tesseract, chosen by **evaluation on Polish documents**; runs
  inside `DocumentFetcherAgent` under the RAM budget. Mistral is an option (ADR-0016).

---

## Observability (ADR-0005)

- **Logs**: `structlog` emitting **JSON**; PII is stripped at the source
  (anonymized).
- **Metrics**: counters/histograms (task duration, queue depth, search latency,
  error rates) exported via OTel.
- **Traces**: OpenTelemetry distributed tracing across UI → Celery → agents →
  integrations.
- **Export path**: OTel → **Grafana Alloy** → **Grafana Cloud**.
- **Privacy**: no tenant/user identifiers, document content, or query text in
  telemetry; tenant ID is hashed.

```mermaid
graph LR
    UI[Streamlit] -->|OTel SDK| Alloy[Grafana Alloy]
    Celery[Celery workers] -->|OTel SDK| Alloy
    Agents[Agents] -->|OTel SDK| Alloy
    Alloy --> Cloud[Grafana Cloud]
    Logs[structlog JSON] --> Alloy
```

---

## Security (ADR-0004 / ADR-0013)

- **Authentication**: `streamlit-authenticator` login/logout widgets with
  signed session cookies; credentials come from the PostgreSQL user store
  (bcrypt-hashed passwords), with a bundled dev admin fallback. (ADR-0013)
- **Authorization (RBAC)**:
  - `admin` — manages data: ingest documents, edit/delete, manage users.
  - `user` — read-only: search, browse, query, view diffs.
- Enforced in a shared auth/RBAC layer (`core/security/`) used by the UI and
  agents; tenant context (`tenant_id`) is threaded from the authenticated
  session into the contextvar and query paths.
- **Multi-tenant isolation**: `tenant_id` enforced in every query path
  (PostgreSQL RLS, vector collection partitioning, graph subgraphs).
- **Automated leak tests** assert cross-tenant access is impossible.
  (ADR-0003)

---

## Data Flow

### Document Ingestion

```
Source (PDF / DOCX / HTML / Web / Git)
         │
         ▼
  ┌──────────────┐
  │ ETL Source   │  ← Web ETL / Git ETL
  │ Module       │
  └──────┬───────┘
         │ raw text
         ▼
  ┌──────────────────┐
  │ DocumentFetcher  │  ← Agent (via Celery task) + OCR
  │ Agent            │
  └──────┬───────────┘
         │ LegalDocument
         ▼
   ┌──────────────────┐
   │ PostgreSQLStore  │  → PostgreSQL (save document metadata)
   └──────┬───────────┘
         │
         ▼
  ┌──────────────────┐
  │ DocumentProcessor│  ← Agent
  │ Agent            │
  └──┬───────┬───────┘
     │       │
     ▼       ▼
  Embedding   Graph
  (direct)   (Memgraph)
     │           │
     ▼           ▼
   Qdrant    Memgraph    PostgreSQL
  (vectors)  (graph)    (chunks)
```

1. **ETL source module** fetches raw text from the source (web, Git, file, API).
2. **DocumentFetcherAgent** runs OCR if needed, wraps the result in a
   `LegalDocument` model, and persists it via `PostgreSQLStore`.
3. **DocumentProcessorAgent** chunks the text, generates embeddings via the
   embedding provider, stores vectors in Qdrant, and builds graph edges in Memgraph.

### Search & Q&A

```
User Query
    │
    ▼
┌──────────────────────┐
│ Hybrid Retriever      │
│ (keyword + semantic   │
│  + faceted filters)   │
└──┬─────────┬──────────┘
   │         │
   ▼         ▼
PostgreSQL  Qdrant
(FTS)       (vectors)
   │         │
   └────┬────┘
        ▼
┌──────────────┐
│ Re-ranker     │  Local (cross-encoder)
└──────┬───────┘
       │
       ▼
┌──────────────────┐
│ Graph-Guided     │  Memgraph traversal
│ Multi-Hop        │
└──────┬───────────┘
       │
       ▼
┌──────────────────────────────────────┐
│ Context + Prompt → OpenAI-compatible │
│ → Answer + Citations + Confidence    │
└──────────────────────────────────────┘
```

**MVP additions**: faceted filters (document type, dates, jurisdiction),
citations with confidence scores, and precision evaluation. (ADR-0008 / ADR-0009)

---

## Directory Structure

```
law_by_ai/
├── core/
│   ├── __init__.py
│   ├── security/
│   │   ├── passwords.py     # bcrypt hashing (ADR-0013)
│   │   ├── rbac.py          # Role checks (admin/user)
│   │   └── tenant.py        # tenant_id context helpers
│   └── observability/
│       ├── logging_setup.py # structlog JSON config (anonymized)
│       └── telemetry.py     # OTel spans and health gauges
├── plugins/                 # Direct integrations
│   └── relational_db/
│       └── postgres.py      # PostgreSQLStore (direct, ADR-0014)
├── agents/
│   ├── document_fetcher.py
│   ├── document_processor.py
│   ├── legal_research.py
│   ├── change_tracker.py
│   ├── knowledge_graph/     # laws, articles and links (built)
│   ├── analysis.py
│   └── bureaucracy_assistant.py
├── tasks/                   # Celery task definitions
│   ├── celery_app.py
│   ├── etl_tasks.py
│   └── failed_tasks.py      # in-DB failure registry + re-run
├── ui/                      # Streamlit pages
│   ├── app.py
│   ├── views/
│   │   ├── fetch.py
│   │   ├── browse.py
│   │   ├── search.py
│   │   ├── analysis.py
│   │   ├── knowledge_graph.py
│   │   ├── changes.py
│   │   └── bureaucracy.py
│   └── components/
├── config/
│   ├── settings.py          # Environment-based configuration
│   └── .env.example
├── migrations/              # Alembic migrations
│   ├── env.py
│   └── versions/
├── data/                    # Data models
│   └── models.py            # LegalDocument, DocumentChunk, GraphNode,
│                            # AnalysisResult, FailedTask, Note/Chat
├── evals/                   # Model & retrieval evaluations
│   └── bureaucracy_assistant.py  # bureaucracy assistant eval
├── docker/
│   ├── Dockerfile
│   └── docker-compose.yml   # services + healthchecks
├── tests/
│   ├── conftest.py          # global pytest config
│   ├── fixtures/            # shared test data
│   ├── factories/           # fake classes + make_* builders
│   ├── unit/                # unit tests, no external services
│   │   ├── config/
│   │   └── plugins/
│   ├── integration/         # postgres/redis tests (marked `integration`)
│   └── e2e/                 # whole-stack tests
├── scripts/
├── docs/                    # mkdocs documentation
├── alembic.ini              # Alembic configuration
├── pyproject.toml           # project metadata, deps, ruff + pytest config
├── uv.lock                  # locked dependency graph (uv)
└── README.md
```

**Tooling note:** the project is managed by a **globally-installed `uv`**
(standalone installer). `uv` is not a project dependency — it manages `.venv`
from the OS level. See the repo root `CONTRIBUTING.md` for setup.

---

## Multi-Tenant Isolation

- **Shared document storage** — documents live in shared tables/collections;
  access is scoped by `tenant_id`.
- **Per-tenant state** — notes, states, chats, and annotations are isolated
  per tenant.
- **PostgreSQL**: row-level security (RLS) keyed on `tenant_id`. On
  `legal_document` a tenant reads its own and shared rows and writes only its
  own. Code that reads this table must set the tenant (`tenant_context`), or it
  sees shared rows only.
- **Review**: approve and reject cross tenants. Two `SECURITY DEFINER` functions
  do them and write `document_review_audit` (who, what, when).
- **Qdrant**: one shared collection; every point has a `tenant` payload key.
  A read matches own and shared points, and the point id includes the tenant.
- **Memgraph**: one database; every node and edge has a `tenant` property,
  enforced in the application (ADR-0019).
- Tenant context is threaded through agents and the data store via the
  `tenant_id` field and enforced by middleware.
- **Leak tests** (ADR-0003): automated tests assert no cross-tenant read/write.

## Answer and citation tables

- `answer` holds one stored answer: question, kind, confidence, notice and
  creation time. It belongs to a tenant and a user.
- `citation` holds the citations of one answer, in order. Each row carries
  `tenant_id` and a composite foreign key to `answer (tenant_id, id)`.
  Deleting an answer deletes its citations.
- Both tables have forced row level security. A row is visible only when
  `tenant_id` equals `app.current_tenant`.
- `lawbyai_app` can read, insert and delete answers. It can read and insert
  citations. It cannot update either table.
- **Retention**: a stored answer is kept for `ANSWER_RETENTION_DAYS`
  (default 90). The floor is 30 days. The database function refuses a lower
  value.
- **Purge**: a daily Celery beat task calls the SECURITY DEFINER function
  `purge_expired_answers`. It is the only cross-tenant path. One call deletes
  at most one batch. The task makes one call with a batch of 10000 rows. The
  next daily run continues if more rows are left.

## Checklist progress table

- `procedure_progress` holds one row per step that a user ticked on the Ask
  page: the procedure, the step key, the procedure revision and the time.
- It has forced row level security, as `answer`. `lawbyai_app` can read, insert
  and delete rows. It cannot update them.
- There is no foreign key to `procedure_step`, because each import replaces the
  steps. A tick from an older revision stays, and the page marks it as
  "Procedure changed".
- **Retention**: the ticks of a user on one procedure expire together,
  `ANSWER_RETENTION_DAYS` after the last tick. A daily Celery beat task calls the
  SECURITY DEFINER function `purge_expired_progress`.

## Erasure of stored user data

- A user erases their own answers and ticks on the Ask page. A tenant admin erases
  them for any user of the tenant on the Users page. The account stays.
- One transaction deletes the rows and appends an `erase_user_data` row without
  content to `admin_action_audit`.

---

## Data Model (Conceptual)

```
Tenant
  ├── User (role: admin | user)
  ├── Document (LegalDocument)          [shared, tenant-scoped]
  │     ├── metadata (title, date, source, type, jurisdiction)
  │     ├── Chunk[] (DocumentChunk)
  │     │     ├── text
  │     │     ├── embedding (→ Qdrant)
  │     │     └── position (page, offset)
  │     └── GraphNode (→ Memgraph)
  │            ├── article_id
  │            └── relationships: amends, refers-to, depends-on, cited-by
  ├── Answer                           [per-tenant, per-user, purged after retention]
  │     └── Citation[] (law, article, paragraph, confidence, source_url)
  ├── ProcedureProgress                [per-tenant, per-user, purged after retention]
  ├── Note / Chat / State              [per-tenant]
  ├── FailedTask                       [re-run registry]
  └── Query / Session log
```

---

## Technology Stack

| Layer            | Choice                                                          |
|------------------|-----------------------------------------------------------------|
| **UI**           | Streamlit                                                        |
| **Auth**         | streamlit-authenticator + RBAC (ADR-0013)                        |
| **Task queue**   | Celery + Redis                                                   |
| **Relational DB**| PostgreSQL — direct integration + Alembic migrations (ADR-0014)  |
| **Vector store** | Qdrant                                                           |
| **Graph store**  | Memgraph Community, self-hosted (ADR-0019)                       |
| **Embeddings**   | Dedicated embedding provider (eval-selected, ADR-0009)           |
| **Reranking**    | Local model (ADR-0014)                                           |
| **LLM/SLM**      | OpenAI-compatible endpoints; per-agent models (ADR-0014)         |
| **OCR**          | Local Tesseract (eval-selected), Mistral optional (ADR-0016)     |
| **Observability**| structlog JSON + OTel → Grafana Alloy → Grafana Cloud (ADR-0005) |
| **Health checks**| Docker healthchecks per service                                  |
| **Deployment**   | Docker-Compose                                                   |

---

## Implementation Phases

The work is tracked in [7 milestones](https://github.com/Stihotvor/law_by_ai/milestones):

The MVP planning date is 2027-02-28. If work overruns, the date moves and the
scope stays.

```mermaid
flowchart LR
    P1[Phase 1<br/>Minimal Example] --> P2[Phase 2<br/>Foundation]
    P2 --> P3[Phase 3<br/>Core Integrations]
    P3 --> P4[Phase 4<br/>ETL & Embedding]
    P4 --> P5[Phase 5<br/>Agents]
    P5 --> P6[Phase 6<br/>Tasks & UI]
    P6 --> P7[Phase 7<br/>Test & Polish]
    P7 --> MVP([MVP, planning date 2027-02-28])
```

---

## Migration Paths

1. **PostgreSQL schema** — managed by Alembic migrations; see
   [Migrations](migrations.md).
2. **Manual → Automated legal updates**: Celery Beat schedule replaces manual
   triggers.

---

## ADR Register

Significant architecture decisions are tracked as Architecture Decision
Records. See the [ADR index](adr/index.md) for full records.

| ADR | Title | Status |
|-----|-------|--------|
| [ADR-0001](adr/0001-plugin-architecture.md) | Protocol-based plugins with YAML registration | Superseded by ADR-0014 |
| [ADR-0002](adr/0002-graph-database.md) | Neo4j AuraDB Free as the graph database | Superseded by ADR-0019 |
| [ADR-0003](adr/0003-multi-tenancy.md) | Shared document storage, per-tenant state | Accepted |
| [ADR-0004](adr/0004-auth-rbac.md) | JWT auth + RBAC (admin/user) — JWT superseded by ADR-0013, RBAC retained | Superseded | 2026-07-31 |
| [ADR-0005](adr/0005-observability.md) | structlog + OTel → Grafana Alloy → Grafana Cloud | Accepted |
| [ADR-0006](adr/0006-celery-reliability.md) | Celery retries + in-DB failed-task registry + re-run | Proposed |
| [ADR-0007](adr/0007-document-diffs.md) | Git-backed document-level diffs | Accepted |
| [ADR-0008](adr/0008-mvp-scope.md) | Citations, filters, bureaucracy assistant in MVP | Accepted |
| [ADR-0009](adr/0009-model-evals.md) | Embedding/OCR/hybrid-search evaluation for Polish | Proposed |
| [ADR-0010](adr/0010-health-checks.md) | Container health checks | Proposed |
| [ADR-0011](adr/0011-sla-budget.md) | Efficiency budget (4–6 GB + SLM) and basic SLAs | Accepted |
| [ADR-0012](adr/0012-license-contribution-model.md) | MIT license + contribution model (DCO, invite-only) | Proposed |
| [ADR-0013](adr/0013-streamlit-authenticator.md) | streamlit-authenticator for the core app (JWT replaced) | Accepted |
| [ADR-0014](adr/0014-hardcoded-postgresql.md) | Hardcoded PostgreSQL; plugin system deprecated | Accepted |
| [ADR-0019](adr/0019-memgraph-graph-database.md) | Self-hosted Memgraph Community as the graph database | Accepted |
| [ADR-0021](adr/0021-languages.md) | Interface language, answer language and translated texts | Accepted |

---

## Future Considerations

- **Public API server** (FastAPI) for third-party integrations.
- **Additional integrations** as features demand (e.g., notifications).
- **Annotations and comments** on documents.
- **Collaboration features** (shared tenants).
- **Multi-language UI** (Ukrainian, Polish).
- **Automated legal-update fetching** via Celery Beat.

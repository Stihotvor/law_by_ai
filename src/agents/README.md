# Agents

Business logic of the platform. Each agent is a Python class that consumes the
direct integrations (`PostgreSQLStore` today; later Qdrant, Memgraph, LLM /
embedding clients), invoked asynchronously via Celery tasks or synchronously
from the UI. Human-in-the-loop: users trigger or approve each step.

- `fetch/` — fetch + parse + OCR + persist (strategies, sources, formats)
- `document_processor.py` — split a document into chunks with offsets and metadata
- `legal_research.py` — answer questions with citations + confidence
- `change_tracker.py` — document diffs (ADR-0007)
- `knowledge_graph/` — laws, articles and the links between them
- `analysis.py` — impact / compliance / citation analysis
- `bureaucracy_assistant/` — step-by-step administrative procedures (ADR-0008)

## bureaucracy_assistant

A package, not a single file.

- `agent.py` — `BureaucracyAssistantAgent`, the public entry point
- `ports.py` — the `ProcedureRetriever` port
- `lexical_retriever.py` — `LexicalRetriever`, the default adapter (alias match)
- `advice_guard.py` — `is_advice_request`, a fixed phrase check (English, Polish)
- `types.py` — `Checklist`, `Step`, `Candidate`
- `errors.py` — `BureaucracyAssistantError`, `QuestionTooLongError`
- `text.py` — `fold`, lower-case text without diacritics

Public call: `BureaucracyAssistantAgent.answer(question)` returns a `Checklist`
or a `NoReliableAnswer` (from `core.citations`). It takes a retriever, a
`ProcedureService`, a `ChatModel` and a minimum confidence.

- `ProcedureRetriever.search(question, limit)` returns candidates, best first,
  with an absolute score. `LexicalRetriever` is the default.
- The advice guard runs before any search. A request for legal advice gets a
  `NoReliableAnswer`. So do an empty question, no match, and low confidence.
- `LexicalRetriever` compares the question with the `aliases` of each procedure, by
  Polish base form. A procedure without aliases is never matched.
- The model is called at most once, only to pick between two procedures whose
  scores are almost equal. Otherwise there is no LLM call. The question is
  passed as untrusted data. With no model configured, such a question gets a
  `NoReliableAnswer`.
- `Checklist` holds the ordered `Step` items, the language (`pl` or `en`), the
  notice and the runner-up slug. Each step has its source URL, the date it was
  last checked and where to verify it with the office. A Polish question gets the
  reviewed Polish step text, or the English text when there is none.
- Errors: `QuestionTooLongError` for a question over 4000 characters.
  `BureaucracyAssistantError` for a store or model failure.

Information only. Every result carries `NOT_LEGAL_ADVICE_NOTICE`. Every step
starts as `needs_confirmation`, so the user confirms each one. The agent stores
nothing.

## knowledge_graph

- `agent.py` — `KnowledgeGraphAgent`, the public entry point, on one `MemgraphStore`
- `extraction.py` — `extract_links`, rule-based links from Polish law text (pure, no I/O)
- `sync.py` — `GraphSync`, makes the graph show the present state of one document of
  PostgreSQL (`docs/design/graph-removal-rebuild/`)

Public calls: `add_law` (law, articles and `PART_OF`), `add_links` (`CITES`,
`AMENDS`, `REPEALS`), `dependencies` (outgoing) and `dependents` (incoming). The
reads limit the depth (1 to 5) and the count (1 to 500) and return a `Subgraph`
of nodes and edges. Keys are ELI ids (`DU/1964/93`, `DU/1964/93#art-5a`), see
`core.law_keys`. There is no LLM call. Design record:
`docs/design/knowledge-graph-agent/`.

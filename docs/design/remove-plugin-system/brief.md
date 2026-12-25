# Brief: remove the plugin system

## Overview
No production code imports the plugin system. The registry is empty. Only its own tests use it. Size M: many files, no new interface.

## Analysis
- PostgreSQL, Qdrant, the LLM client and the document fetcher are direct integrations.
- ADR-0014 keeps the scaffolding until each integration lands. Graph, embedding and reranking have not landed, but their planned work does not use the protocols.
- `tests/conftest.py` loads the fake plugin fixture for the whole suite, so the fixture and that line must go in one commit.

## Goals vs. Non-Goals
Goals: R1 to R5 in `requirements.md`. Non-goals: a rename of `src/plugins/`, removal of planned settings, a rewrite of the whole architecture page.

## Alternatives Weighed
1. **Remove everything in one step.** One amendment to ADR-0014 and one PR. Trade-off: a large deletion diff. It fails if a hidden caller exists; the search, the type check and the full tests find one.
2. **Remove each protocol when its integration lands.** This is the text of ADR-0014 today. Trade-off: small diffs, but dead code and wrong docs stay for months. It fails when an integration never lands.

## Key Decisions
Alternative 1. It gives up the example protocols as a sketch for later work. Git history keeps them.

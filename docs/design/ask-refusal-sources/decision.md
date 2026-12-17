# Decision: Ask page refusal shows no sources

## Overview
Stop rendering `closest_sources` of a `NoReliableAnswer` on the Ask page. Show the refusal text, one hint line and the notice.

## Goals and Non-Goals
Goal: a refusal never looks like an answer. Non-goals: `decide()`, storage, schema, threshold, retriever, relevance scores.

## Technical Plan
- Live view: `_show_refusal` writes `_REFUSAL`, then `_REFUSAL_HINT`. The citation loop goes away.
- History: `_show_entry` renders citations only for an `Answer`. A refusal entry shows the label, the question, the hint and the stored notice.
- Tests: change the refusal tests to check the absence of quote and link and the presence of the three texts.

## Alternatives Considered
See `brief.md`. B (label) and C (split) are rejected. A needs no schema change. A follow-up can add a labelled related block.

## Detailed Implementation
- `src/ui/views/ask.py`: add `_REFUSAL_HINT = "No source matches this question. Try other words, or ask the office."`. Remove the citation loop in `_show_refusal`. In `_show_entry`, skip citations for `NoReliableAnswer` and show the hint. Reason: this is the only place that renders a refusal.
- `tests/unit/ui/test_ask_page.py`: update `test_refusal_shows_message_and_saves_one_row` and the history entry tests. Reason: they assert the old behaviour. Add an off-topic case with citations present to prove none render.

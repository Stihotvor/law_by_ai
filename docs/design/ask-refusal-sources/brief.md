# Brief: Ask page refusal shows no sources

## Overview
`_show_refusal` and the refusal branch of `_show_entry` in `src/ui/views/ask.py` render the closest sources of a `NoReliableAnswer`. For an off-topic question these are unrelated procedure steps with links.

## Analysis
A refusal means no citation reached `min_confidence`. The closest sources are, by definition, below the threshold. The page shows real step text with real links, so a reader treats them as an answer. A label does not remove this risk.

## Goals vs. Non-Goals
- Goal: a refusal shows its reason and no source text.
- Non-goal: change `decide()`, storage, the threshold or the retriever. Show a per-source relevance score.

## Alternatives Weighed
- A. Hide the closest sources, live and in history. Mechanism: drop the citation loops. Trade-off: a near miss loses its pointers. Fails when users need hints on near-miss questions. Then a new design needs a ranked, labelled "related" block with a relevance bar.
- B. Keep them under a label "Closest sources, low relevance". Mechanism: caption plus the same loop. Trade-off: keeps hints. Fails when the reader skips the caption and reads the step as the answer, which is the reported defect.
- C. Hide live, label in history. Mechanism: two render paths. Trade-off: partial hints. Fails on consistency: the same refusal looks different in two places.

## Key Decisions
- Choose A. It is the smallest change and the only option that closes the defect. It gives up near-miss hints. A follow-up can add a labelled related block if the owner wants it.

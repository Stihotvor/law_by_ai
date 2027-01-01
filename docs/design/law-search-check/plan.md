# Law search quality check

## The problem
"Law on a date" has no repeatable quality check. The last numbers came from a throwaway run
on the Civil Code only, and five more laws are loaded now.

## The change
A question set and a script that asks each question through the same search as the page and
reports where the expected article ranks.

- `data/eval/law_search.json`: one fixed day that all six laws cover (2024-04-01), and for each
  law a few questions in Polish, English and Ukrainian. The 12 Civil Code questions of
  `docs/design/law-word-search/questions.json` are copied unchanged, and about 6 are added for
  each of the other laws. Each has the expected article, checked against the text of the law.
  No question names a law or an article number (the loader checks it). The set is committed
  before any glossary term is written.
- `src/evals/law_search.py`: reads and checks the set, ranks, counts recall, writes the
  report. Pure code, unit tested.
- `scripts/eval_law_search.py --model-note TEXT [--report PATH]`: builds `LawWordingSearch`
  from the settings, as the app does, and asks each question once with limit 15 after one
  warm-up question. It only reads. The laws must already be saved and indexed
  (`update_law_versions`). Default report: `docs/evals/law-search.md`.

## What the report says
Counts and recall in the first 4, 6 and 15, by language and by law, and the rank of each
question ("not in 15" for a miss). "First 4" is the plain rank. A second figure counts what a
written answer reads: the first 4 of the first 6 hits that need no review. Expected articles in
review are marked.

To compare two runs it also records: the day, hashes of the question set and of each law build
with its last covered day, the model note and name, vector size, both prefixes,
`SEARCH_MIN_SIMILARITY` and the CPU. Runs compare only when these match. The Civil Code rows do
not compare with the table of the word-search plan: another day, and five more laws compete.

## When the script fails
Exit code 2, and no report, when the numbers would mislead:
- the loaded laws are not exactly the laws of the set;
- a wording of a newest build has no vectors (`QdrantLawStore.missing`);
- an expected article has no wording on the day;
- the embedder or vector store fails. The search would answer from the words alone, so both
  are wrapped to raise an error that the search does not catch.

There is no pass or fail target: none is decided for law search.

## Not in scope
No change to the search. Ticket 13 (term glossary) uses this check to measure its effect.

## Tests first
Unit: the question set is valid (three languages, known law, no article number in a
question), rank and recall counting, the report, and the failure when the vector part is down.

## Gate before merge
A real run with the 8-bit EmbeddingGemma 2 on the six laws, and its report committed.

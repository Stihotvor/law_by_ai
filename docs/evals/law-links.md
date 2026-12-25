# Links between laws: precision

**Status: not measured. It waits for the owner.** The rules of
`agents.knowledge_graph.extraction` were tested with two invented acts. No real act was
available during development, because the official sites were not reachable.

| Sample | Links | Judged | Precision |
| --- | --- | --- | --- |
| Real acts (made with the steps below) | | | |
| `data/eval/links/sample-synthetic.csv` (invented acts) | 41 | 0 | |

The synthetic sample shows the format. It cannot show the precision on real law text, so
do not use it for the result.

## Steps

1. Fetch and approve some acts. Take different kinds: a code, an amending act, a
   consolidated text. About 20 acts give a useful sample.
2. Make the report and a random sample of 100 links. This also stores the links in
   PostgreSQL:

    ```bash
    uv run python scripts/link_report.py extract --out link-report
    ```

    Without a database, put the texts in files such as `DU_2024_400.txt` and add
    `--texts <folder>`.

3. Open `link-report/sample.csv`. For each row, read the quote and the source. Write
   `correct` or `wrong` in `owner_judgement`. A link is correct when the source, the type
   and the target are all right.
4. Compute the precision:

    ```bash
    uv run python scripts/link_report.py score link-report/sample.csv
    ```

5. Copy the result and the date into the table above.

With 100 links and 95 correct ones, the 95 % interval is about 89 % to 98 %. The sample
measures precision only. Links that the rules miss do not show up in it. The counts of
unresolved references in `report.md` give a first idea of those.

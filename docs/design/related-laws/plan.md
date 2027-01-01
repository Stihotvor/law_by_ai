# Related laws on Documents: titles, links and honest states

## Faults
1. A linked law that is not in Documents shows only its ELI id, with no title and no link.
2. The Civil Code shows "not loaded" although Law on a date has its article wordings.
3. "No links found." shows before `sync_graph` has handled the document.

## Changes
1. Table `act_title` (migration): `law_key` (PK, String(32) as `document_link.target_law`, CHECK
   on the key format), `title` (NULL = no such act), `text_html`, `text_pdf`, `checked_at`.
   Public data: no `tenant_id`, no RLS. App role: SELECT, INSERT, UPDATE.
2. Beat task `fetch_act_titles` (every 5 minutes, runs with no tenant, so RLS gives it the
   links of shared documents only; a key cited only by a tenant document is never sent out).
   Keys with no loaded document and no `act_title` row, at most 25 a run, in a random order
   (a failing act must not hold back the others), through `SejmEliSource`. Laws with article
   wordings are looked up too, for their file links. "Not found" or bad metadata stores NULL, retried after a day.
   Any other failure stops the run and writes nothing. Own advisory lock, run deadline,
   `expires` below the period.
3. `PostgresLawLinkReader.related()` returns per law the title (loaded document, then
   `law_version`, then `act_title`), which official files exist, and whether the law has
   article wordings. For the result it returns `queue`: "waiting", "failed" or none, from
   `graph_sync` rows joined to approved law documents that the reader can see (this copy and
   the current copy of the opened law; for incoming links any readable law).
4. Page, for a law that is not in Documents:
   `<title or "Journal of Laws 1964, item 93"> (cites), not in Documents`, then "Official
   source" and "PDF" link buttons for the files that exist, and "Read in Law on a date: <id>"
   when the law has article wordings (opens the Read a law tab with that law chosen).
5. An empty list while waiting says "Links are still being prepared. Open the page again in
   a few minutes." When the last try failed: "Links could not be prepared yet."

## Tests first
- Unit: the view (title, fallback name, link buttons, Law on a date button, both hints), the
  task's failure kinds.
- Integration (PostgreSQL): reader titles, flags and queue states under the app role and RLS;
  the task with production collaborators, HTTP mocked, a tenant-only key never requested.
- Browser: Documents shows a titled related law with its links, and the button opens Law on a
  date on that law.

## Architect review (Opus, in place of the owner)
CHANGES on the first draft, all taken into this text: no cross-tenant key function, titles
from `law_version` first, two queue states, stop on an outage, only links that exist.

## Not in this change
Page layout (the approved design is built separately). Reading Memgraph.

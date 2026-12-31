# Say per law whether it can be searched

## Problem

Home lists the loaded laws. A law is saved in PostgreSQL before its vectors are made, so
"Law on a date" can find nothing for a law that Home already lists. Home does not say which.

## Decision

Each line of the list ends with the state of its search:

- `ready`: every wording of the newest build has vectors.
- `not fully searchable yet`: at least one wording has none. A missing collection counts as this.

When the vector store or the database read for the state fails, the lines show no state and
one note says that it cannot be checked. The list itself stays.

## How

- `core.law_versions.search.wording_places(law_key, versions)` returns the key
  `(law_key, article, content_hash)` and the place of each wording. The indexing job
  (`index_wordings`) and Home both use it, so they cannot disagree on what must be there.
- Home asks `QdrantLawStore.missing` for those keys, in parts of 500. A wording is there
  when its piece 0 exists with the right place; the job writes piece 0 last.
- `missing` returns every key when the collection does not exist.
- Home draws the whole list first and then fills in the states. After the first failed law
  it asks no more, so a dead server costs one timeout.
- The state of a law is kept for 60 seconds, because the check reads the whole stored build.
  A failed check is kept too, so a dead server does not delay every page load.
- Blank wordings have no vectors and are not asked for.

The state is a read of public law only: no tenant, no stored data, no legal text or date changes.

## Tests (written first)

Unit: ready, not fully searchable yet, vector store down (page still lists the laws), missing
collection, blank wording, moved article, other server error, no call after a failure. Browser: an indexed law shows `ready` on Home.

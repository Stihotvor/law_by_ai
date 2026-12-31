# Related laws on a document

## Need
A reader of a law wants to see which laws it refers to, which laws refer to it, and to open them.
The links are already in `document_link`. No page reads them.

## What the page does
Below a document on the Documents page (the opened view and the detail under the list):
- "This law refers to": one entry per other law, with how (cites, amends, repeals).
- "Laws that refer to this law": the same, for incoming links.
- A loaded law shows its title and an "Open <ELI id>" button (sets `?document=<id>`).
  A law that is not loaded shows its ELI id and "not loaded", with no button.
- At most 100 entries in each list, then a line says that the list is cut.
- Nothing is shown for a document that is not an approved law (no ELI id, or in review):
  its stored links can belong to an older text.
- A failed read shows "Related laws cannot be read now." The rest of the page stays.

## Read
`PostgresDocumentLinkStore` is for background jobs on all tenants, so the page does not use it.
A new `PostgresLawLinkReader` in the same module, made by `PostgreSQLStore.law_link_reader()`:
- runs as the tenant of the context (`get_current_tenant()`), so row level security applies to
  `legal_document` and `document_link`, and also filters to own and shared rows itself;
- `related(document_id)` returns `None` (not readable, not approved, not a law) or the two lists;
- outgoing: the links of the newest approved copy of this law in the tenant of the document
  (older copies have no links); references that were not resolved are left out;
- incoming: links with `target_law` equal to the law of this document. The copy of each source
  law is picked first, then only its links are used;
- a link counts only while the ELI id of its document is the one of its `source_key`;
- "loaded" means an approved, readable copy;
- links of a law to itself are left out;
- when a law has a tenant copy and a shared copy, the tenant copy wins, then the newest.
The limit counts laws, not link rows. No migration, no new database grant.

## Tests (first)
- Integration (`test_document_links.py`): both directions, not-loaded target, unresolved and
  self links left out, not approved gives `None`, tenant leak: tenant B never sees the law,
  title or id of a tenant A document, and cannot read A's document.
- Page unit tests (`test_documents_page.py`): entries, open button, not loaded, failed read.

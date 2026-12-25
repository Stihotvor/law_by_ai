# Decision: law-link-extraction

## Overview

`extract_links(law_key, text)` (`src/agents/knowledge_graph/extraction.py`) finds
`CITES`, `AMENDS` and `REPEALS` links and the articles (`PART_OF`) in Polish law text.
PostgreSQL keeps the links in `document_link`, so the graph can be built again from it.

Non-goals: writing the links to the graph and rebuilding it, resolution through the
Sejm relations API, acts of the European Union, case law.

## MVP

Yes, as an assumption. The charter lists the graph store in the MVP. A graph with no
links is empty, so the extraction has to be in the MVP too. The owner has to confirm it.

## Decisions

1. **Rules, not a model.** Polish acts follow fixed drafting rules. Rules are cheap,
   repeatable and testable. The same text always gives the same links.
2. **Input is the stored document text**, not chunks. An article can span chunks.
3. **Never guess.** A reference with no sure target is stored with a reason.
4. **Links are derived data.** They can be computed again from the text at any time.

## Rules

| Text | Result |
|---|---|
| `Dz. U. z 2024 r. poz. 1061` | target `DU/2024/1061` |
| `ustawy z dnia 23 kwietnia 1964 r. ... (Dz. U. Nr 16, poz. 93)` | no year is given, so the year of the act: `DU/1964/93` |
| `M.P. z 2020 r. poz. 15` | target `MP/2020/15` |
| `poz. 810, 1565 i 1890` | the first item only. The others publish changes of the same act |
| the same act later, by date and title only | the id from the first place, when the text gives one id only |
| `art. 5 Kodeksu cywilnego` | the id in the text, else the original publication (13 acts in a table) |
| `art. 7 ust. 1 i 2 oraz art. 9 ustawy z dnia ...` | articles 7 and 9 of that act |
| `art. 7` with no act after it | article 7 of the same act |
| `W ustawie ... (Dz. U. ...) wprowadza się` | `AMENDS`, also for the articles it names |
| `Traci moc ustawa ...`, `Tracą moc: 1) ...; 2) ...` | `REPEALS` |
| `Uchyla się art. 5 ustawy ...` | `AMENDS`: the act stays in force |
| text in `„...”` | ignored: it is the wording of another act |
| `zmiany ... ogłoszone w Dz. U. ...` | ignored: a list of changes, no citation |

Each external reference gives two links: law to law, and source article to the target
article (to the law when no article is named). So "which laws cite law X" needs one step.

Reasons for an unresolved reference: `no_publication`, `no_year`, `unclear_act`
(`art. 5 tej ustawy`) and `unknown_article`.

## Contract

| Call | Inputs | Output | Errors |
|---|---|---|---|
| `extract_links(law_key, text)` | ELI id, text | `Extraction(law_key, articles, links, unresolved, truncated)` | `ValueError` for a bad key |
| `Extraction.rows()` | none | `list[DocumentLink]`, links first | none |
| `PostgresDocumentLinkStore.current_law_ids()` | none | ids of the documents that stand for a law | `SQLAlchemyError` |
| `read_law(document_id)` | id | `LawDocument` or `None` | `SQLAlchemyError` |
| `replace_links(law, links)` | `LawDocument`, links | `False` when the document is gone | `SQLAlchemyError` |
| `links_of(document_id)` | id | `list[DocumentLink]` | `SQLAlchemyError` |

- The law key is `metadata.eli` of `legal_document`. The Sejm source writes it. A document
  with no ELI id is no law of the graph.
- Only `approved` documents count. When a tenant has two approved copies of one law, the
  newest one counts (`last_updated`, then `id`).
- At most 20,000 links and 20,000 unresolved references per law. `truncated` shows a cut.
- The text is untrusted. Each scan is linear. A test checks it with hostile text.

## Data model

`document_link(document_id, position, source_key, relationship, target_key, target_law,
reason, quote)`. A row has a target or a reason, never both. The foreign key deletes the
rows with the document. `target_law` has an index: it finds every link into a law.

The quote holds text of the document, so the table has forced row level security. A link has the
rule of its document: a tenant reads the links of its own and of the shared documents, and
writes only its own.

The store serves background jobs that work on the laws of all tenants. No page and no request
may use it. It does not go around the policies. Two `SECURITY DEFINER` functions, owned by
`lawbyai_auth`, tell it where to look, and it then reads and writes each document as the
tenant of the document:

| Function | Returns |
|---|---|
| `current_law_ids()` | id and ELI id of the document that stands for each law, of all tenants |
| `law_document_tenant(id)` | the tenant of one approved law |

So `lawbyai_app` can learn the ids and ELI ids of the laws of all tenants, but no title and
no text.

## Precision

Not measured. The done condition needs a sample that the owner checked.
`docs/evals/law-links.md` has the steps. The official sites were not reachable during
development, so the rules were written and tested with two invented acts only. Real acts
can show forms that the rules miss.

## Known limits

- **A consolidated text has its own ELI id.** A citation of `DU/2024/1061` and one of
  `DU/1964/93` can mean the same Civil Code, but they are two targets. The Sejm API has the
  relation between them. The fetch agent does not store it yet. Until then, many links
  point to a law that is not in the corpus. This limits recall, not precision.
- Regulations number their provisions with `§`. They become a law node with no articles.
- A PDF can lose the superscript of `art. 22¹` and give `art. 221`.
- Acts of the European Union are left out: they have no id in `Dz. U.`.

## Tests

- Unit: two invented acts with the complete set of expected links, one case per rule,
  hostile text, limits.
- Integration: replace, cascade, approved only, privileges, migration down and up.

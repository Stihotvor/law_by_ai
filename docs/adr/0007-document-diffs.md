---
status: accepted
---

# ADR-0007: Git-backed document-level diffs

## Context

The platform must track version changes of legal documents (document-level granularity
per the Intention doc). Legal updates (e.g., an amendment to a statute) need reliable
diffing and version history.

## Decision

- **Document-level diffs**, backed by **Git**:
  - One bare Git repository holds the parsed text of every document version. Each
    document has its own branch with one file. A version is one commit.
  - `git diff` between two commits gives the diff. No custom diff logic.
- A version table in PostgreSQL, `document_version`, holds the number, the content
  hash, the commit id and the time of each version. It decides which versions exist.
  The Git repository holds the texts.
- A save of a fetched text writes the version and the document together. If Git
  fails, the save fails.
- A new content hash makes a new version. The same hash makes none.
- Scans and OCR output become text before they are stored, so their text is in Git
  too. The raw scan is not versioned.
- The version store is shared, as the documents are. A reader sees the versions of the
  documents that it can read.

## Consequences

- Reliable, auditable version history with cheap diffs.
- Reuses well-tested tooling instead of custom diff logic.
- Adds the `git` program to the images and a Git volume to the deployment. The volume
  and the database need a backup together.
- Document-level granularity (not section-level) keeps MVP scope tight.

## Alternatives Considered

- **Pure PostgreSQL JSONB version snapshots** — no diff tooling; diffs would be
  custom and fragile.
- **Section/paragraph-level diffs** — more granular but out of MVP scope.
- **A Git library in Python (dulwich)** — no program in the image, but its diff uses
  `difflib`, which is slow on long statutes.

## Related

- [Architecture](../architecture.md) — ChangeTrackerAgent, Changes Tracking UI
- [Intention](../intention.md) #38

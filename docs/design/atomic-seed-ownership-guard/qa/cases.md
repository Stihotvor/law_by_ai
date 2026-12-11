# QA cases: atomic seed ownership guard

### QA-001 New slug is imported by the seed
- Covers: Edge Cases (new slug), T1, T2
- Type: functional
- Given no procedure with slug "pesel" and no revision, and a seed file "pesel.yaml"
- When the seed runs
- Then "pesel" is saved at revision 1 and the report shows 0 skipped

### QA-002 Seed-owned, same content, no write
- Covers: Edge Cases (system:seed equal), T1
- Type: edge
- Given slug "pesel" at revision 1 by "system:seed", and the seed file has the same content
- When the seed runs
- Then no new revision is written, the result shows changed false, and the newest revision stays 1

### QA-003 Seed-owned, new content, next revision
- Covers: Edge Cases (system:seed changed), T1
- Type: functional
- Given slug "pesel" at revision 1 by "system:seed", and the seed file has a changed step title
- When the seed runs
- Then revision 2 is written by "system:seed" and the result shows changed true

### QA-004 Admin-owned, changed content, skipped
- Covers: Edge Cases (admin newest), T2
- Type: functional
- Given slug "pesel" at revision 2 by "admin@example.com", and the seed file has different content
- When the seed runs
- Then nothing is written, the newest revision stays 2 by the admin, and the report shows 1 skipped

### QA-005 Admin-owned, equal content, still skipped
- Covers: Edge Cases (owner check runs first), T2
- Type: edge
- Given slug "pesel" at revision 2 by "admin@example.com" with content equal to the seed file
- When the seed runs
- Then the file counts as skipped (1), not as unchanged, and no row changes

### QA-006 Skip is logged with slug only
- Covers: T2
- Type: functional
- Given slug "pesel" whose newest revision is by "admin@example.com"
- When the seed runs
- Then one info line "seed skipped pesel: newest revision by another actor" appears and it holds no email

### QA-007 Skipped file is absent from the result list
- Covers: T2
- Type: functional
- Given 3 seed files: 2 new and 1 admin-owned
- When the seed runs
- Then the report shows 2 imported results and 1 skipped

### QA-008 Race: admin commits first, existing slug
- Covers: Success Metrics (integration), Edge Cases (together), T3
- Type: functional
- Given slug "pesel" exists, and a second transaction holds the row lock with an uncommitted admin revision
- When the seed starts and waits (the lock wait is visible in the database), then the admin commits
- Then the seed skips, the report shows 1 skipped, and the newest revision is the admin one

### QA-009 Race: admin commits first, brand-new slug
- Covers: Edge Cases (together), T3
- Type: edge
- Given slug "new-proc" has no row, and a second transaction holds an uncommitted admin insert for it
- When the seed starts and waits, then the admin commits
- Then the seed skips and the newest revision of "new-proc" is the admin one

### QA-010 Race: seed commits first, admin writes next
- Covers: Edge Cases (seed first)
- Type: edge
- Given the seed holds the lock on "pesel" with an uncommitted revision 2 by "system:seed"
- When an admin uploads "pesel" with new content at the same time, and the seed commits
- Then the admin upload writes revision 3 and the newest revision is the admin one

### QA-011 Two seed runs at once
- Covers: Edge Cases (two seeds)
- Type: edge
- Given slug "pesel" is new, and two seed runs start together
- When both finish
- Then only one revision 1 exists and the second run wrote nothing (changed false)

### QA-012 Admin upload always writes over a seed revision
- Covers: Edge Cases (admin never checks)
- Type: functional
- Given slug "pesel" at revision 1 by "system:seed"
- When an admin uploads new content
- Then revision 2 is written by the admin

### QA-013 Admin upload over another admin revision
- Covers: Edge Cases (admin never checks)
- Type: edge
- Given slug "pesel" at revision 2 by "admin-a@example.com"
- When "admin-b@example.com" uploads new content
- Then revision 3 is written by "admin-b@example.com"

### QA-014 Negative control: check before lock loses admin content
- Covers: Success Metrics, T3
- Type: failure
- Given the old order is rebuilt in the test: read the revisions, then the admin commits, then write without the flag
- When the write runs
- Then the admin content is overwritten, which shows the test detects the race

### QA-015 Lock timeout stops the seed
- Covers: Failure Modes (lock wait), T3
- Type: failure
- Given another transaction holds the row lock on "pesel" for longer than the lock timeout (set to 200 ms in the test)
- When the seed runs
- Then the seed stops with a seed error that names "pesel.yaml", and nothing is written

### QA-016 Production lock timeout value
- Covers: Failure Modes (5 s), Technical Constraints
- Type: performance
- Given a row lock is held on "pesel" and never released
- When an import waits on it
- Then the import fails with a store error after about 5 seconds, not earlier than 4 s

### QA-017 Database error rolls back
- Covers: Failure Modes (database error)
- Type: failure
- Given the database raises an error during the guarded write of "pesel"
- When the import runs
- Then a store error is raised and no revision and no row change remain

### QA-018 Skip leaves no half-written row
- Covers: Failure Modes (skip rollback), T1
- Type: failure
- Given new slug state is absent for "other-proc", and slug "pesel" is admin-owned
- When the seed skips "pesel"
- Then the lock upsert is not committed and the data for "pesel" is identical before and after

### QA-019 Flag off with another actor writes
- Covers: T1, Edge Cases (admin never checks)
- Type: functional
- Given slug "pesel" newest revision by "admin@example.com" and the flag is off
- When the same content as another actor is saved with changed text
- Then a new revision is written and skipped is false

### QA-020 Skipped with changed is rejected
- Covers: T1
- Type: failure
- Given an import result built with skipped true and changed true
- When it is created
- Then a validation error is raised

### QA-021 Non-admin caller is rejected
- Covers: Technical Constraints (admin check), T2
- Type: security
- Given a caller with no admin principal
- When it imports a procedure
- Then a principal error is raised and nothing is written

### QA-022 Invalid YAML text is rejected
- Covers: Technical Constraints (same errors), T2
- Type: failure
- Given an admin and the text "slug: [unclosed"
- When the import runs
- Then a validation error is raised and no revision is written

### QA-023 Upload page never guards
- Covers: Business Goals (upload page unchanged), T2
- Type: functional
- Given slug "pesel" newest revision by "system:seed" and an admin uploads bytes of a valid file whose content differs from that revision
- When the upload runs
- Then the revision is written, whatever the previous actor was

### QA-024 Repeated seed run is stable
- Covers: Business Goals (seed behaviour)
- Type: edge
- Given the seed ran once on 3 files, one of them admin-owned
- When the seed runs a second time
- Then no new revision is written, and the report shows 1 skipped

### QA-025 Actor cannot be forged by an argument
- Covers: Technical Constraints (actor from principal)
- Type: security
- Given an admin "admin@example.com" is logged in
- When the import is called with the flag on
- Then the recorded actor is "admin@example.com", and no caller input sets it

### QA-026 Reader page unchanged
- Covers: Business Goals (reader page)
- Type: functional
- Given "pesel" was skipped by the seed because an admin revision is newest
- When a user opens the procedures page
- Then the admin content shows, with the admin revision number

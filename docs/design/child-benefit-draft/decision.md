# Draft procedure: child benefit (800+)

## Goal
The product covers child care, but it ships no procedure for the child benefit. Add one as a draft
that an admin uploads, checks and approves in the app.

## Decision
- The file is `data/procedures/drafts/child-benefit.yaml`. Start-up seeding reads only
  `data/procedures/*.yaml`, and it approves what it reads, so a file in `drafts/` is never seeded.
- Text is English only. Polish step text needs the owner's review first.
- Aliases are English and Polish.
- Every step cites one page of the Social Insurance Institution (ZUS), with the date it was read.
- A unit test keeps each draft valid, official, unseeded and matched by the usual questions.

## To check in the app before approval
- ZUS's page of conditions for foreigners speaks of every non-Polish citizen. Its page of 2026
  changes says the rules for EU/EFTA and UK citizens did not change. The draft says the work
  condition does not apply to them, and names the conflict.
- The yearly dates are the ones ZUS published for 2026/2027. Dates for 2027/2028 were not published.
- The ZUS main page is dated January 2025. Its question page shows no date.

## Accepted limits of matching
- "800+" is read as "800", so a question such as "fine of 800 PLN" matches.
- "benefit for a disabled child" matches "child benefit".

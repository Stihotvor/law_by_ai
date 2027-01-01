# Draft procedure: registering a birth

## Goal
The product covers child care and foreigners, but it ships no procedure for registering a birth. Add
one as a draft that an admin uploads, checks and approves in the app.

## Decision
- The file is `data/procedures/drafts/birth-registration.yaml`. Start-up seeding does not read
  `drafts/`, so it is never seeded or approved on its own.
- Text is English only. Polish step text needs the owner's review first.
- Aliases are English and Polish.
- Sources are official pages only: gov.pl, the Warsaw city office, the Civil Status Records Act on
  eli.gov.pl, the foreigners' portal (MOS), pacjent.gov.pl and ZUS.

## To check in the app before approval
- The pages on who reports, foreign documents and paternity recognition from Warsaw describe the
  Warsaw office. Other offices may differ.
- The two pages differ on paternity: gov.pl allows the mother 3 months to confirm, and the Warsaw
  page takes both declarations together. The draft says both.
- The residence steps are narrow. The MOS pages do not say how a newborn's stay counts before an
  application, or how EU registration works for a child born in Poland.
- Not covered: a child born abroad, a child of a parent with temporary protection (Ukraine), Polish
  or other citizenship, passports, the child's surname and parental leave.
- The pacjent.gov.pl page is dated December 2025. The MOS pages show no date.

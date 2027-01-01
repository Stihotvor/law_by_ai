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
  eli.gov.pl, the Family and Guardianship Code on api.sejm.gov.pl, the foreigners' portal (MOS), pacjent.gov.pl and ZUS.

## To check in the app before approval
- The pages on who reports, foreign documents and paternity recognition from Warsaw describe the
  Warsaw office. Other offices may differ.
- Paternity: the presumption of the husband's fatherhood (art. 62), the 3 months for the mother to
  confirm (art. 73) and the age rules (art. 77) follow the Family and Guardianship Code
  (Dz.U. 2026 poz. 236). The gov.pl page states the 3 months too.
- The EU filing deadline counts from the date of entry. No page read says how it counts for a child
  born in Poland.
- The residence steps are narrow. The MOS pages do not say how a newborn's stay counts before an
  application, or how EU registration works for a child born in Poland.
- Not covered: a child born abroad, a child of a parent with temporary protection (Ukraine), Polish
  or other citizenship, passports, the child's surname and parental leave.
- The pacjent.gov.pl page is dated December 2025. The MOS pages show no date.

# Draft procedure: yearly PIT return

## Goal
The product covers taxes, but it ships no procedure for the yearly PIT return. Add one as a draft
that an admin uploads, checks and approves in the app.

## Decision
- The file is `data/procedures/drafts/pit-return.yaml`. Start-up seeding does not read `drafts/`,
  so it is never seeded or approved on its own.
- It covers the return for 2026, filed in 2027.
- Text is English only. Polish step text needs the owner's review first. Aliases are English and
  Polish.
- Sources are official only: podatki.gov.pl and the consolidated PIT Act (Dz.U. 2026 poz. 592) and
  the later amending act (Dz.U. 2026 poz. 1098), read from api.sejm.gov.pl.

## To check before approval
- Automatic acceptance: from 1 January 2027, Dz.U. 2026 poz. 1098 rewrites art. 45cd of the PIT Act
  and moves automatic acceptance to art. 35ca of the National Revenue Administration Act. It also
  ends the old regulation under art. 35b(6) of that act, so a new one has to name the covered
  documents, and none was found on 2027-01-01. Check which forms are covered before approval.
- The payment and refund step cites the PIT-37 guide for 2025; art. 45(4) of the PIT Act sets the
  same payment rule for 2026.
- The English aliases say "income tax return" or a phrase such as "file a tax return". The retriever keeps
  a "tax return" that names another tax (VAT, CIT, inheritance and so on) from these steps.
- The form guide and the login page describe the 2025 return. Check the 2026 versions in February.
- gov.pl news pages could not be fetched, and some ministry pages were read from a stored copy of
  late December 2026.
- Not covered: tax rates and thresholds, the amount of each relief, income from abroad in detail,
  the youth and return reliefs, business bookkeeping, and inheritance of a business.

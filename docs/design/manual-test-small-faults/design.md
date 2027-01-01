# Small faults from the manual test

Three faults.

## 1. "When do I file my tax return?" does not find the PIT return

Cause: every PIT alias says "PIT", "income" or a Polish name. An alias matches only when the
question holds all of its words, in any order.

Change:
- Add the aliases "file a tax return", "filing a tax return", "submit a tax return",
  "tax return due" and "tax return deadline" to `data/procedures/drafts/pit-return.yaml`.
  A bare "tax return" is not added: "return" and "tax" in any order match too much.
- An earlier decision refused a bare "tax return" so that a VAT question does not get PIT
  steps. Keep that with two guards in the retriever, for aliases with "tax" and "return" that
  do not say "PIT":
  - An alias that does not say "income" needs the words "tax return" side by side in the
    question ("Is tax due when I return to Poland?" does not match), and does not match a
    question that names VAT, CIT, PCC, excise, a company, a gift, a donation, an inheritance,
    an estate or property.
  - An alias that says "income" does not match a question about corporate or company tax.
  A question that names both ("I sold property, when do I file my tax return?") is refused.
  So is "I work for a company, when do I file my income tax return?". These are accepted.
  A question that says "PIT return" still matches.
- English only. "zeznanie podatkowe" is also the name of the inheritance tax form.

The file is a draft. The new aliases work after an admin uploads and approves it again.

## 2. The notice still says the procedures wait for the owner review

Cause: `PROCEDURE_DRAFT_NOTICE` is one fixed text on Ask, Procedures and the downloads.
Readers only see approved procedures.

Change, the same text for all procedures: "These procedures were drafted by an AI. A legal
professional may not have checked them. Verify with the office before you act." The seeded
procedures are approved automatically, with no check by a person.

## 3. The login form keeps the password after log out

Checked in headless Chromium against the running app: after log out the password and email
fields are empty. The app and Streamlit do not keep them. A filled field comes from the
browser's saved passwords. No code change; a browser test pins the empty field.

## Tests, written first
- Unit: the retriever finds `pit-return` for the reported question and the new forms; finds
  nothing for questions about other taxes or for "tax" and "return" apart.
- Unit: the notice text.
- Browser: password field empty after log out.

# Ukrainian questions on Ask

## Goal
A Ukrainian question finds the right seed procedure. The reader gets the English steps, as
today: there is no reviewed Ukrainian step text, and this task adds none.

## Today
7 of 10 Ukrainian eval questions match, only because they keep PESEL, NIP or MOS in Latin
letters. "карта побиту", "тимчасове проживання" and "податковий номер" find nothing.

## Change
1. Ukrainian aliases in the 3 seed files and in their unreviewed Polish drafts (a test keeps
   them equal). Morfeusz knows Polish only, so each alias lists the case forms people type.
   Temporary residence is always anchored ("дозвіл / заява / посвідка на тимчасове
   проживання"): the bare words also mean housing, registered address or permanent stay.
   PESEL and NIP get only their Cyrillic spellings and the tax number names.
   The score and tie rules stay as they are.
2. Ukrainian advice phrases in `advice_guard.py`, so a request for advice about a residence
   card is still refused. Phrases are folded when compiled (folding turns й into и).
3. "на", "чи" and "або" join the stop words, so "песель чи НІП" reads as "PESEL or NIP".
4. Eval: 30 Ukrainian in-scope questions with a CI threshold of 27, Ukrainian off-topic and
   advice questions, and the report in `docs/evals/bureaucracy.md` again.

## Limits
- A Ukrainian form that is not listed gets a refusal.
- "карта сталого побиту" (permanent) matches the temporary card, as "karta stałego pobytu"
  and "permanent residence card" already do. The scoring is not changed here.
- Russian is out of scope.
- Seeding saves a new revision of the three procedures on an existing stack. Old ticks on
  them then show "Procedure changed after you ticked this step". Saved answers keep their
  text. A procedure that an admin uploaded, also as a draft, is skipped and gets no
  Ukrainian aliases.

## Tests first
Eval thresholds for Ukrainian, both "PESEL or NIP" spellings, and advice guard unit tests.

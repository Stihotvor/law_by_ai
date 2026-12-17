# Requirements: Users page layout

## Problem
On the Users page, button labels and table headers are cut or wrapped at 1280 px width. Examples: "Make ad…", "Reset pa…", "Statu s", "admi n". The page has seven columns inside the default centered layout, which is about 730 px wide.

## Business Goals
- An admin reads every label and manages users with no guess.
- The fix stays small and keeps all behavior.

## Requirements
- R1. At 1280 px width, no header and no button label on the Users page is cut or wrapped inside a word.
- R2. At 768 px width, the same holds, or the gap is reported at G2.
- R3. Create, deactivate, activate, role change, reset password and the "you" mark keep their behavior.
- R4. The e2e Users test checks every label, not only Deactivate.
- R5. Other pages keep the centered layout.

## Technical Constraints
- Streamlit columns with weights. The centered layout is set in `src/ui/app.py`.
- No new dependency. No change to RBAC or to the service calls.

## Edge Cases
- Long email addresses in the first column.
- Role "admin" and status "inactive" are the longest cell texts.
- Own row has the "you" text and no buttons.
- Narrow viewport: Streamlit stacks columns below about 640 px.

## Failure Modes
- Weights alone do not fix it and labels still clip. Then the layout change is needed.
- The wide layout hides a clip at 768 px. The e2e check at 768 px finds it.

## Success Metrics
- 0 clipped headers and 0 clipped buttons at 1280 px in the e2e test.
- Quality gate green: ruff check, ruff format --check, pyright, pytest.

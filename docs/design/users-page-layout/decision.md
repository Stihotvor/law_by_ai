# Decision: Users page layout

> Points 1 and 4 of the technical plan are replaced by `docs/design/users-page-layout-race/decision.md`: `src/ui/app.py` now sets the layout once per run.

## Overview
Set the wide layout for the app and give Role, Status and the action columns enough weight.

## Goals and Non-Goals
Goals: R1 to R4 of requirements.md. Non-goals: no action menu, no new behavior.

## Technical Plan
1. `src/ui/views/users.py`: call `st.set_page_config(layout="wide")` before the first element. Streamlit 1.66 accepts a second call after the one in `app.py` (checked with AppTest). Only this page changes.
2. `src/ui/views/users.py`: change `_WIDTHS` so Role and Status fit "admin", "inactive" and the header, and each button column fits "Reset password" and "Deactivate". Start with (3, 2, 1, 1, 2, 2, 2) and measure.
3. `tests/e2e/test_users_page.py`: check clipping for every header and every button, at 1280 px and 768 px.
4. `src/ui/app.py` sets `layout="centered"` on every run so other pages reset after a visit to Users.

## Alternatives Considered
See brief.md. Chosen: wide layout on the Users page only, with tuned weights. It gives up: one more page-level call, and a layout switch when the user moves between pages.

## Detailed Implementation
- No change in `src/ui/app.py`: the G1 review blocked a global change, because the login form and long text pages read worse at full width.
- `src/ui/views/users.py`: weights only, no logic change.
- `tests/e2e/test_users_page.py`: generalize `_check_label` to a list of labels, because the old check covered one button.
- If 768 px still clips, shorten no label. Report it at G2 and let the user choose.

## Result
Measured with the e2e test: `_WIDTHS = (4, 3, 2, 2, 3, 3, 3)` shows every header and button label in full at 1280 px and at 768 px. The start value (3, 2, 1, 1, 2, 2, 2) was too small.

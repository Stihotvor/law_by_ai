# Decision: Users page layout

## Overview
Set the wide layout for the app and give Role, Status and the action columns enough weight.

## Goals and Non-Goals
Goals: R1 to R4 of requirements.md. Non-goals: no action menu, no new behavior.

## Technical Plan
1. `src/ui/app.py`: `st.set_page_config(page_title="Law by AI", layout="wide")`.
2. `src/ui/views/users.py`: change `_WIDTHS` so Role and Status fit "admin", "inactive" and the header, and each button column fits "Reset password" and "Deactivate". Start with (3, 2, 1, 1, 2, 2, 2) and measure.
3. `tests/e2e/test_users_page.py`: check clipping for every header and every button, at 1280 px and 768 px.

## Alternatives Considered
See brief.md. Chosen: wide layout with tuned weights. It gives up: all pages become wide, not only Users. No other page has a table, so the other pages only gain space.

## Detailed Implementation
- `src/ui/app.py`: one argument, because the centered width is the root cause.
- `src/ui/views/users.py`: weights only, no logic change.
- `tests/e2e/test_users_page.py`: generalize `_check_label` to a list of labels, because the old check covered one button.
- If 768 px still clips, shorten no label. Report it at G2 and let the user choose.

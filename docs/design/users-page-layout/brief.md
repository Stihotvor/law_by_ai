# Brief: Users page layout

## Overview
Seven columns do not fit in the centered Streamlit layout. Each column gets 1 to 3 parts of about 11, so Role and Status get about 55 px and the buttons about 120 px.

## Analysis
Root cause: the app uses the default centered layout (`st.set_page_config(page_title=...)` in `src/ui/app.py`). The page needs width, not only better weights.

## Goals vs. Non-Goals
Goal: all labels readable at 1280 px. Non-goal: a new action UI.

## Alternatives Weighed
1. Wide layout for the app plus new column weights. Mechanism: `layout="wide"` gives about 1200 px. Trade-off: all pages become wide. Fails when the viewport is below about 900 px, then the buttons clip again.
2. Only new column weights in `users.py`. Mechanism: give the action columns more parts. Trade-off: no global change. Fails at once: the three buttons need about 380 px and the centered area is too small.
3. Short labels with tooltips. Mechanism: "Admin", "Reset". Trade-off: less clear, hidden meaning. Fails for accessibility and for the e2e names.
4. One action menu per row (popover). Mechanism: one narrow column. Trade-off: more code, two clicks per action, new e2e flows. Fails the "write less code" rule for a layout bug.

## Key Decisions
Alternative 1 on the Users page only (G1 review), with column weights tuned in `users.py`.

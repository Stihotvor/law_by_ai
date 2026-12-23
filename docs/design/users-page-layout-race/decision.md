# Decision: set the layout once per run

## Cause (confirmed on Streamlit 1.66.1)
- Each run sent two layout messages: `centered` from `src/ui/app.py`, then `wide` from `src/ui/views/users.py`.
- A direct load always has a second run about 0.4 s after the page is ready.
- The browser code applies a layout message only when it differs from the current React state, and React updates that state later, in a batch. At the second run the state is `wide`. When both messages arrive in one batch, `centered` is queued and `wide` is compared with the old `wide` state and skipped. The page stays centered.
- The recorded WebSocket messages agree: in the 12 loads that stayed narrow, the two messages came 0 to 2 ms apart. In the 8 other loads they came 6 to 28 ms apart, and the page went back to wide or never dropped.

## Decision
`src/ui/app.py` sets the layout once per run, directly after `st.navigation` returns the page. `_WIDE_PAGES` names the wide pages by `url_path`. The layout is wide only for a signed-in user who may see the page. `src/ui/views/users.py` no longer sets a layout.

The first `st.set_page_config(page_title=...)` call stays at the top, so the browser tab title does not change. It has no layout, and the browser ignores an unset layout.

This replaces points 1 and 4 of the technical plan in `docs/design/users-page-layout/decision.md`.

## Alternatives
- Wide layout everywhere with a width limit on the other pages: changes every page.
- Only make the test wait: hides the defect.

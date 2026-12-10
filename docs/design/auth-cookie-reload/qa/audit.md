# Audit: rerun or page switch on a plain page load

Read: `src/ui/app.py`, `src/ui/pages/users.py`, other pages via grep.

- `src/ui/app.py`: no `st.rerun()` and no `st.switch_page()`. It calls `require_auth()` and `st.navigation(...).run()` only.
- `src/ui/pages/users.py:96` (`_run`): `st.rerun()` after a service action. Trigger: the "Create user" form submit (line 122) or the deactivate button (line 137). Not a plain load.
- `src/ui/pages/procedures.py`, `src/ui/pages/fetch.py`: no `st.rerun()` or `st.switch_page()` call (only a docstring mention).

Result: no call runs on a plain page load. No `OPEN:` item.

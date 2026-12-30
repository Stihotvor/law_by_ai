# Home: which laws are loaded

## Problem
The Home page does not say which laws the app knows, or how fresh they are.

## Design
- Home moves from a function in `ui/app.py` to `ui/views/home.py`.
- It lists each law of `law_version` (newest build): title, key, and `known_until`,
  the last day whose amendments the build includes.
- It shows the number of approved documents that the user can read.
- It says that a law which is not listed is not covered by "Law on a date".
  Search and Ask have their own sources (approved documents and procedures).
- New store read: `PostgresLawVersionStore.loaded()`.
- A failed read shows a fixed text for that part only. The log holds the class name.

## Tests
- `tests/unit/ui/test_home_page.py`: list, count, no build, failed reads.
- `tests/integration/test_law_version_store.py`: `loaded()` reads the newest build.

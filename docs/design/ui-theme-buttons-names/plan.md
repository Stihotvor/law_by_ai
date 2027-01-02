# Theme, buttons, notices and short law names

Build task 1 of `docs/design/ui-design-book`. No data, schema or legal text changes.

## Changes

| Topic | Change |
| --- | --- |
| Theme | `.streamlit/config.toml`: light and dark colours, blue main colour and links. Streamlit follows the system setting |
| Areas and colours | `ui/components/style.py`, called once per run: buttons at least 44 px high, link buttons without a border are blue, delete and reject are red |
| Button kinds | Filled for the main action of a screen, outlined for frequent actions, no border for rare ones (download, go back, delete) |
| Labels | Start with a verb, no articles: Apply filters, Find law, Import procedure, Upload file, Fetch document, Show all documents, Go back to list |
| Notices | The legal notice and the AI draft notice are a grey line under the title, once per page. The wording is unchanged. Colored boxes stay only for a result that needs care |
| Short law names | `core/law_names.py`: six names by law id. Used in lists, choices and headings. The full title and number stay in the details |

## Left to later tasks

The buttons on an article card (task 2), filters and forms (task 3), the menu (task 7), Polish labels (task 8).

## Tests

Unit tests with Streamlit `AppTest` for button kinds, notices and names; a config test for the theme;
one browser test for the 44 px height and the link colour.

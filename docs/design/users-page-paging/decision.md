# Decision: Users page in pages, with a search by email

## Requirements

- The Users page loads and draws one page of users. The order stays by email.
- A search by a part of the email. The text is matched literally and without regard to case.
- Only users of the current tenant are counted, listed or found.
- A pending confirmation keeps its user when the page or the search changes.

Non-goals: new user fields or actions, a search by name, a new index.

## Decision

- Reuse the pattern of the Documents page: a form that applies the search, 20 rows, a line
  with the page number and the total, Previous and Next buttons.
- The store returns the total next to the rows. The page needs it for "Page 2 of 15", and it
  also says whether more rows follow.
- The rows and the total come from one statement (`count(*) OVER()`). An offset past the end
  gives no row, so a second statement then reads the total.
- The page moves back to the last page when the list got shorter. It reads the list again in
  the same run, so a success or error text is not lost.
- A pending action holds a user id. The page takes that user from the loaded rows, else by id
  from the service. When the user is not on the page, the confirmation shows above the list.
- A refused search text shows a fixed message and no list. The pending confirmation stays.
- The search text and the page number are dropped when another user signs in with the same
  browser session.

Rejected: cancel the confirmation on each page or search change. The admin then has to find
the user again, and a list that shifts because of a new user would cancel it too.

## Contract

Port `UserRepository`, `PostgreSQLStore` and `UserService`:

| Call | Output | Errors |
|---|---|---|
| `list_users(*, search="", offset=0, limit=20)` | `UserPage(rows, total)`, rows ordered by email | `UserSearchError` for a search over 256 characters or with a NUL character. `ValueError` for `limit` outside 1 to 50 or `offset` outside 0 to 10000 |
| `find_user(user_id)` | `UserRecord` or `None` (missing or in another tenant) | none of its own |

- `search` is stripped. Empty text means no filter. `%`, `_` and the escape character are literals.
- With no tenant the store returns an empty page or `None` and runs no SQL.
- The service checks the active admin before both calls, as `list_users` does today
  (`PrincipalRequiredError`). Database errors propagate unmapped.
- The arguments are checked in the store, before the tenant.
- `UserSearchError` is a `ValueError` and never holds the search text.
- `core.users` imports only `core.security`, so the limits and the check are in
  `core/users/rules.py`, `UserSearchError` is in `errors.py` and `UserPage` in `ports.py`.

## Limits

- An offset over 10000 is refused, as for documents. The page then asks for a narrower search.
- The search reads all users of the tenant (`ix_users_tenant_id`). This is fast enough for
  thousands of users, so there is no trigram index and no migration.

## QA cases

| Case | Test |
|---|---|
| Argument rules | `tests/unit/core/users/test_rules.py` |
| Admin check before both calls | `tests/unit/core/users/test_service.py` |
| Query shape, no tenant, offset past the end | `tests/unit/plugins/test_postgres_users_port.py` |
| 300 users, literal `%` and `_`, other tenant | `tests/integration/test_store_users.py` |
| Paging, search, clamp, pending action, no match, refused search text | `tests/unit/ui/test_users_page_paging.py` |
| Page, search and pending action in the browser | `tests/e2e/test_users_page.py` |

## Measured with 300 users

Chromium against the Docker stack, one CPU for the browser. A click is "Deactivate" until the
confirmation shows.

| | Before | After |
|---|---|---|
| Page load | 3.8 to 4.1 s | 1.1 to 1.2 s |
| Click (median) | 3.8 s | 0.7 s |
| Buttons on the page | 1212 | 95 |

A first run of the old page did not finish: one wait went over 100 seconds. The cause is not
known, and it did not come back in the second run.

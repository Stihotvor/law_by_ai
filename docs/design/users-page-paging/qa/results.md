# QA results

| Case | Status | Evidence |
|---|---|---|
| Many users: one page is loaded and drawn | pass | `test_many_users_come_in_pages` (300 users, real PostgreSQL), `test_many_users_load_and_draw_one_page` |
| Find a user, literal `%`, `_` and `/` | pass | `test_search_is_a_literal_part_of_the_email` |
| Other tenant: never listed, counted or found | pass | `test_search_and_lookup_never_reach_another_tenant`, `test_list_shows_no_foreign_rows` |
| Pending action survives a page and a search change | pass | `test_pending_action_keeps_its_user`, browser test `test_pending_action_survives_a_page_and_a_search_change` |
| Pending action of a user who is gone or changed is dropped | pass | `test_stale_pending_action_off_the_page_is_dropped` |
| Refused search text keeps the pending action | pass | `test_refused_search_shows_a_fixed_text_and_keeps_the_pending_action` |
| Shorter list, last page, offset limit | pass | `tests/unit/ui/test_users_page_paging.py` |
| Admin check before both calls | pass | `test_role_user_is_refused`, `test_actor_not_active_admin` |

## Reviews

| Review | Verdict |
|---|---|
| Interface | 2 findings, both fixed in the design before the code |
| Code | Pass with 4 low findings, all fixed |
| Security | Pass, no finding |
| Database | Approved: stable order, no index needed |

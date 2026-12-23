# Requirements: Users page keeps the wide layout

## Problem
At 1280 px the Users page opens with a 980 px main block, then drops to 736 px about 0.4 s later and often stays there. Labels and headers can then be cut off again. The e2e layout test measured the width once, so it passed or failed by timing.

## Requirements
- R1. 20 direct loads of `/users` keep the main block wider than 900 px for 5 seconds.
- R2. The other pages, the login form and the no-access view stay centered.
- R3. `test_sidebar_navigation_resets_layout` checks the width after it is stable.
- R4. `test_reset_password_flow` waits for the "New password" field to go away.
- R5. `scripts/e2e.sh` passes 3 times in a row.

R5 needed fixes to other races in the e2e tests. See qa/results.md.

# Small screen faults

Behaviour fixes from the manual test. No redesign; wording follows the UI design book rules.

| Fault | Fix |
| --- | --- |
| The upload box keeps the file after an import (Procedures, Fetch) | A successful import or queued upload gives the box a new key, so it is empty. A refused file stays. |
| An approved draft can stay in the Drafts table | Seen once. The page already reruns after an approval and the fault did not reproduce. A browser test now guards it; no code change. |
| An approved document offers "Reject", which deletes it | The button is "Delete document" with its own question and message. The store call is the same. An unapproved document keeps "Reject". |
| Password form: messages joined with ".;", "bytes", fields emptied | Each field shows its own message below it, the rule is in plain words, typed text stays until a change succeeds. |

Tests: unit tests for each fixed behaviour, browser tests for Procedures, Account and Documents.

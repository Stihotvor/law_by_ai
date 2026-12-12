# AFK log: users reset password

Start of this part: 2026-12-12 (after part 1 merged). Approval: the owner approved unattended delivery with /sdlc-to-afk at 2026-12-12 15:40 +01:00, for issue 315. The owner said "go ahead" for part 2 in chat.

| Event | Decision or note |
|---|---|
| Plan | Architect drafted requirements, brief, decision. dba PASS: no migration, app role may update the hash. |
| Settings | Architect advice: no new settings. The reset throttle uses its own prefix with the create limits. |
| Admin resets admin | Allowed in the same tenant, audited with the actor id. |
| Own row | Refused with `SelfPasswordResetError` (owner default: own password only through a separate flow). Not in the issue contract rows: the issue text is not edited here (outside the approval). The PR body names it. |
| Password field | Keyed field with a clear flag. `clear_on_submit` alone does not clear server state. |
| G1 review | Round 1 and round 2 found text gaps only. Fixed and checked by grep. No round 3. |

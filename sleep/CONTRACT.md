# Endpoint contract

What Kat's `/sleep` endpoint needs for the shared shortcut. `server.py` implements all of it and `test_server.py` checks it.

The user's **link** identifies them, so it's the only thing they paste:
`https://<user's kat host>/sleep?token=<token>`. The reference server also accepts `/h/<token>` or an
`X-Token` header.

**`GET <link>`** returns `{"days": N}`: how far back the shortcut should send.
Return a large number (the reference uses 3650) while you hold no data for this user, or whenever you want a
full resend. Otherwise return a few days (3), so one missed run heals itself.

**`POST <link>`** sends JSON:

```json
{
  "starts": "2026-11-29T23:30:00-05:00\n2026-11-30T03:00:00-05:00",
  "ends":   "2026-11-30T07:00:00-05:00\n2026-11-30T03:20:00-05:00",
  "values": "Asleep\nAwake",
  "focus":  "Sleep",
  "sentAt": "2026-11-30T23:41:07-05:00",
  "days":   "3",
  "client": "kat-sleep-shortcut/1"
}
```

- `starts` / `ends` / `values`: newline-separated columns, same length, line N of each is one sample.
  Dates are ISO 8601 with offset. Values are what Health writes: `In Bed`, `Asleep`, `Core`, `Deep`, `REM`,
  `Awake`. Several apps may write the same night (AutoSleep, Apple Watch, Oura), so merge overlapping
  intervals instead of adding them up.
- Duplicates (same start, end and value) must be ignored. Every run resends a few days on purpose.
- `focus`: the Focus that was on when the shortcut ran. **`Sleep` means lights out at `sentAt`**: that run
  came from the "Sleep Focus turned on" automation. Keep the first one per night (the reference ignores
  repeats within 3 hours). An empty `focus` is a wake-up or daily run.
- Respond with anything; the reference returns `{"received", "added", "nextDays", "lightsOff"}`.
- The older shapes (`{"sleep": "START|END|VALUE\n..."}` and `lightsOff`) can stay supported alongside.


## Why it is built this way

- **No per-user file.** Import Questions (`WFWorkflowImportQuestions`) ask for the link at install, so the
  file has nothing secret in it and one signature covers everyone.
- **Automations travel with the file.** `WFWorkflowTriggers` holds the same records Shortcuts keeps for
  automations made by hand (`WFUserFocusActivityTrigger`, `WFTimeOfDayTrigger`).
- **No loop.** A Repeat over every sample takes minutes per hundred samples and dies when Shortcuts goes to
  the background. Each column here is one variable with a property and date format applied, and a
  multi-item variable inside text comes out one item per line.
- **The server owns the policy.** First-run backfill, overlap and resends are decided by `GET`, so changing
  them never means reshipping the shortcut.

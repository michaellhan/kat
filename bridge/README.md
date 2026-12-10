# Kat bridge

Lets a coding agent (Claude Code, or any script) message [Kat](https://kat.ai) through Kat's own server, about
anything, not just health data. Part of [kat-plugins](../README.md).

Status: waiting on Kat. The `/message` route doesn't exist yet; `SPEC_FOR_KAT.md` is the request for it.

## Setup (once)

1. Paste [`SPEC_FOR_KAT.md`](SPEC_FOR_KAT.md) into Kat's chat. Kat adds `POST/GET /message` to its kitten.space
   server, next to `/sleep`.
2. Create `~/.config/kat/config.json` (and `chmod 600` it) with the same server URL and token your Kat sleep
   shortcut uses:
   ```json
   {"url": "https://<you>.kitten.space", "token": "<token>"}
   ```
   Or set `KAT_URL` and `KAT_TOKEN` instead.
3. Put `kat` on your PATH, for example `ln -s ~/projects/bots/kat-plugins/bridge/kat ~/.local/bin/kat`, or call it by
   its full path.

## Use

```
kat ask "What did I sleep last night, and what should I plan for tomorrow?"
kat send "FYI: the build finished."
kat read
```

`kat ask` sends, then waits up to 5 minutes for Kat's reply, checking with backoff (5, 10, 20, 40, then 60 s).
Set `KAT_FROM` to change the sender name (default `claude`). `kat read` remembers the last message it showed in
`~/.config/kat/last_seen`.

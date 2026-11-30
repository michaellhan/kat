# kat-plugins

Small add-ons that connect things to [Kat](https://kat.ai), the AI agent. Unofficial: built by a Kat user, as a
proposal for Kat's developer.

| Plugin | What it does | Status |
|---|---|---|
| [`sleep/`](sleep/) | One iOS shortcut that sends Apple Health sleep to Kat for every user: install from one link, paste your Kat link once, and it runs by itself. Includes a reference endpoint and tests. | Tested on a Mac; iPhone run pending. Needs three small additions to Kat's `/sleep` route. |
| [`bridge/`](bridge/) | A command-line tool (`kat send / read / ask`) that lets Claude Code or any script message Kat about anything. | Waiting on Kat to add the `/message` route. |

## How they talk to Kat

Both plugins talk to the same per-user Kat server on kitten.space, with the same token:

| Plugin | Route | How the token is sent |
|---|---|---|
| sleep | `GET /sleep` (how many days to send), `POST /sleep` (sleep samples) | `X-Token` header today; the proposal adds `?token=` so the shortcut needs only one link |
| bridge | `POST /message` (send), `GET /message?since=<id>` (read replies) | `X-Token` header |

Each plugin's README has its setup, and [`sleep/CONTRACT.md`](sleep/CONTRACT.md) and
[`bridge/SPEC_FOR_KAT.md`](bridge/SPEC_FOR_KAT.md) describe exactly what Kat's server needs.

Never commit a token: keep it in `~/.config/kat/config.json` or environment variables. `.gitignore` covers
`config.json`, `.env` and logs.

## License

MIT. See [LICENSE](LICENSE).

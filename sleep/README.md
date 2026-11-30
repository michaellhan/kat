# Kat Sleep

One iOS shortcut that sends Apple Health sleep to [Kat](https://kat.ai) for every user: install it from one link,
paste your Kat link once, and it runs by itself after that.

This is unofficial. I'm a Kat user, and I built it as a proposal for Kat's developer. The short pitch is at
[michael-han.com/katsleep](https://www.michael-han.com/katsleep/). This folder (part of [kat-plugins](../README.md)) has the shortcut, a reference
endpoint and tests, plus the story of how I got here.

## What I did, start to finish

1. **The goal.** I wanted Kat to know how I sleep. My sleep lands in Apple Health from AutoSleep and my Apple
   Watch. Apple Health has no web API, so without an iPhone app the only way to get it out is an iOS shortcut.
2. **A shortcut built for me alone.** My Kat gave me a sleep endpoint (`POST /sleep` with an `X-Token` header,
   rows like `START|END|VALUE`). I built a shortcut that reads the last two days of sleep samples and posts them,
   with my token inside the file, signed on a Mac. I added its automations by hand: when Sleep Focus turns off,
   and at 12:00 every day.
3. **My history wouldn't upload.** A second shortcut, meant to send my past sleep, looped over every sample:
   99 days of AutoSleep and Watch data. Shortcuts slows down as a loop grows, and iOS kills it when it goes to
   the background. It never finished.
4. **I asked my Kat for two endpoint changes, and it built both.** I sent it a short spec:
   - accept three newline-separated columns (`starts`, `ends`, `values`, where line N of each is one sample)
     and ignore duplicates, so re-sending overlapping history is harmless;
   - take a lights-out time and plan my wake-up from it.

   Kat shipped both. For wake-ups it chose full 90-minute cycles counted from lights-out, assuming about
   15 minutes to fall asleep.
5. **Lights out.** AutoSleep's Lights Out button can't trigger a shortcut, so I turn on Sleep Focus at lights
   out, and a third shortcut posts the time when Sleep Focus turns on.
6. **History in seconds.** With the column format, a shortcut builds each column as one variable, with no loop,
   and sends all of it in one request.
7. **Making it work for everyone.** My setup works, but only for me: my token is inside the files, they're
   signed for me, the automations are hand-made, and there are three shortcuts. This repo is the general
   version, and it's tested on a Mac:
   - **One public file.** No token inside. On install, Shortcuts asks one question: paste your Kat link.
   - **Automations come inside the file.** Sleep Focus turns off (woke up), turns on (lights out), and 12:00
     daily.
   - **Kat decides how much to send.** Each run first asks Kat how many days to send. A new user gets their
     whole history, and later runs send 3 days, which Kat dedupes.
   - **Lights out needs no extra shortcut.** Each upload says which Focus was on. `Sleep` means the run came
     from "Sleep Focus turned on", so that's lights out.

## What you could do, start to finish

1. **Add three things to the `/sleep` endpoint.** Each one adds to what's there, so nothing that works today
   breaks. [CONTRACT.md](CONTRACT.md) has the details. [`server.py`](server.py) is a reference implementation
   (about 200 lines of Python, standard library only), and [`test_server.py`](test_server.py) tests it.
   1. Accept the token as `?token=` on `/sleep`, so a user's whole setup is one link:
      `https://<their kat host>/sleep?token=…`
   2. Make `GET /sleep` return `{"days": N}`: a large N while you hold nothing for that user (or want a resend),
      otherwise 3.
   3. Read `focus` and `sentAt` from each POST. `"focus": "Sleep"` means lights out at `sentAt`. Keep the
      first one per night.
2. **Publish the shortcut once.** [`out/Kat Sleep.shortcut`](out/Kat%20Sleep.shortcut) is signed for anyone
   and holds no secrets, so it can be a plain download from your site. Or rebuild it on a Mac with
   `python3 build.py` (that needs the `shortcuts` command, so macOS only). The same file works for every user.
   You can also add it in Shortcuts and use Share → Copy iCloud Link. I've tested installing from the file; if
   you use an iCloud link, check that it still asks for the user's link on install.
3. **Have Kat offer it.** When a user wants Kat to see their sleep, Kat sends something like:

   > Want me to see your sleep? Two taps:
   > 1. Open this on your iPhone and tap Add Shortcut: [shortcut link]
   > 2. When it asks for your Kat link, paste this: [their link]
   >
   > Then tap the new "Kat Sleep" shortcut once and allow Health and the connection to me. Your history comes
   > over in a few seconds, and after that it runs by itself when you wake up.
4. **Test it on an iPhone.** Install from the link and paste a real Kat link. Tap the shortcut once, then allow
   Health and the connection. Check that Kat received the history and answers `{"days": 3}` afterwards. Turn on
   Sleep Focus and check that a lights-out time arrives. Then open Shortcuts → Automation and check the three
   automations are switched on (on a Mac they import switched off).
5. **Later, if you want it.** A Kat iPhone app with HealthKit can post the same columns to the same endpoint,
   so nothing here is wasted.

## Files

| File | What it is |
|---|---|
| `build.py` | Builds and signs the one public **Kat Sleep** shortcut. No token inside. |
| `out/Kat Sleep.shortcut` | The signed file, ready to share. |
| `server.py` | Reference implementation of the endpoint ([CONTRACT.md](CONTRACT.md)). |
| `test_server.py` | Tests for it: `python3 -m unittest test_server` |
| `mac_test_server.py` | Local server for testing the whole shortcut on a Mac (see below). |

## Testing on a Mac

Macs have no Health data, so `build.py --mac-proxy` swaps "Find Health Samples" for files from a zip that
`mac_test_server.py` serves. Everything else is the real shortcut: the setup question, asking for the number
of days, the filter, the columns and the POST.

```bash
python3 mac_test_server.py 8799
```

```bash
python3 build.py --mac-proxy http://127.0.0.1:8799/proxy.zip --link "http://127.0.0.1:8799/sleep?token=test" --no-triggers --name "Kat Sleep Mac check"
```

Open `out/Kat Sleep Mac check.shortcut`, add it, then run `shortcuts run "Kat Sleep Mac check"`. The server
logs every request to `mac_test.log`. The token `zero` always answers `{"days": 0}`, which shows the shortcut
really filters by the number Kat sends.

## Status

- **Tested:** the reference endpoint (12 tests: history window, dedupe, column checks, older request shapes,
  lights out from Focus, overlapping sources).
- **Tested:** column upload, ISO dates and dedupe against my Kat's live endpoint.
- **Tested on a Mac:** installing shows the setup question as one text field, and all three automations arrive.
- **Tested on a Mac:** a full run. When the server answered 3650, every sample went up; when it answered 0, none
  did. A second lights-out within 3 hours was ignored.
- **Not yet tested:** a full run on an iPhone with real Health data.

## Things to know

- The first run has to be a tap, not an automation: iOS asks for Health access and for permission to connect
  to Kat's host once.
- A very large first upload can stop with "You can allow this in Settings". The fix is Settings → Apps →
  Shortcuts → Advanced → Allow Sharing Large Amounts of Data. Asking for less history on the first run (say
  `{"days": 120}`) avoids it.
- Health can't be read while the phone is locked, so a run that fires on a locked phone sends nothing. The next
  run's 3-day overlap fills the gap.
- Lights out comes from Sleep Focus. Sleep apps' own buttons (AutoSleep's Lights Out) can't trigger Shortcuts,
  so users who want it turn on Sleep Focus at bedtime, which a sleep schedule does automatically.

## License

MIT. See [LICENSE](../LICENSE).

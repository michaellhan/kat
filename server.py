#!/usr/bin/env python3
"""Reference implementation of the Kat sleep link contract (stdlib only, ~200 lines).

    python3 server.py [--port 8787] [--host 127.0.0.1] [--store store.json]

Kat's real endpoint can port this or keep its own code; the contract is what matters (CONTRACT.md):

  The user's link identifies them:  https://<host>/sleep?token=<T>   (also /h/<T>, or an X-Token header)

  GET  <link>  -> {"days": N}      how far back the shortcut should send. N is BACKFILL_DAYS until the server
                                   holds any data for this user (or a resend was requested), then OVERLAP_DAYS.
  POST <link>  JSON, any of:
      {"starts": "...", "ends": "...", "values": "...", ["sources": "..."]}   newline-separated columns, same length
      {"focus": "Sleep", "sentAt": "<ISO>"}   sent with every run; Focus "Sleep" at send time = lights out
      {"sleep": "START|END|VALUE\\n...", "lightsOff": "<ISO>"}               the older shapes still work
    -> {"received": n, "added": k, "nextDays": N, "lightsOff": "<ISO>"|null}

  Duplicates (same start, end, value, source) are ignored, so overlapping resends are harmless.
"""
import argparse, json, threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

BACKFILL_DAYS = 3650     # first run: everything Health has
OVERLAP_DAYS = 3         # later runs: a few nights of overlap, so a missed run heals itself
MAX_BODY = 20 * 1024 * 1024
LIGHTS_OUT_DEBOUNCE = timedelta(hours=3)  # several runs during one Sleep Focus = one lights-out
NOT_ASLEEP = {"in bed", "awake", ""}


def parse_time(s):
    s = s.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    t = datetime.fromisoformat(s)
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def lines(s):
    return [x.strip() for x in (s or "").replace("\r\n", "\n").split("\n") if x.strip()]


class BadRequest(ValueError):
    pass


def samples_from_body(body):
    """-> list of (start_iso, end_iso, value, source). Raises BadRequest on malformed input."""
    out = []
    if any(k in body for k in ("starts", "ends", "values")):
        starts, ends, values = lines(body.get("starts")), lines(body.get("ends")), lines(body.get("values"))
        sources = lines(body.get("sources")) if body.get("sources") else [""] * len(starts)
        if not (len(starts) == len(ends) == len(values) == len(sources)):
            raise BadRequest(f"column lengths differ: starts={len(starts)} ends={len(ends)} "
                             f"values={len(values)} sources={len(sources)}")
        out += list(zip(starts, ends, values, sources))
    if body.get("sleep"):
        for row in lines(body["sleep"]):
            parts = row.split("|")
            if len(parts) < 3:
                raise BadRequest(f"bad sleep row: {row[:80]}")
            out.append((parts[0], parts[1], parts[2], parts[3] if len(parts) > 3 else ""))
    clean = []
    for s, e, v, src in out:
        try:
            ts, te = parse_time(s), parse_time(e)
        except ValueError:
            raise BadRequest(f"bad date in sample: {s!r} / {e!r}")
        if te < ts:
            raise BadRequest(f"sample ends before it starts: {s} / {e}")
        clean.append((ts.isoformat(), te.isoformat(), v.strip(), src.strip()))
    return clean


class Store:
    """One record per user: samples (deduped), lights-out times, resend flag. Saved to a JSON file."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.lock = threading.Lock()
        self.users = json.loads(self.path.read_text()) if self.path and self.path.exists() else {}

    def user(self, token):
        return self.users.setdefault(token, {"samples": [], "lightsOff": [], "resend": False, "lastReceivedAt": None})

    def save(self):
        if self.path:
            self.path.write_text(json.dumps(self.users))

    def window_days(self, token):
        u = self.users.get(token)
        return BACKFILL_DAYS if (not u or not u["samples"] or u["resend"]) else OVERLAP_DAYS

    def ingest(self, token, body, now=None):
        now = now or datetime.now(timezone.utc)
        new = samples_from_body(body)
        with self.lock:
            u = self.user(token)
            seen = {tuple(x) for x in u["samples"]}
            added = [s for s in dict.fromkeys(new) if s not in seen]
            u["samples"].extend(list(s) for s in added)
            u["samples"].sort()
            if new:
                u["resend"] = False
            lights = None
            focus = str(body.get("focus") or "")
            if body.get("lightsOff"):
                lights = parse_time(str(body["lightsOff"]))
            elif "sleep" in focus.lower():
                lights = parse_time(str(body["sentAt"])) if body.get("sentAt") else now
            if lights:
                last = parse_time(u["lightsOff"][-1]) if u["lightsOff"] else None
                if last and timedelta(0) <= lights - last < LIGHTS_OUT_DEBOUNCE:
                    lights = last  # same night, keep the first one
                else:
                    u["lightsOff"].append(lights.isoformat())
            u["lastReceivedAt"] = now.isoformat()
            self.save()
            return {"received": len(new), "added": len(added), "nextDays": self.window_days(token),
                    "lightsOff": lights.isoformat() if lights else None}

    def summary(self, token, nights=14):
        """Minutes asleep per wake date: union of asleep intervals across sources, minus awake intervals."""
        u = self.users.get(token) or self.user(token)
        by_night = {}
        for s, e, v, _src in u["samples"]:
            ts, te = parse_time(s), parse_time(e)
            key = te.date().isoformat()  # wake date, in the sample's own offset
            kind = "awake" if v.lower() == "awake" else ("asleep" if v.lower() not in NOT_ASLEEP else None)
            if kind:
                by_night.setdefault(key, {"asleep": [], "awake": []})[kind].append((ts, te))
        out = []
        for night in sorted(by_night)[-nights:]:
            asleep = merge(by_night[night]["asleep"])
            awake = merge(by_night[night]["awake"])
            total = sum((b - a).total_seconds() for a, b in subtract(asleep, awake))
            out.append({"wakeDate": night, "asleepMinutes": round(total / 60)})
        return {"samples": len(u["samples"]), "lastReceivedAt": u["lastReceivedAt"],
                "lightsOff": u["lightsOff"][-nights:], "nights": out, "nextDays": self.window_days(token)}


def merge(iv):
    out = []
    for a, b in sorted(iv):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def subtract(base, cut):
    res = []
    for a, b in base:
        pieces = [(a, b)]
        for c, d in cut:
            nxt = []
            for x, y in pieces:
                if d <= x or c >= y:
                    nxt.append((x, y))
                else:
                    if c > x:
                        nxt.append((x, c))
                    if d < y:
                        nxt.append((d, y))
            pieces = nxt
        res += pieces
    return res


def make_handler(store, log=print, extra_routes=None):
    class H(BaseHTTPRequestHandler):
        def _token(self, url):
            q = parse_qs(url.query)
            if url.path.startswith("/h/"):
                return url.path[3:].split("/")[0]
            return (q.get("token") or [None])[0] or self.headers.get("X-Token")

        def _send(self, code, obj, ctype="application/json", headers=None):
            data = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            url = urlparse(self.path)
            if extra_routes and url.path in extra_routes:
                return self._send(200, *extra_routes[url.path]())
            token = self._token(url)
            if not token:
                return self._send(401, {"error": "missing token"})
            if url.path.endswith("/summary"):
                return self._send(200, store.summary(token))
            days = store.window_days(token)
            log({"method": "GET", "path": url.path, "days": days})
            return self._send(200, {"days": days})

        def do_POST(self):
            url = urlparse(self.path)
            token = self._token(url)
            if not token:
                return self._send(401, {"error": "missing token"})
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return self._send(413, {"error": "body over 20MB"})
            raw = self.rfile.read(n)
            try:
                body = json.loads(raw or b"{}")
                if not isinstance(body, dict):
                    raise BadRequest("body must be a JSON object")
                res = store.ingest(token, body)
            except (ValueError, BadRequest) as e:
                log({"method": "POST", "path": url.path, "error": str(e), "body": raw[:2000].decode("utf-8", "replace")})
                return self._send(400, {"error": str(e)})
            log({"method": "POST", "path": url.path, "result": res, "body": body})
            return self._send(200, res)

        def log_message(self, *a):
            pass

    return H


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--store", default=None)
    a = ap.parse_args()
    store = Store(a.store)
    srv = ThreadingHTTPServer((a.host, a.port), make_handler(store, log=lambda o: print(json.dumps(o), flush=True)))
    print(f"listening on http://{a.host}:{a.port}  (link: http://{a.host}:{a.port}/sleep?token=YOURTOKEN)", flush=True)
    srv.serve_forever()

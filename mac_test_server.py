#!/usr/bin/env python3
"""Local server for the Mac end-to-end test: the reference server plus /proxy.zip.

/proxy.zip holds five files last modified 1, 5, 20, 100 and 400 days ago. The Mac test build of the shortcut
filters them with "Last Modified Date is in the last <days> days", where <days> comes from GET <link>, so the
POSTed columns show whether the server-driven window really reached the filter:
  first run (days=3650) -> 5 rows;   second run (days=3) -> 1 row.
"""
import io, json, sys, time, zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

import server as S

AGES = [1, 5, 20, 100, 400]


def proxy_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for age in AGES:
            t = time.localtime(time.time() - age * 86400)
            info = zipfile.ZipInfo(f"sample-{age:03d}d.txt", date_time=t[:6])
            z.writestr(info, f"{age} days old\n")
    # The filename matters: without it Shortcuts names the download "proxy" and Unzip returns nothing.
    return buf.getvalue(), "application/zip", {"Content-Disposition": 'attachment; filename="proxy.zip"'}


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8787
    log_path = Path(__file__).with_name("mac_test.log")
    log_path.write_text("")

    def log(o):
        line = json.dumps(o)
        print(line, flush=True)
        with open(log_path, "a") as f:
            f.write(line + "\n")

    class TestStore(S.Store):
        def window_days(self, token):  # token "zero" always asks for 0 days: shows the filter really uses the number
            return 0 if token == "zero" else super().window_days(token)

    store = TestStore()
    srv = ThreadingHTTPServer(("127.0.0.1", port), S.make_handler(store, log=log, extra_routes={"/proxy.zip": lambda: (log({"method": "GET", "path": "/proxy.zip"}), proxy_zip())[1]}))
    print(f"mac test server on http://127.0.0.1:{port}", flush=True)
    srv.serve_forever()

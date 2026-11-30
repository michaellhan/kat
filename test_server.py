import json, threading, unittest, urllib.request
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer

import server as S

NIGHT = {  # one night written by two apps at once (AutoSleep + Watch), overlapping
    "starts": "2026-11-29T23:30:00-05:00\n2026-11-29T23:45:00-05:00\n2026-11-30T03:00:00-05:00\n2026-11-29T23:20:00-05:00",
    "ends":   "2026-11-30T07:00:00-05:00\n2026-11-30T06:50:00-05:00\n2026-11-30T03:20:00-05:00\n2026-11-30T07:05:00-05:00",
    "values": "Asleep\nCore\nAwake\nIn Bed",
}


class Contract(unittest.TestCase):
    def setUp(self):
        self.st = S.Store()

    def test_new_user_gets_full_history_window_then_overlap(self):
        self.assertEqual(self.st.window_days("u"), S.BACKFILL_DAYS)
        r = self.st.ingest("u", NIGHT)
        self.assertEqual((r["received"], r["added"], r["nextDays"]), (4, 4, S.OVERLAP_DAYS))
        self.assertEqual(self.st.window_days("u"), S.OVERLAP_DAYS)

    def test_resend_is_deduped(self):
        self.st.ingest("u", NIGHT)
        r = self.st.ingest("u", NIGHT)
        self.assertEqual((r["received"], r["added"]), (4, 0))

    def test_users_are_separate(self):
        self.st.ingest("a", NIGHT)
        self.assertEqual(self.st.window_days("b"), S.BACKFILL_DAYS)

    def test_column_length_mismatch_is_rejected(self):
        bad = dict(NIGHT, values="Asleep\nCore")
        with self.assertRaises(S.BadRequest):
            self.st.ingest("u", bad)

    def test_empty_columns_are_fine(self):
        r = self.st.ingest("u", {"starts": "", "ends": "", "values": "", "focus": "", "sentAt": "2026-11-30T12:00:00-05:00"})
        self.assertEqual((r["received"], r["added"], r["lightsOff"]), (0, 0, None))

    def test_legacy_shapes_still_work(self):
        r = self.st.ingest("u", {"sleep": "2026-11-29T23:30:00-05:00|2026-11-30T07:00:00-05:00|Asleep"})
        self.assertEqual(r["added"], 1)
        r = self.st.ingest("u", {"sleep": "2026-11-30T23:00:00-05:00|2026-11-30T23:01:00-05:00|In Bed",
                                 "lightsOff": "2026-11-30T23:00:00-05:00"})
        self.assertEqual(r["lightsOff"], "2026-11-30T23:00:00-05:00")

    def test_sleep_focus_at_send_time_means_lights_out(self):
        r = self.st.ingest("u", {"starts": "", "ends": "", "values": "", "focus": "Sleep",
                                 "sentAt": "2026-11-30T23:41:00-05:00"})
        self.assertEqual(r["lightsOff"], "2026-11-30T23:41:00-05:00")
        # a second run 40 min later in the same Sleep Focus keeps the first time
        r = self.st.ingest("u", {"focus": "Sleep", "sentAt": "2026-12-01T00:21:00-05:00"})
        self.assertEqual(r["lightsOff"], "2026-11-30T23:41:00-05:00")
        self.assertEqual(len(self.st.users["u"]["lightsOff"]), 1)
        # a run with Sleep Focus off (wake) records nothing
        r = self.st.ingest("u", {"focus": "", "sentAt": "2026-12-01T07:10:00-05:00"})
        self.assertIsNone(r["lightsOff"])

    def test_summary_unions_sources_and_subtracts_awake(self):
        self.st.ingest("u", NIGHT)
        night = self.st.summary("u")["nights"][-1]
        # asleep union 23:30-07:00 = 450 min, minus awake 03:00-03:20 = 430; In Bed never counts
        self.assertEqual(night, {"wakeDate": "2026-11-30", "asleepMinutes": 430})

    def test_z_suffix_and_naive_times(self):
        r = self.st.ingest("u", {"starts": "2026-11-30T04:00:00Z", "ends": "2026-11-30T05:00:00", "values": "Deep"})
        self.assertEqual(r["added"], 1)


class Http(unittest.TestCase):
    def setUp(self):
        self.st = S.Store()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), S.make_handler(self.st, log=lambda o: None))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_port}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def req(self, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(r) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def test_link_with_token_in_query(self):
        self.assertEqual(self.req("/sleep?token=abc"), (200, {"days": S.BACKFILL_DAYS}))
        code, res = self.req("/sleep?token=abc", NIGHT)
        self.assertEqual((code, res["added"]), (200, 4))
        self.assertEqual(self.req("/sleep?token=abc"), (200, {"days": S.OVERLAP_DAYS}))

    def test_token_in_path_or_header(self):
        self.assertEqual(self.req("/h/xyz", NIGHT)[0], 200)
        self.assertEqual(self.req("/sleep", NIGHT, {"X-Token": "xyz"})[1]["added"], 0)  # same user, deduped

    def test_missing_token_and_bad_body(self):
        self.assertEqual(self.req("/sleep")[0], 401)
        self.assertEqual(self.req("/sleep?token=a", dict(NIGHT, ends="x"))[0], 400)


if __name__ == "__main__":
    unittest.main()

"""Tests for the Alex companion. Standard library only.

    python prototypes/alex-companion/test_alex.py

Starts its own mock API on a free port (never 8787) and the page on another free port, plays Alex's
weeks with approvals, and checks each step. Stops only the processes it started.
"""
from __future__ import annotations

import datetime as dt
import json
import socket
import subprocess
import sys
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import app as A  # noqa: E402
import companion as C  # noqa: E402

PAUSE_AT = dt.datetime.fromisoformat("2026-12-08T07:50:00-06:00")
DROP_AT = dt.datetime.fromisoformat("2026-11-24T21:10:00-06:00")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class AlexCompanionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        port = free_port()
        cls.proc = subprocess.Popen([sys.executable, str(REPO / "mock-api" / "server.py"), "--port", str(port)],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.mock = C.Mock(f"http://127.0.0.1:{port}")
        for _ in range(100):
            try:
                cls.mock.get("/clock")
                break
            except Exception:
                time.sleep(0.1)
        else:
            raise RuntimeError("mock API did not start")
        from demo_test import start_data_api
        start_data_api(cls, cls.mock, C.data_api)
        cls.walk = cls.play()

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)

    @classmethod
    def play(cls):
        """Reset, then visit each moment, approving every draft as a person would. Returns {moment: info}."""
        m = cls.mock
        C.reset(m)
        out = {}

        def visit(name, target):
            r = C.jump(m, target)
            assert r["ok"], r
            s = C.snapshot(m)
            info = {"snap": s, "draft": s["draft"], "approved": None}
            if s["draft"]:
                info["approved"] = C.approve(m, s["draft"])
                info["after"] = C.snapshot(m)
            out[name] = info

        visit("start", "start")
        visit("checkin_nov9", C.next_followup_time(out["start"]["after"]))
        visit("first_task_done", "first_task_done")
        visit("availability_drop", "availability_drop")
        visit("appeals_paused", "appeals_paused")
        visit("jan7_noon", "2027-01-07T12:00:00-06:00")
        visit("jan8", "2027-01-08T09:00:00-06:00")
        out["outbox"] = m.get("/outbox")
        out["assignments"] = m.get(f"/org/assignments?person_ref={C.ALEX_SIGNUP}")
        return out

    # ------------------------------------------------------------------ each step

    def test_01_start_first_offer_says_why_it_fits(self):
        w = self.walk["start"]
        s, d = w["snap"], w["draft"]
        self.assertEqual(s["clock"]["now"], "2026-11-02T09:00:00-06:00")
        self.assertEqual(s["plan"]["minutes_per_week"], 40)
        self.assertEqual(s["plan"]["when"], "weekday evenings")
        self.assertIn("editing", s["plan"]["skills"])
        self.assertIsNotNone(d["offer"])
        o = d["offer"]["opp"]
        self.assertLessEqual(o["minutes_needed"], 40)
        self.assertIn("editing", o["skills"])
        self.assertTrue(o["remote_ok"])
        for word in ("editing", "40 minutes", "weekday evenings"):
            self.assertIn(word, d["offer"]["reason"])
        self.assertIn("because you offered editing", d["body"])
        self.assertEqual(d["purpose"], "volunteer_asks")
        self.assertEqual(w["approved"]["assignment"]["opp_id"], o["opp_id"])
        self.assertEqual(w["approved"]["outbox"]["status"], "recorded_not_sent")

    def test_02_follow_up_set_at_offer_and_due_at_agreed_time(self):
        after = self.walk["start"]["after"]
        f = [x for x in after["followups"] if x["what"].startswith("Check in on OPP-101")]
        self.assertEqual(len(f), 1)
        self.assertEqual(f[0]["date"], dt.date(2026, 11, 9))
        self.assertEqual(f[0]["state"], "scheduled")
        self.assertIn("We'll check in on Monday, November 9", self.walk["start"]["draft"]["body"])
        w = self.walk["checkin_nov9"]
        self.assertEqual(w["snap"]["clock"]["now"], "2026-11-09T09:00:00-06:00")
        due = [x for x in w["snap"]["followups"] if x.get("opp_id") == "OPP-101"]
        self.assertEqual(due[0]["state"], "due check-in")
        self.assertIn("Checking in on", w["draft"]["body"])
        self.assertIn("CHK-OPP-101", w["draft"]["related_id"])

    def test_03_task_done_thanks_with_recognition_and_next_step(self):
        w = self.walk["first_task_done"]
        d = w["draft"]
        self.assertIn("TC-005", d["related_id"])
        self.assertIn("35 minutes", d["body"])
        self.assertIn("caught a wrong date", d["body"])
        closed = [f for f in w["snap"]["followups"] if f.get("opp_id") == "OPP-101"]
        self.assertTrue(closed[0]["state"].startswith("closed: done"))
        # a next step that fits: an editing offer within 40 minutes, or a dated promise of the next one
        if d["offer"]:
            self.assertLessEqual(d["offer"]["opp"]["minutes_needed"], 40)
        else:
            self.assertIn("We'll write by", d["body"])
            self.assertTrue(any(f["token"].startswith("NEXT-") for f in w["after"]["followups"]))

    def test_04_availability_drop_shrinks_plan_and_offer(self):
        w = self.walk["availability_drop"]
        s, d = w["snap"], w["draft"]
        self.assertEqual(s["plan"]["minutes_per_week"], 15)
        self.assertEqual(s["plan"]["minutes_source"], "AX-08")
        self.assertTrue(s["plan"]["record_matches"])
        self.assertIn("AX-08", d["related_id"])
        self.assertIn("about 15 minutes a week", d["body"])
        self.assertIsNotNone(d["offer"])
        self.assertLessEqual(d["offer"]["opp"]["minutes_needed"], 15)
        self.assertIn("AX-08", d["offer"]["reason"])
        self.assertIn("15 minutes or less", d["offer"]["reason"])
        self.assertIn("said about 15 minutes a week is right for now", d["body"])

    def test_05_appeals_paused_no_fundraising_one_message(self):
        w = self.walk["appeals_paused"]
        s, d = w["snap"], w["draft"]
        c = s["plan"]["contact"]
        self.assertEqual(c["fundraising_appeals"]["status"], "paused")
        self.assertFalse(c["fundraising_appeals"]["allowed"])
        self.assertTrue(c["program_updates"]["allowed"])
        self.assertEqual(c["fundraising_appeals"]["said"], ("paused", "AX-14"))
        self.assertNotEqual(d["purpose"], "fundraising_appeals")
        self.assertIn("AX-14", d["related_id"])
        self.assertIn("paused fundraising emails", d["body"])
        self.assertIn("still get program updates", d["body"])
        self.assertEqual(set(d["roles"]), {"donor", "volunteer"})  # both roles, one draft
        self.assertEqual(len([i for i in w["after"]["outbox"] if i["at"] == s["clock"]["now"]]), 1)

    def test_06_january_plan_holds_at_15(self):
        noon = self.walk["jan7_noon"]["snap"]
        self.assertEqual(noon["plan"]["minutes_per_week"], 15)
        w = self.walk["jan8"]
        s, d = w["snap"], w["draft"]
        ax19 = next(x for x in s["extracted"] if x["id"] == "AX-19")
        self.assertEqual([f["value"] for f in ax19["facts"] if f["key"] == "minutes_per_week"], [15])
        self.assertEqual(s["plan"]["minutes_per_week"], 15)
        self.assertEqual(s["plan"]["minutes_source"], "AX-19")
        self.assertIn("keep your plan at about 15 minutes a week", d["body"])
        if d["offer"]:
            self.assertLessEqual(d["offer"]["opp"]["minutes_needed"], 15)

    # ------------------------------------------------------------------ invariants over the whole walk

    def test_07_no_offer_over_15_after_nov_24(self):
        for a in self.walk["assignments"]:
            if C.parse_t(a["created_at"]) > DROP_AT:
                self.assertLessEqual(a["minutes_needed"], 15, a)
        for name, w in self.walk.items():
            if isinstance(w, dict) and w.get("draft") and w["draft"]["offer"] and C.parse_t(w["snap"]["clock"]["now"]) > DROP_AT:
                self.assertLessEqual(w["draft"]["offer"]["opp"]["minutes_needed"], 15, name)

    def test_08_no_fundraising_draft_after_dec_8(self):
        items = self.walk["outbox"]["items"]
        self.assertTrue(items)
        for i in items:
            if C.parse_t(i["at"]) >= PAUSE_AT:
                self.assertNotEqual(i["purpose"], "fundraising_appeals", i["id"])
        self.assertFalse([i for i in items if i["purpose"] == "fundraising_appeals"])

    def test_09_every_draft_from_qwell_with_opt_out_and_not_sent(self):
        for i in self.walk["outbox"]["items"]:
            self.assertEqual(i["status"], "recorded_not_sent")
            self.assertIn("QWELL", i["body"])
            self.assertTrue(A.OPT_OUT_RE.search(i["body"]), i["id"])
            self.assertFalse([x for x in i["warnings"] if x.startswith(("no_opt_out", "possible_duplicate"))], i)

    def test_10_one_draft_per_moment(self):
        by_at = {}
        for i in self.walk["outbox"]["items"]:
            by_at.setdefault(i["at"], []).append(i["id"])
        self.assertTrue(all(len(v) == 1 for v in by_at.values()), by_at)

    def test_11_survey_never_linked(self):
        for i in self.walk["outbox"]["items"]:
            self.assertNotIn("survey", i["body"].lower())
        s = self.walk["jan8"]["snap"]
        ax15 = next(x for x in s["extracted"] if x["id"] == "AX-15")
        self.assertTrue(ax15["kept_out"])
        self.assertEqual(ax15["facts"], [])
        self.assertNotIn("survey", A.render(s).lower())

    # ------------------------------------------------------------------ separate runs (reset the mock)

    def test_20_skipping_approvals_still_one_merged_draft(self):
        C.reset(self.mock)
        self.assertTrue(C.jump(self.mock, "appeals_paused")["ok"])
        d = C.snapshot(self.mock)["draft"]
        self.assertNotEqual(d["purpose"], "fundraising_appeals")
        for x in ("AX-01", "AX-06", "AX-08", "AX-12", "AX-14", "TC-005"):
            self.assertIn(x, d["related_id"])
        if d["offer"]:
            self.assertLessEqual(d["offer"]["opp"]["minutes_needed"], 15)
        self.assertEqual(set(d["roles"]), {"donor", "volunteer"})

    def test_21_app_refuses_fundraising_before_the_outbox(self):
        C.reset(self.mock)
        C.jump(self.mock, "appeals_paused")
        d = dict(C.snapshot(self.mock)["draft"], purpose="fundraising_appeals", offer=None)
        before = len(self.mock.get("/outbox")["suppressed"])
        r = C.approve(self.mock, d)
        self.assertFalse(r["ok"])
        self.assertIn("paused", r["error"])
        self.assertEqual(len(self.mock.get("/outbox")["suppressed"]), before)  # never reached the outbox
        self.assertEqual(self.mock.get("/outbox")["count"], 0)

    def test_22_page_jump_approve_reset(self):
        port = free_port()
        srv = A.make_server(self.mock.base, port=port)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        base = f"http://127.0.0.1:{port}"

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        opener = urllib.request.build_opener(NoRedirect)

        def post(path, data):
            req = urllib.request.Request(base + path, data=urllib.parse.urlencode(data).encode(), method="POST")
            try:
                opener.open(req)
            except urllib.error.HTTPError as ex:
                return urllib.parse.unquote(ex.headers.get("Location", ""))
            return ""

        def page():
            return urllib.request.urlopen(base + "/").read().decode()
        try:
            post("/reset", {})
            html = page()
            self.assertIn("Alex's current plan", html)
            self.assertIn("About 40 minutes a week", html)
            self.assertIn("Approve and record", html)
            clock = C.snapshot(self.mock)["clock"]["now"]
            d = C.snapshot(self.mock)["draft"]
            loc = post("/approve", {"clock": clock, "subject": d["subject"], "body": d["body"]})
            self.assertIn("recorded_not_sent", loc)
            loc = post("/approve", {"clock": clock, "subject": "x", "body": "Hi Alex, no opt-out here."})
            self.assertTrue("No draft" in loc or "opt out" in loc, loc)
            post("/jump", {"to": "availability_drop"})
            html = page()
            self.assertIn("About 15 minutes a week", html)
            self.assertNotIn("survey", html.lower())
            post("/jump", {"to": "start"})  # earlier than now: reset, then advance
            self.assertEqual(C.snapshot(self.mock)["clock"]["now"], "2026-11-02T09:00:00-06:00")
            self.assertEqual(self.mock.get("/outbox")["count"], 0)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)

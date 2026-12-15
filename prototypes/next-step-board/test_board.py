"""Tests for the next-step board. Each test class starts its own mock API on a free port.

    python test_board.py        # or: python -m unittest test_board -v
"""
import re
import socket
import subprocess
import sys
import time
import unittest
import urllib.request

import app

CLOCK = "2026-12-13T18:00:00-06:00"


def start_mock():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([sys.executable, str(app.REPO / "mock-api" / "server.py"), "--port", str(port)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    mock = app.Mock(f"http://127.0.0.1:{port}")
    for _ in range(100):
        try:
            urllib.request.urlopen(mock.base + "/health", timeout=1)
            break
        except OSError:
            time.sleep(0.1)
    code, out = mock.call("POST", "/clock/advance", {"to": CLOCK})
    assert code == 200, out
    return proc, mock


class BoardRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proc, cls.mock = start_mock()
        from demo_test import start_data_api
        start_data_api(cls, cls.mock, app.data_api)
        cls.board = app.build(cls.mock)
        cls.rows = {r["ref"]: r for r in cls.board["rows"]}

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(5)

    def test_business_goes_to_cro_without_draft(self):
        r = self.rows["SU-0044"]
        self.assertEqual(r["next_step"], app.HAND)
        self.assertEqual(r["handoff_to"], "CRO")
        self.assertIsNone(r["draft"])
        self.assertIn("business_in_volunteer_queue", r["mismatches"])

    def test_access_request_goes_to_person_with_remote_tasks(self):
        r = self.rows["SU-0031"]
        self.assertEqual(r["next_step"], app.HAND)
        self.assertIsNone(r["draft"])
        self.assertIn("access_need_no_offer", r["mismatches"])
        self.assertTrue(r["fitting_remote"])
        opps = {o["opp_id"]: o for o in self.mock.get("/org/opportunities")}
        for x in r["fitting_remote"]:
            self.assertIs(opps[x["opp_id"]]["remote_ok"], True)
            self.assertEqual(opps[x["opp_id"]]["status"], "open")

    def test_paused_signup_stays_quiet(self):
        r = self.rows["SU-0023"]
        self.assertEqual(r["next_step"], app.QUIET)
        self.assertIsNone(r["draft"])

    def test_consent_paused_signup_blocked_although_outbox_would_only_warn(self):
        s = self.mock.get("/org/signups/SU-0023")
        ok, src = app.consent(self.mock, s["email"], s)
        self.assertFalse(ok, src)

    def test_consent_needs_volunteer_asks_ticked(self):
        s = dict(self.mock.get("/org/signups/SU-0063"), ok_to_contact_for="program_updates")
        self.assertFalse(app.consent(self.mock, s["email"], s)[0])
        s["ok_to_contact_for"] = "volunteer_asks;program_updates"
        self.assertTrue(app.consent(self.mock, s["email"], s)[0])

    def test_withdrawn_stay_quiet(self):
        for ref in ("SU-0012", "SU-0036"):
            self.assertEqual(self.rows[ref]["next_step"], app.QUIET, ref)
            self.assertIsNone(self.rows[ref]["draft"])

    def test_duplicate_signup_is_one_row_one_apology(self):
        self.assertNotIn("SU-0009", self.rows)
        r = self.rows["SU-0038"]
        self.assertEqual(r["refs"], ["SU-0009", "SU-0038"])
        self.assertIn("duplicate_signup", r["mismatches"])
        self.assertEqual(sum("SU-0009" in x["refs"] for x in self.board["rows"]), 1)
        self.assertRegex(r["draft"], r"(?i)sorry")
        self.assertEqual(r["stuck_days"], 90)  # waited since the first signup on September 14

    def test_spanish_signup_gets_spanish_draft_and_task(self):
        r = self.rows["SU-0047"]
        self.assertEqual(r["next_step"], app.OFFER)
        self.assertIn("Spanish", r["opp"]["skills"])
        self.assertIn("Hola", r["draft"])
        self.assertIn("español", r["draft"])
        self.assertIn("reply_language_differs", r["mismatches"])

    def test_remote_only_gets_short_remote_task(self):
        r = self.rows["SU-0042"]
        self.assertEqual(r["next_step"], app.OFFER)
        self.assertIs(r["opp"]["remote_ok"], True)
        self.assertTrue(15 <= r["opp"]["minutes_needed"] <= 30, r["opp"])
        self.assertIn("in_person_to_remote_only", r["mismatches"])
        self.assertIn("time_over_stated", r["mismatches"])

    def test_alex_time_drop_from_email(self):
        r = self.rows["SU-ALEX"]
        self.assertEqual(r["minutes"], 15)
        self.assertLessEqual(r["opp"]["minutes_needed"], 15)

    def test_every_draft_from_qwell_with_opt_out_no_points(self):
        drafts = [r for r in self.board["rows"] if r["draft"]]
        self.assertTrue(drafts)
        for r in drafts:
            self.assertIn("QWELL", r["draft"], r["ref"])
            self.assertRegex(r["draft"], r"(?i)unsubscribe|opt out|\bstop\b")
            self.assertNotRegex(r["draft"], r"(?i)\bpoints\b|\branks?\b|ranking|leaderboard|top volunteer|badge")
            self.assertNotRegex(r["draft"], r"(?i)donat|fundrais|give more")

    def test_recognition_only_from_own_record(self):
        notes = {c["person_ref"]: c["note"] for c in app._read_csv(app.DATA / "org-ops/volunteer-journey/task_completions.csv")}
        for r in self.board["rows"]:
            if not r["draft"]:
                continue
            for ref, note in notes.items():
                if note in r["draft"]:
                    self.assertIn(ref, r["refs"], f"{r['ref']} quotes {ref}'s record")
        self.assertIn("caught a wrong date", self.rows["SU-ALEX"]["draft"])

    def test_handoffs_and_quiet_rows_have_no_draft(self):
        for r in self.board["rows"]:
            if r["next_step"] in (app.HAND, app.QUIET):
                self.assertIsNone(r["draft"], r["ref"])

    def test_status_counts_match_activation(self):
        counts = {}
        for r in self.board["rows"]:
            counts[r["status"]] = counts.get(r["status"], 0) + len(r["refs"])
        api = self.mock.get("/org/activation")["counts"]
        self.assertEqual({k: v for k, v in api.items() if v}, counts)

    def test_recurring_table_has_fix_per_reason(self):
        by = {x["reason"]: x for x in self.board["recurring"]}
        self.assertEqual(by["agreement_unsigned"]["count"] + by["agreement_never_sent"]["count"], 20)
        for x in self.board["recurring"]:
            self.assertTrue(x["fix"])

    def test_crisis_words_go_to_a_person(self):
        self.assertTrue(app.CRISIS_RE.search("Honestly I can't go on like this"))

    def test_claude_prompt_is_redacted(self):
        for r in self.board["rows"]:
            if r["draft"]:
                p = app.claude_prompt(r)
                self.assertNotIn(r["first_name"], p)
                self.assertNotIn(r["to"], p)


class Redaction(unittest.TestCase):
    def test_no_name_email_phone_zip_survives(self):
        for s in app._read_csv(app.DATA / "org-ops/volunteer-journey/signups.csv"):
            raw = " ".join([s["first_name"], s["last_name"], s["email"], s["phone"], s["zip"], s["skills_free_text"],
                            s["availability_free_text"], s["interests_free_text"], s["notes"],
                            f"Call me at ({s['phone'][:3]}) {s['phone'][4:]}" if s["phone"] else ""])
            out = app.redact(raw)
            for field in ("email", "phone", "zip"):
                if s[field]:
                    self.assertNotIn(s[field].lower(), out.lower(), (s["signup_id"], field))
            for name in (s["first_name"], s["last_name"]):
                self.assertIsNone(re.search(r"\b" + re.escape(name) + r"\b", out, re.I), (s["signup_id"], name))
            self.assertIsNone(re.search(r"\d{3}\D{0,2}\d{4}", out), s["signup_id"])


class Approve(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proc, cls.mock = start_mock()
        from demo_test import start_data_api
        start_data_api(cls, cls.mock, app.data_api)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(5)

    def test_approve_records_assignment_and_outbox(self):
        rows = {r["ref"]: r for r in app.build(self.mock)["rows"]}
        r = rows["SU-0042"]
        edited = r["draft"].replace("No pressure either way.", "No pressure at all.")
        res = app.approve(self.mock, [{"ref": "SU-0042", "subject": r["subject"], "body": edited},
                                      {"ref": "SU-0023", "subject": "x", "body": "From QWELL. Reply STOP to opt out."},
                                      {"ref": "SU-0044", "subject": "x", "body": "From QWELL. Reply STOP to opt out."},
                                      {"ref": "SU-0038", "subject": "x", "body": "no sender, no opt-out line"}])
        by = {x["ref"]: x for x in res}
        self.assertEqual(by["SU-0042"]["result"], "recorded, not sent")
        self.assertTrue(by["SU-0023"]["result"].startswith("refused"))
        self.assertTrue(by["SU-0044"]["result"].startswith("refused"))
        self.assertTrue(by["SU-0038"]["result"].startswith("refused"))
        a = self.mock.get("/org/assignments?person_ref=SU-0042")
        self.assertEqual([x["opp_id"] for x in a], [r["opp"]["opp_id"]])
        ob = self.mock.get("/outbox")["items"]
        self.assertEqual(len(ob), 1)
        self.assertEqual(ob[0]["purpose"], "volunteer_asks")
        self.assertIn("No pressure at all.", ob[0]["body"])
        # After approval the board waits for a reply instead of asking again.
        again = {x["ref"]: x for x in app.build(self.mock)["rows"]}["SU-0042"]
        self.assertEqual(again["next_step"], app.QUIET)


if __name__ == "__main__":
    unittest.main(verbosity=2)

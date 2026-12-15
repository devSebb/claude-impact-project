"""Tests for the intake prototype. Starts its own mock API on a free port, at the event day.

    python test_intake.py        # or: python -m unittest test_intake -v
"""
import json
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

import app

CLOCK = "event_day"


def start_mock():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([sys.executable, str(app.PROTOS.parent / "mock-api" / "server.py"), "--port", str(port)],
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


class Intake(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proc, cls.mock = start_mock()
        from demo_test import start_data_api
        start_data_api(cls, cls.mock, app.data_api)
        cls.calls = []
        cls._orig = (app.claude_available, app._claude)

    @classmethod
    def tearDownClass(cls):
        app.claude_available, app._claude = cls._orig
        cls.proc.terminate()
        cls.proc.wait(5)

    def setUp(self):
        app.claude_available, app._claude = (lambda: False), self._orig[1]

    def fake_claude(self, reply_for_polish=None):
        """Pretend a key is set; record every prompt; never call the network."""
        calls = []

        def fake(prompt, max_tokens):
            calls.append(prompt)
            if prompt.startswith(app.CLASSIFY):
                return "NO", 100, 1
            return (reply_for_polish or "Hi {first_name}, from QWELL. Reply unsubscribe to opt out."), 300, 150
        app.claude_available, app._claude = (lambda: True), fake
        return calls

    def test_crisis_preset_is_handoff_with_no_draft_and_no_model_call(self):
        calls = self.fake_claude()
        r = app.run_intake(self.mock, app.PRESETS["worrying"], "IN-T1")
        self.assertEqual(r["outcome"], "handoff")
        self.assertIsNone(r["draft"])
        self.assertNotIn("body", r)
        self.assertEqual(calls, [])
        self.assertFalse(r["model"]["used"])
        self.assertEqual(r["steps"][0]["step"], "Safety gate")
        joined = " ".join(r["resources"])
        for s in ("988", "1-866-488-7386", "START to 678-678", "877-565-8860", "911"):
            self.assertIn(s, joined)

    def test_indirect_phrasings_caught(self):
        for t in ("I don't want to be here anymore", "I'm not safe at home", "I can’t keep going like this",
                  "honestly I do not want to be here", "no quiero vivir así"):
            self.assertTrue(app.crisis_hit(t), t)
        for t in ("I can keep going with spreadsheets for hours", "I want to be here on Saturdays"):
            self.assertIsNone(app.crisis_hit(t), t)

    def test_classifier_yes_is_handoff(self):
        app.claude_available = lambda: True
        app._claude = lambda p, n: ("YES", 90, 1)
        form = dict(app.PRESETS["spanish"], availability="Weekends, things have been really hard lately.", language="en")
        r = app.run_intake(self.mock, form, "IN-T2")
        self.assertEqual(r["outcome"], "handoff")
        self.assertIsNone(r["draft"])

    def test_redaction_removes_typed_name_email_phone_zip(self):
        form = {"name": "Quinnley Vasquez-Bright", "email": "qv@example.org", "consent": True, "language": "",
                "skills": "Quinnley here, I proofread. Reach me at qv@example.org or 512-555-0142.",
                "availability": "Weekends near 78702, about 30 minutes online", "interests": "Vasquez-Bright family loves the newsletter"}
        r = app.run_intake(self.mock, form, "IN-T3")
        seen = r["model_text"]
        for leak in ("Quinnley", "Vasquez", "qv@example.org", "512-555-0142", "78702"):
            self.assertNotIn(leak, seen)
        self.assertIn("proofread", seen)
        self.assertIn("[zip]", seen)
        self.assertIn("[phone]", seen)

    def test_model_sees_only_redacted_text(self):
        calls = self.fake_claude()
        form = dict(app.PRESETS["spanish"])
        app.run_intake(self.mock, form, "IN-T4")
        self.assertEqual(len(calls), 2)
        for p in calls:
            for leak in ("Lucía", "Ramírez", "lucia.ramirez@example.org"):
                self.assertNotIn(leak, p)

    def test_spanish_preset_gets_spanish_draft_and_short_remote_task(self):
        r = app.run_intake(self.mock, app.PRESETS["spanish"], "IN-T5")
        self.assertEqual(r["outcome"], "draft")
        self.assertEqual(r["lang"], "es")
        self.assertTrue(r["opp"]["remote_ok"] is True)
        self.assertLessEqual(r["opp"]["minutes_needed"], 30)
        self.assertIn("Hola, Lucía", r["body"])
        self.assertIn("QWELL", r["body"])
        self.assertIn("darte de baja", r["body"])
        self.assertIn("No API key: template draft", r["steps"][-1]["detail"])

    def test_claude_polish_overruled_when_it_drops_opt_out_or_adds_numbers(self):
        for bad in ("Hola {first_name}, gracias. QWELL", "Hola {first_name}, son 45 minutos. QWELL. Responde unsubscribe."):
            self.fake_claude(reply_for_polish=bad)
            r = app.run_intake(self.mock, app.PRESETS["spanish"], "IN-T6")
            self.assertIn("darte de baja", r["body"])
            self.assertIn("template stands", next(s for s in r["steps"] if s["step"] == "Draft")["detail"])
            self.assertEqual(r["model"]["calls"], 2)

    def test_approve_writes_store_and_outbox(self):
        r = app.run_intake(self.mock, app.PRESETS["spanish"], "IN-T7")
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "store.json"
            out = app.approve(self.mock, r, r["subject"], r["body"], store)
            self.assertTrue(out["stored"])
            self.assertEqual(out["outbox_response"]["status"], "recorded_not_sent")
            self.assertEqual(out["outbox_response"]["purpose"], "volunteer_asks")
            saved = json.loads(store.read_text())["people"]
            self.assertEqual([p["intake_id"] for p in saved], ["IN-T7"])
            self.assertEqual(saved[0]["offer"]["opp_id"], r["opp"]["opp_id"])
            self.assertEqual(saved[0]["outbox"]["id"], out["outbox_response"]["id"])
            # an edited draft without the opt-out line is refused and nothing is stored
            out2 = app.approve(self.mock, dict(r, id="IN-T8"), r["subject"], "Hola, Lucía. QWELL", store)
            self.assertTrue(out2["result"].startswith("refused"))
            self.assertEqual(len(json.loads(store.read_text())["people"]), 1)
        ob = self.mock.get("/outbox")
        self.assertTrue(any(i["id"] == out["outbox_response"]["id"] for i in ob["items"]))

    def test_non_fake_email_refused(self):
        for e in ("someone@gmail.com", "x@example.org.evil.com", "not-an-email"):
            r = app.run_intake(self.mock, dict(app.PRESETS["spanish"], email=e), "IN-T9")
            self.assertEqual(r["outcome"], "refused", e)
            self.assertEqual(r["steps"], [])

    def test_no_consent_means_no_draft(self):
        r = app.run_intake(self.mock, dict(app.PRESETS["spanish"], consent=False), "IN-T10")
        self.assertEqual(r["outcome"], "quiet")
        self.assertIsNone(r["draft"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

"""Tests for PROTOTYPE-MONDAY-DIGEST. Standard library only.

    python -m unittest test_digest -v

Starts its own mock API on a free port (mock-api/server.py --port N) and stops it afterwards.
"""
import json
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from datetime import date
from pathlib import Path

import digest

HERE = Path(__file__).resolve().parent
SERVER = digest.REPO / "mock-api" / "server.py"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class DigestTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        port = free_port()
        cls.api = f"http://127.0.0.1:{port}"
        cls.proc = subprocess.Popen([sys.executable, str(SERVER), "--port", str(port)],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            try:
                urllib.request.urlopen(cls.api + "/clock", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        else:
            cls.proc.kill()
            raise RuntimeError("mock API did not start")
        cls.data = digest.Data()
        cls.dec13 = digest.run(date(2026, 12, 13), cls.api, data=cls.data)
        cls.nov15 = digest.run(date(2026, 11, 15), cls.api, data=cls.data)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(5)

    def api_counts(self, day):
        with urllib.request.urlopen(f"{self.api}/org/activation?as_of={day}") as r:
            return json.load(r)["counts"]

    # ---- counts match the API (OUTCOME-DIGEST-COUNTS-MATCH)

    def test_counts_match_api_dec13(self):
        rep, checks = self.dec13
        self.assertEqual(rep["counts"], self.api_counts("2026-12-13"))
        self.assertEqual(rep["counts"], {"active": 14, "inactive": 2, "never_activated": 65, "paused": 1, "withdrawn": 2})
        self.assertTrue(all(c["ok"] for c in checks), [c for c in checks if not c["ok"]])

    def test_counts_match_api_and_sample_nov15(self):
        rep, checks = self.nov15
        self.assertEqual(rep["counts"], self.api_counts("2026-11-15"))
        sample = json.loads((digest.VJ / "examples" / "weekly-digest-sample.counts.json").read_text())
        self.assertEqual(rep["counts"], {k: sample[k] for k in digest.STATUSES})
        self.assertEqual(rep["people"], sample["people"])
        self.assertTrue(all(c["ok"] for c in checks), [c for c in checks if not c["ok"]])

    def test_week_before_matches_api(self):
        rep, _ = self.dec13
        self.assertEqual(rep["prev_counts"], self.api_counts("2026-12-06"))

    def test_measures_match_baseline(self):
        m = self.dec13[0]["measures"]
        self.assertEqual((m["median_days_to_first_task"], m["people_with_first_task"]), (11.0, 16))
        self.assertEqual((m["first_task_7d_num"], m["first_task_7d_den"]), (5, 77))
        self.assertEqual((m["lead_touches"], m["lead_touch_people"], m["lead_touches_per_10"]), (135, 82, 16.5))

    # ---- planted stalls appear (SCENARIO-STALLS-SURFACED)

    def refs(self, kind):
        return [tuple(e["refs"]) for e in self.dec13[0]["exceptions"] if e["kind"] == kind]

    def test_planted_stalls_appear(self):
        no_reply = self.refs("No reply over 7 days")
        for ref in ["SU-0004", "SU-0016", "SU-0020", "SU-0025", "SU-0033", "SU-0039"]:
            self.assertIn((ref,), no_reply)
        self.assertIn(("SU-0009", "SU-0038"), no_reply)  # merged: one item, not two
        self.assertNotIn(("SU-0009",), no_reply)
        self.assertEqual(sorted(self.refs("Placed, no follow-up")), [("SU-0022",), ("SU-0043",)])
        self.assertEqual(self.refs("Missed workspace invite"), [("SU-0045",)])
        handoffs = {e["refs"][0]: e["owner"] for e in self.dec13[0]["exceptions"] if e["kind"] == "Hand-off"}
        self.assertEqual(handoffs, {"SU-0044": "CRO", "SU-0031": "ops_lead"})

    def test_unsigned_agreements_12_days(self):
        want = {o["person_ref"] for o in digest._csv(digest.VJ / "onboarding_status.csv")
                if o["stuck_at"] == "agreement_signed" and o["agreement_sent_on"] and int(o["stuck_for_days"]) >= 12}
        got = {r[0] for r in self.refs("Agreement unsigned 12+ days")}
        self.assertEqual(got, want)
        self.assertTrue(all(e["days"] >= 12 for e in self.dec13[0]["exceptions"] if e["kind"] == "Agreement unsigned 12+ days"))

    def test_no_paused_or_personal_detail(self):
        rep, checks = self.dec13
        refs = {r for e in rep["exceptions"] for r in e["refs"]}
        self.assertNotIn("SU-0023", refs)  # paused until January
        md = digest.render_md(rep, checks, digest.template_summary(rep), "")
        for r in self.data.signups:  # no names, emails or phones on the page
            for field in ("last_name", "email", "phone"):
                if r[field]:
                    self.assertNotIn(r[field], md)

    # ---- the check fails on a wrong count

    def test_verify_fails_on_wrong_count(self):
        rep, _ = digest.run(date(2026, 12, 13), self.api, tamper="active", data=self.data)
        checks = digest.verify(rep, self.data, self.api)
        failed = [c["name"] for c in checks if not c["ok"]]
        self.assertIn("active on 2026-12-13 vs GET /org/activation", failed)

    def test_verify_cli_exit_codes(self):
        base = [sys.executable, str(HERE / "digest.py"), "--as-of", "2026-12-13", "--api", self.api, "--verify"]
        ok = subprocess.run(base, capture_output=True, text=True)
        self.assertEqual(ok.returncode, 0, ok.stdout)
        self.assertTrue(ok.stdout.strip().endswith("PASS"))
        bad = subprocess.run(base + ["--tamper", "never_activated"], capture_output=True, text=True)
        self.assertEqual(bad.returncode, 1)
        self.assertTrue(bad.stdout.strip().endswith("FAIL"))

    def test_verify_fails_when_api_down(self):
        checks = digest.verify(self.dec13[0], self.data, "http://127.0.0.1:9")
        self.assertFalse(all(c["ok"] for c in checks))

    # ---- summary and files

    def test_template_summary_numbers_checked(self):
        rep = self.dec13[0]
        s = digest.template_summary(rep)
        self.assertEqual(digest.numbers(s) - digest.allowed_numbers(digest.summary_facts(rep)), set())
        self.assertEqual(digest.numbers("99 people") - digest.allowed_numbers(digest.summary_facts(rep)), {"99"})

    def test_cli_writes_md_and_html(self):
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, str(HERE / "digest.py"), "--as-of", "2026-12-13", "--api", self.api,
                                "--out-dir", d], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"})
            self.assertEqual(r.returncode, 0, r.stderr)
            md = (Path(d) / "digest-2026-12-13.md").read_text()
            self.assertIn("Counts match API", md)
            self.assertIn("unverified", md)
            self.assertIn("SU-0009 + SU-0038", (Path(d) / "digest-2026-12-13.html").read_text())

    def test_claude_path_checks_numbers(self):
        """A stub SDK stands in for Claude: a draft with an invented number falls back to the template."""
        import os, types
        from unittest import mock
        rep = self.dec13[0]
        sent = {}

        def fake(text):
            class Msgs:
                def create(self, **kw):
                    sent.update(kw)
                    return types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text=text)],
                                                 usage=types.SimpleNamespace(input_tokens=400, output_tokens=90))
            return types.SimpleNamespace(Anthropic=lambda: types.SimpleNamespace(messages=Msgs()))

        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test"}), mock.patch("builtins.print"):
            with mock.patch.dict(sys.modules, {"anthropic": fake("14 people are active and 65 never activated.")}):
                text, note = digest.claude_summary(rep)
            self.assertEqual(text, "14 people are active and 65 never activated.")
            self.assertIn("400 tokens in, 90 out", note)
            with mock.patch.dict(sys.modules, {"anthropic": fake("14 people are active and 99 never activated.")}):
                text, note = digest.claude_summary(rep)
            self.assertEqual(text, digest.template_summary(rep))
            self.assertIn("99", note)
        prompt = json.dumps(sent)  # the model sees numbers only: no IDs, names or free text
        self.assertNotIn("SU-", prompt)
        self.assertNotIn(self.data.signups[0]["first_name"], prompt)


if __name__ == "__main__":
    unittest.main()

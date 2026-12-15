"""Tests for PROTOTYPE-GIFT-NOTICE. Run: python prototypes/gift-notice/test_gift_notice.py"""
import csv
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app  # noqa: E402

NOTICE = "Dec 10, 2026. Juniper Circle gave $250 for volunteer training. Gift reference DEMO-017."
# Body of AX-09 from the mock API's GET /test-inbox (clock at 2026-12-02T09:00:00-06:00).
AX09 = ("Payment 2 of a monthly recurring contribution was processed for QWELL Community Foundation.\n\n"
        "Donor: Alex Reyes\nEmail: alex.reyes@example.net\nAmount: $25.00 (monthly)\nDate: December 1, 2026\n"
        "Reference: DEMO-AX-1201\n\nThe donor was sent an automatic receipt.")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = app.Store(Path(self.tmp.name) / "gifts.json")

    def tearDown(self):
        self.tmp.cleanup()


class TestParse(Base):
    def test_demo_notice(self):
        p = app.parse_notice(NOTICE)
        self.assertEqual(p["row"], {"date": "2026-12-10", "donor": "Juniper Circle", "amount": "250.00",
                                    "purpose": "volunteer training", "reference": "DEMO-017"})
        self.assertEqual(p["missing"], [])
        self.assertEqual(p["source"], NOTICE)

    def test_platform_notice(self):
        row = app.parse_notice(AX09)["row"]
        self.assertEqual(row, {"date": "2026-12-01", "donor": "Alex Reyes", "amount": "25.00",
                               "purpose": "", "reference": "DEMO-AX-1201"})

    def test_missing_fields_reported(self):
        self.assertEqual(app.parse_notice("Someone gave money.")["missing"], ["date", "donor", "amount", "reference"])


class TestThankYou(Base):
    def test_template_keeps_purpose_qwell_and_opt_out(self):
        t = app.thank_you_template(app.parse_notice(NOTICE)["row"])
        self.assertIn("$250 gift for volunteer training", t)
        self.assertIn("QWELL", t)
        self.assertIn(app.OPT_OUT_LINE, t)

    def test_polish_falls_back_to_template_without_key(self):
        os.environ.pop("ANTHROPIC_API_KEY", None)
        row = app.parse_notice(NOTICE)["row"]
        draft = app.thank_you_template(row)
        text, info = app.polish_thank_you(row, draft)
        self.assertEqual(text, draft)
        self.assertEqual(info["used"], "template")


class TestApproveAndDuplicate(Base):
    def approve_notice(self, text=NOTICE):
        p = app.parse_notice(text)
        return app.approve(self.store, p["row"], p["source"])

    def test_approve_saves_row(self):
        status, gift = self.approve_notice()
        self.assertEqual(status, "added")
        self.assertEqual(gift["id"], "G-0001")
        self.assertEqual(gift["purpose"], "volunteer training")
        self.assertEqual(len(self.store.load()["gifts"]), 1)

    def test_same_notice_twice_is_flagged_not_added(self):
        self.approve_notice()
        status, flag = self.approve_notice()
        self.assertEqual(status, "duplicate")
        self.assertEqual(flag["matches"], "G-0001")
        self.assertIn("DEMO-017", flag["reason"])
        state = self.store.load()
        self.assertEqual(len(state["gifts"]), 1)
        self.assertEqual(len(state["flags"]), 1)

    def test_same_date_donor_amount_without_reference_match(self):
        self.approve_notice()
        status, flag = self.approve_notice(NOTICE.replace("DEMO-017", "OTHER-999"))
        self.assertEqual(status, "duplicate")
        self.assertEqual(flag["reason"], "same date, donor and amount")

    def test_export_totals_250_with_one_thank_you(self):
        self.approve_notice()
        self.approve_notice()
        gifts = self.store.load()["gifts"]
        rows = list(csv.DictReader(io.StringIO(app.export_csv(gifts))))
        self.assertEqual(len(rows), 1)
        self.assertEqual(sum(float(r["amount"]) for r in rows), 250.0)
        self.assertEqual(app.total(gifts), "250.00")
        self.assertEqual(sum(1 for r in rows if r["thank_you"].strip()), 1)
        self.assertIn("volunteer training", rows[0]["thank_you"])

    def test_edited_thank_you_is_kept(self):
        _, gift = self.approve_notice()
        app.set_thank_you(self.store, gift["id"], "Edited by a volunteer. From QWELL.")
        self.assertEqual(self.store.load()["gifts"][0]["thank_you"], "Edited by a volunteer. From QWELL.")

    def test_reset(self):
        self.approve_notice()
        self.store.reset()
        self.assertEqual(self.store.load()["gifts"], [])


class TestPlatformCsv(Base):
    def test_pack_export_catches_alex_dec1_repeat(self):
        r = app.check_platform_csv(app.PACK_EXPORT.read_text())
        refs = [d["reference"] for d in r["duplicates"]]
        self.assertIn("DEMO-AX-1201", refs)
        self.assertEqual(refs.count("DEMO-AX-1201"), 1)

    def test_csv_row_matching_an_approved_notice(self):
        p = app.parse_notice(AX09)
        app.approve(self.store, p["row"], p["source"])
        r = app.check_platform_csv(app.PACK_EXPORT.read_text(), self.store.load()["gifts"])
        alex = [d for d in r["duplicates"] if d["reference"] == "DEMO-AX-1201"]
        self.assertEqual(len(alex), 2)  # both export lines match the approved gift


class TestHttp(Base):
    def setUp(self):
        super().setUp()
        app.Handler.store = self.store
        self.srv = HTTPServer(("127.0.0.1", 0), app.Handler)
        self.base = "http://127.0.0.1:{}".format(self.srv.server_port)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def post(self, path, body):
        req = urllib.request.Request(self.base + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def test_paste_approve_paste_again_export(self):
        _, p = self.post("/api/parse", {"text": NOTICE})
        self.assertIsNone(p["duplicate"])
        code, _ = self.post("/api/approve", {"row": p["row"], "source": p["source"], "thank_you": p["thank_you"]})
        self.assertEqual(code, 201)
        _, p2 = self.post("/api/parse", {"text": NOTICE})
        self.assertEqual(p2["duplicate"]["matches"], "G-0001")
        code, r = self.post("/api/approve", {"row": p2["row"], "source": p2["source"]})
        self.assertEqual(code, 409)
        self.assertEqual(r["state"]["total"], "250.00")
        with urllib.request.urlopen(self.base + "/api/export.csv") as resp:
            rows = list(csv.DictReader(io.StringIO(resp.read().decode())))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["amount"], "250.00")
        with urllib.request.urlopen(self.base + "/") as resp:
            self.assertIn(b"Gift notice to record", resp.read())

    def test_inbox_rejects_non_local_host(self):
        code, r = self.post("/api/inbox", {"mock_url": "https://example.org"})
        self.assertEqual(code, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)

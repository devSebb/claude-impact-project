"""Exercise real handlers with in-memory HTTP streams, no ports or API keys."""
import csv
import importlib.util
import io
import json
import os
import re
import tempfile
import unittest
from contextlib import ExitStack
from email.parser import BytesParser
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

from app import api, config
from app.intake import load, load_roster
from app.ops_store import OpsStore
from app.vault import Vault


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, config.ROOT / path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


board = module("board", "prototypes/next-step-board/app.py")
alex = module("alex", "prototypes/alex-companion/app.py")
gift = module("gift", "prototypes/gift-notice/app.py")
digest = module("digest", "prototypes/monday-digest/digest.py")
client = board.data_api
MOCK = "http://127.0.0.1:8902"
DRAFT = {"subject": "News", "body": "From QWELL. Reply STOP to opt out.", "approved_by": "Operations lead"}


def request(handler, path, body=None, method=None, origin="http://localhost:5173"):
    method = method or ("GET" if body is None else "POST")
    payload = b"" if body is None else json.dumps(body).encode()
    headers = (f"{method} {path} HTTP/1.0\r\nHost: 127.0.0.1\r\nOrigin: {origin}\r\n"
               f"Content-Type: application/json\r\nContent-Length: {len(payload)}\r\n\r\n")
    output = io.BytesIO()
    sock = SimpleNamespace(makefile=lambda *a: io.BytesIO(headers.encode() + payload), sendall=output.write)
    handler(sock, ("127.0.0.1", 0), SimpleNamespace(guard=api.identity_values))
    head, raw = output.getvalue().split(b"\r\n\r\n", 1)
    status, headers = head.split(b"\r\n", 1)
    return int(status.split()[1]), BytesParser().parsebytes(headers), raw


class JsonPrivacy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stack = ExitStack()
        cls.addClassCleanup(stack.close)
        tmp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.multiple(config, LOCAL_DIR=tmp, VAULT_DB=tmp / "vault.db", OPS_DB=tmp / "ops.db"))
        stack.enter_context(patch.dict(os.environ, ANTHROPIC_API_KEY="", MOCK_API=MOCK))
        stack.enter_context(patch.object(api.Handler, "log_message", lambda *a: None))
        vault, ops = Vault(), OpsStore()
        try:
            load(config.SIGNUPS_CSV, vault, ops)
            load_roster(vault, ops)
        finally:
            vault.close()
            ops.close()
        private = set()
        for path in (config.SIGNUPS_CSV, config.DATA / "org-ops/volunteers.csv", config.DONORS_CSV):
            with path.open(encoding="utf-8", newline="") as stream:
                for row in csv.DictReader(stream):
                    private.update(row[k] for k in ("email", "phone", "zip") if row.get(k))
                    if path == config.SIGNUPS_CSV:
                        private.add(row["last_name"])
        cls.private = re.compile(r"\b(?:" + "|".join(map(re.escape, private - {""})) + r")\b", re.I)
        with config.SIGNUPS_CSV.open(encoding="utf-8") as stream:
            cls.sample = next(csv.DictReader(stream))
        mock = module("synthetic_mock", "mock-api/server.py")
        stack.enter_context(patch.object(mock.Handler, "log_message", lambda *a: None))

        def mock_call(method, path, body=None):
            code, _, raw = request(mock.Handler, path, body, method)
            return code, json.loads(raw)

        def data_call(path, body=None):
            code, _, raw = request(api.Handler, path, body)
            return code, json.loads(raw)

        def read_mock(url, **kwargs):
            parts = urlsplit(url)
            assert parts.netloc == "127.0.0.1:8902"
            return io.BytesIO(request(mock.Handler, parts.path + "?" + parts.query)[2])

        stack.enter_context(patch("urllib.request.urlopen", read_mock))
        stack.enter_context(patch.object(client, "_call", data_call))
        stack.enter_context(patch.object(api, "mock_get", lambda path: mock_call("GET", path)))
        stack.enter_context(patch.object(api, "mock_post", lambda path, body: mock_call("POST", path, body)))
        for handler, mock_cls in ((board.Handler, board.Mock), (alex.Handler, alex.C.Mock)):
            fixture = mock_cls(MOCK)
            fixture.call = mock_call
            stack.enter_context(patch.object(handler, "mock", fixture))
        stack.enter_context(patch.object(gift.Handler, "store", gift.Store(tmp / "gifts.json")))
        cls.handlers = {8788: api.Handler, 8801: gift.Handler, 8802: board.Handler,
                        8803: alex.Handler, 8804: digest.handler(MOCK)}
        cls.clock = "2026-12-13T18:00:00-06:00"
        mock_call("POST", "/clock/advance", {"to": cls.clock})

    def call(self, port, path, body=None, status=200):
        code, headers, raw = request(self.handlers[port], path, body)
        self.assertEqual(code, status, (path, raw[:100]))
        self.assertEqual(headers.get_content_type(), "application/json")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["Access-Control-Allow-Origin"], "http://localhost:5173")
        result = json.loads(raw)
        self.assertNotRegex(json.dumps(result, ensure_ascii=False), self.private, path)
        if code >= 400:
            self.assertIn("error", result)
        return result

    def test_all_five_origins_and_preflights(self):
        for handler in self.handlers.values():
            for origin in ("http://localhost:5173", "http://127.0.0.1:3000", "https://evil.example"):
                status, headers, _ = request(handler, "/api/state", method="OPTIONS", origin=origin)
                self.assertEqual(status, 204)
                if origin.startswith("https"):
                    self.assertFalse(any(k.startswith("Access-Control") for k in headers))
                else:
                    self.assertEqual(headers["Access-Control-Allow-Origin"], origin)
                    self.assertEqual(headers["Access-Control-Allow-Methods"], "GET, POST, OPTIONS")
                    self.assertEqual(headers["Access-Control-Allow-Headers"], "Content-Type")
                    self.assertEqual(headers["Vary"], "Origin")
            _, headers, _ = request(handler, "/missing", origin="https://evil.example")
            self.assertIsNone(headers.get("Access-Control-Allow-Origin"))

    def test_board_and_approval(self):
        rows = self.call(8802, "/api/board")["rows"]
        self.assertEqual(len(rows), 83)
        for row in rows:
            self.assertRegex(row["vol_ref"], r"^V-[A-Z0-9]{6}$")
            self.assertTrue(row["chosen_name"])
            self.assertFalse({"email", "phone", "zip", "last_name"} & row.keys())
            if row["draft"]:
                self.assertEqual(row["to"], row["vol_ref"])
                self.assertNotIn("[surname]", row["draft"])
        paused = next(r for r in rows if r["ref"] == "SU-0023")
        self.assertIn("2027-01-01", paused["why"])
        self.call(8802, "/api/approve", [dict(DRAFT, ref="SU-0023")], 409)
        self.call(8802, "/api/approve", [dict(DRAFT, ref="SU-0042", approved_by="Claude")], 403)
        self.assertFalse(board.Handler.mock.get("/org/assignments?person_ref=SU-0042"))
        self.call(8802, "/api/approve", [dict(DRAFT, ref="SU-0042")])

    def test_companion_purpose_and_kept_out(self):
        self.call(8803, "/api/reset", {})
        self.call(8803, "/api/jump", {"to": self.clock})
        state = self.call(8803, "/api/state")
        html = request(alex.Handler, "/")[2].decode()
        self.assertIn(f"<h1>Alex ({state['vol_ref']})</h1>", html)
        self.assertIn("fundraising_appeals paused since", html)
        self.assertNotRegex(html, self.private)
        self.assertEqual(state["kept_out"], ["AX-15"])
        self.assertNotIn("survey", json.dumps(state).lower())
        self.assertEqual(state["plan"]["minutes_per_week"], 15)
        draft = dict(DRAFT, clock=self.clock, purpose="fundraising_appeals")
        denied = self.call(8803, "/api/approve", draft, 409)
        self.assertIn("paused", denied["error"])
        draft["purpose"] = "program_updates"
        self.call(8803, "/api/approve", dict(draft, approved_by="autobot"), 403)
        result = self.call(8803, "/api/approve", draft, 201)
        self.assertEqual(result["outbox"]["to"], state["vol_ref"])
        self.assertEqual(result["outbox"]["status"], "recorded_not_sent")
        after = self.call(8803, "/api/state")
        self.assertEqual([i["to"] for i in after["outbox"]], [state["vol_ref"]])

    def test_unavailable_preferences_and_do_not_contact_never_record(self):
        ref = client.vol_ref_for("signup", "SU-ALEX")
        endpoint = f"/volunteers/{ref}/contact-check?purpose=program_updates"
        for status, payload in [(503, {}), (500, {}), (404, {"error": "no_such_endpoint"}),
                                (200, {"entities": [{"do_not_contact": True, "preferences": []}]})]:
            with patch.object(api, "mock_get", return_value=(status, payload)), patch.object(api, "mock_post") as post:
                check = self.call(8788, endpoint)
                self.assertIn(check["decision"], ("blocked", "hold_for_person"))
                for purpose in ("program_updates", "direct_reply"):
                    self.call(8788, "/outbox/approved", dict(DRAFT, vol_ref=ref, purpose=purpose, related_id="AX-01"), 409)
                post.assert_not_called()

    def test_refuse_bad_edits_before_recording(self):
        ref = client.vol_ref_for("signup", "SU-ALEX")
        draft = dict(DRAFT, vol_ref=ref, purpose="program_updates")
        with patch.object(api, "mock_post") as post:
            for body in ("Hello", "From QWELL", "Reply unsubscribe", DRAFT["body"] + " " + self.sample["email"]):
                self.call(8788, "/outbox/approved", dict(draft, body=body), 400)
            self.call(8788, "/outbox/approved", dict(draft, purpose="direct_reply", related_id="missing"), 409)
            post.assert_not_called()

    def test_digest_is_checked(self):
        rep = self.call(8804, "/api/digest?as_of=2026-12-13")
        self.assertEqual(len(rep["checks"]), 16)
        self.assertTrue(all(c["pass"] and c["got"] == c["expected"] for c in rep["checks"]))
        self.assertEqual(rep["vol_refs"]["SU-0009"], rep["vol_refs"]["SU-0038"])
        self.call(8804, "/api/digest?as_of=bad", status=400)

    def test_gifts_and_edited_free_text(self):
        self.call(8801, "/api/reset", {})
        notice = self.call(8801, "/api/inbox", {})["notices"][-1]
        self.assertEqual(notice["vol_ref"], client.vol_ref_for("donor", "D-ALEX"))
        self.call(8801, "/api/check-csv", {})
        pasted = " ".join(self.sample[k] for k in ("first_name", "last_name", "email", "phone", "zip"))
        p = self.call(8801, "/api/parse", {"text": notice["source"] + "\n" + pasted})
        p["thank_you"] += pasted
        self.call(8801, "/api/polish", p)
        self.call(8801, "/api/approve", p, 201)
        self.call(8801, "/api/approve", p, 409)
        self.call(8801, "/api/gifts/G-0001/thank-you", {"thank_you": pasted})
        self.call(8801, "/api/state")
        code, _, raw = request(gift.Handler, "/api/export.csv")
        self.assertEqual(code, 200)
        self.assertNotRegex(raw.decode(), self.private)

    def test_data_api_including_approvals_and_audit(self):
        for path in ("/", "/health", "/summary", "/flags", "/people/person/P-ALEX", "/signups/SU-ALEX"):
            self.call(8788, path)
        for p in self.call(8788, "/volunteers")["volunteers"]:
            for suffix in ("", "/agent-context", "/contact-check?purpose=volunteer_asks"):
                self.call(8788, "/volunteers/" + p["vol_ref"] + suffix)
        ref = client.vol_ref_for("signup", "SU-ALEX")
        self.call(8788, "/outbox/approved", dict(DRAFT, vol_ref=ref, purpose="program_updates"), 201)
        self.call(8788, "/outbox/approved", dict(DRAFT, vol_ref=ref, purpose="fundraising_appeals"), 409)
        self.call(8788, "/audit")
        self.call(8788, "/intake", self.sample)

class FailClosed(unittest.TestCase):
    def test_data_api_unavailable(self):
        with patch.object(client, "urlopen", side_effect=OSError):
            self.assertEqual(client.contact_check("V-ABCDEF", "program_updates"),
                             {"decision": "hold_for_person", "hold": ["data API unreachable"]})
            with self.assertRaises(client.DataApiUnavailable):
                client.send_approved("V-ABCDEF", "program_updates", **DRAFT)
            for handler, path in ((board.Handler, "/api/approve"), (alex.Handler, "/api/approve")):
                with patch.object(handler, "mock", SimpleNamespace(get=lambda _: {})), \
                        patch.object(board, "load", return_value={"now": digest.dt.datetime.now(), "opps": [],
                                                                 "completions": [], "activation": {"items": []}}):
                    code, _, raw = request(handler, path, [DRAFT] if handler is board.Handler else DRAFT)
                    self.assertEqual((code, json.loads(raw)["error"]), (503, "held, data API down"))

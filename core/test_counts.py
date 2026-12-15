"""Tests for core/counts.py: the board and the digest show one number per fact, and it matches the mock API.

    python core/test_counts.py        # or, from core/: python -m unittest test_counts -v

Starts its own mock API on a free port and stops it afterwards.
"""
import datetime as dt
import json
import socket
import subprocess
import sys
import time
import unittest
import urllib.request
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "prototypes" / "next-step-board"), str(REPO), str(REPO / "prototypes" / "monday-digest")]

import app  # noqa: E402  the next-step board
import digest  # noqa: E402  the Monday digest
from core import counts  # noqa: E402

DAYS = ["2026-11-15", "2026-12-13"]  # ascending: the mock clock only moves forward


class SharedCounts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        cls.proc = subprocess.Popen([sys.executable, str(REPO / "mock-api" / "server.py"), "--port", str(port)],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.mock = app.Mock(f"http://127.0.0.1:{port}")
        for _ in range(100):
            try:
                urllib.request.urlopen(cls.mock.base + "/health", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        else:
            cls.proc.kill()
            raise RuntimeError("mock API did not start")
        from demo_test import start_data_api
        start_data_api(cls, cls.mock, app.data_api)
        cls.src = counts.Source(REPO / "data")
        data = digest.Data()
        cls.board, cls.digest, cls.api = {}, {}, {}
        for day in DAYS:
            code, out = cls.mock.call("POST", "/clock/advance", {"to": f"{day}T18:00:00-06:00"})
            assert code == 200, out
            cls.board[day] = app.build(cls.mock)
            cls.digest[day] = digest.build(data, dt.date.fromisoformat(day))
            cls.api[day] = cls.mock.get(f"/org/activation?as_of={day}")["counts"]

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(5)

    def test_board_and_digest_activation_counts_identical(self):
        for day in DAYS:
            self.assertEqual(self.board[day]["activation_counts"], self.digest[day]["counts"], day)

    def test_board_and_digest_stuck_counts_identical(self):
        for day in DAYS:
            board = {x["reason"]: x["count"] for x in self.board[day]["recurring"] if x["reason"] in digest.FIXES}
            dig = {x["reason"]: x["count"] for x in self.digest[day]["recurring"]}
            self.assertEqual(board, dig, day)

    def test_board_rows_agree_with_shared_stuck_counts(self):
        """Independent check: the board's own rows (built from the mock API) give the same per-person counts."""
        for day in DAYS:
            rows = Counter(r["stuck_at"] for r in self.board[day]["rows"] if r["stuck_at"] and r["stuck_at"] != "paused")
            shared = counts.report(self.src, dt.date.fromisoformat(day))["stuck"]["counts"]
            self.assertEqual(dict(rows), shared, day)

    def test_board_row_statuses_agree_with_activation_counts(self):
        for day in DAYS:
            per_record = Counter()
            for r in self.board[day]["rows"]:
                per_record[r["status"]] += len(r["refs"])
            self.assertEqual({k: v for k, v in self.board[day]["activation_counts"].items() if v}, dict(per_record), day)

    def test_activation_counts_equal_mock_api(self):
        for day in DAYS + ["2026-12-06", "2026-11-08"]:
            got = counts.report(self.src, dt.date.fromisoformat(day))["activation"]["counts"]
            api = self.api.get(day) or self.mock.get(f"/org/activation?as_of={day}")["counts"]
            self.assertEqual(got, api, day)

    def test_duplicate_merged_once(self):
        self.assertIn(["SU-0009", "SU-0038"], counts.groups(self.src.signups))
        rep = counts.report(self.src, dt.date(2026, 12, 13))
        refs = [p["refs"] for p in rep["stuck"]["members"]["welcome_reply"]]
        self.assertIn(["SU-0009", "SU-0038"], refs)
        self.assertEqual(rep["stuck"]["counts"]["welcome_reply"], 13)
        dup = [e for e in rep["exceptions"]["items"] if "SU-0009" in e["refs"]]
        self.assertEqual([e["refs"] for e in dup], [["SU-0009", "SU-0038"]])

    def test_each_count_shows_its_definition(self):
        for day in DAYS:
            self.assertEqual(self.board[day]["definitions"]["stuck"], counts.DEFINITIONS["stuck"])
            self.assertEqual(self.digest[day]["definitions"]["stuck"], counts.DEFINITIONS["stuck"])
            md = digest.render_md(self.digest[day], [], "", "")
            for k in ("activation", "stuck", "exceptions"):
                self.assertIn(counts.DEFINITIONS[k], md)


if __name__ == "__main__":
    unittest.main(verbosity=2)

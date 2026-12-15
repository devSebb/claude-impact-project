"""Demo console: one page that walks the story in clock order and owns the mock API's scenario clock.

    python run_demo.py                 # starts the mock, the apps and this page on http://127.0.0.1:8800
    python shell/server.py --mock http://127.0.0.1:8787   # this page alone, against a running mock

It moves the clock only forward (POST /clock/advance {"to": ...}) and locks every step whose time has passed.
Python 3.9+ standard library only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import socket
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent

def _load_style_page():  # QWELL design system (core/design.py); pages render unstyled if it is missing
    try:
        import importlib.util as _ilu
        _p = Path(__file__).resolve().parents[1] / "core" / "design.py"
        _s = _ilu.spec_from_file_location("qwell_design", _p)
        _m = _ilu.module_from_spec(_s)
        _s.loader.exec_module(_m)
        return _m.style_page
    except Exception:
        return lambda page: page


style_page = _load_style_page()

START = "2026-11-02T09:00:00-06:00"
EVENT_DAY = "2026-12-14T09:00:00-06:00"

# App name -> default port. run_demo.py passes the ports it actually started.
DEFAULT_APPS = {"gift": 8801, "board": 8802, "alex": 8803, "digest": 8804, "intake": 8805}

# The story in clock order. `at` is the scenario time the step needs; `show` is what judges should see.
STEPS = [
    {"id": "gift", "title": "Gift notice", "app": "gift", "at": START,
     "show": "Paste the test notice, approve it; paste it again: flagged as a duplicate, total stays $250."},
    {"id": "alex-signup", "title": "Alex signs up, Nov 2", "app": "alex", "at": START,
     "show": "Alex's own words, a 40-minute plan, a first task (OPP-101, 30 min) with the reason it fits. Approve."},
    {"id": "alex-drop", "title": "Alex has less time, Nov 25", "app": "alex", "at": "2026-11-25T09:00:00-06:00",
     "show": "AX-08 cuts Alex's time to 15 minutes; the next offer is 15 minutes, sourced to the email. Approve."},
    {"id": "alex-pause", "title": "Alex pauses appeals, Dec 8", "app": "alex", "at": "2026-12-08T09:00:00-06:00",
     "show": "Fundraising appeals paused, program updates allowed; one reply covers donor and volunteer. Approve."},
    {"id": "event-day", "title": "Jump to Monday, Dec 14", "app": "alex", "at": EVENT_DAY,
     "show": "The clock is today. Alex's survey mention (AX-15) shows only as 'Kept out'; the pause still holds."},
    {"id": "intake", "title": "A live signup", "app": "intake", "at": EVENT_DAY,
     "show": "A new signup goes through the safety gate and redaction, then gets its next step."},
    {"id": "board", "title": "The backlog board", "app": "board", "at": EVENT_DAY,
     "show": "One row per person: hand-offs, quiet rows, the merged duplicate, the Spanish draft. Approve a batch."},
    {"id": "digest", "title": "Clayton's Monday digest", "app": "digest", "at": EVENT_DAY,
     "show": "Counts that match the API, the exceptions that need a person, stuck points with a fix to approve."},
]


def parse_t(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def port_open(port: int, host: str = "127.0.0.1") -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.3):
            return True
    except OSError:
        return False


class Console:
    """State and actions behind the page. `restart` is a callback from run_demo.py (None when run alone)."""

    def __init__(self, mock: str, apps: dict, restart=None):
        self.mock = mock.rstrip("/")
        self.apps = apps
        self.restart = restart
        self.lock = threading.Lock()

    def call(self, method: str, path: str, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.mock + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as ex:
            try:
                return ex.code, json.loads(ex.read() or b"{}")
            except ValueError:
                return ex.code, {"error": str(ex)}

    def state(self) -> dict:
        try:
            code, clock = self.call("GET", "/clock")
            now = clock["now"] if code == 200 else None
        except (OSError, ValueError, KeyError):
            now = None
        t_now = parse_t(now) if now else None
        steps = []
        for i, s in enumerate(STEPS, 1):
            port = self.apps.get(s["app"])
            at = parse_t(s["at"])
            status = ("unknown" if t_now is None else "passed" if at < t_now else "here" if at == t_now else "ahead")
            steps.append({**s, "n": i, "status": status, "port": port,
                          "url": f"http://127.0.0.1:{port}/" if port else None,
                          "app_up": bool(port) and port_open(port)})
        return {"now": now, "mock": self.mock, "mock_up": now is not None, "steps": steps,
                "can_restart": self.restart is not None}

    def go(self, step_id: str):
        step = next((s for s in STEPS if s["id"] == step_id), None)
        if not step:
            return 404, {"error": f"no step {step_id}"}
        with self.lock:
            code, clock = self.call("GET", "/clock")
            if code != 200:
                return 502, {"error": f"cannot read the mock clock at {self.mock}"}
            now, at = parse_t(clock["now"]), parse_t(step["at"])
            if at < now:
                return 409, {"error": "This step has passed: the clock only moves forward. "
                                      "Restart the rehearsal to play it again."}
            if at > now:
                code, out = self.call("POST", "/clock/advance", {"to": step["at"]})
                if code != 200:
                    return 502, {"error": f"clock advance gave {code}: {out}"}
        return 200, self.state()

    def do_restart(self):
        if not self.restart:
            return 501, {"error": "Only run_demo.py can restart the mock."}
        with self.lock:
            msg = self.restart()
        return 200, {"note": msg, **self.state()}


class Handler(BaseHTTPRequestHandler):
    console: Console = None

    def log_message(self, fmt, *args):
        pass

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj):
        self._send(code, json.dumps(obj).encode(), "application/json")

    def do_GET(self):
        if self.path in ("/", "/login"):  # mock sign-in, the app's entry point: any username and password
            return self._send(200, style_page((HERE / "login.html").read_bytes()), "text/html; charset=utf-8")
        if self.path in ("/console", "/index.html"):
            return self._send(200, style_page((HERE / "index.html").read_bytes()), "text/html; charset=utf-8")
        if self.path == "/api/state":
            return self._json(200, self.console.state())
        self._json(404, {"error": "not found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self._json(400, {"error": "body must be JSON"})
        if self.path == "/api/go":
            return self._json(*self.console.go(str(body.get("step", ""))))
        if self.path == "/api/restart":
            return self._json(*self.console.do_restart())
        self._json(404, {"error": "not found"})


def make_server(port: int, mock: str, apps: dict = None, restart=None) -> ThreadingHTTPServer:
    Handler.console = Console(mock, apps or DEFAULT_APPS, restart)
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    ap = argparse.ArgumentParser(description="QWELL demo console")
    ap.add_argument("--mock", default="http://127.0.0.1:8787", help="mock API base URL")
    ap.add_argument("--port", type=int, default=8800)
    a = ap.parse_args()
    print(f"Demo console on http://127.0.0.1:{a.port}/ (mock API {a.mock})")
    make_server(a.port, a.mock).serve_forever()


if __name__ == "__main__":
    main()

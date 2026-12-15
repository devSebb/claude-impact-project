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
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO))
from core import counts as core  # noqa: E402  the same counts the board and the digest use
from core import presenter  # noqa: E402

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

# The story in order. `at` is the scenario time the step needs (None: any time, the clock stays);
# `say` is the one sentence the presenter says; `app` None means the console draws the screen itself.
STEPS = [
    {"id": "gift", "title": "Gift notice", "app": "gift", "at": None, "optional": True, "button": "Open the gift notice",
     "say": "The track's minimum demo: a gift notice becomes a record and a thank-you."},
    {"id": "problem", "title": "The problem", "app": None, "at": EVENT_DAY, "button": "Show the problem",
     "say": "People offer to help, then hear nothing."},
    {"id": "intake", "title": "A new person signs up", "app": "intake", "at": EVENT_DAY, "button": "Open the signup",
     "say": "The agent drafts a reply with a task that fits. A person approves it."},
    {"id": "board", "title": "The backlog", "app": "board", "at": EVENT_DAY, "button": "Open the backlog",
     "say": "Everyone waiting gets one next step. Approve them in a batch."},
    {"id": "alex", "title": "It remembers", "app": "alex", "at": EVENT_DAY, "button": "Open Alex",
     "say": "Alex cut their time from 40 to 15 minutes. The plan followed."},
    {"id": "digest", "title": "Clayton's list", "app": "digest", "at": EVENT_DAY, "close": True, "button": "Open Clayton's list",
     "say": "On Monday Clayton sees only what needs a person."},
]

_SOURCE = None


def problem(day: dt.date) -> dict:
    """The step-1 number, from the shared counts (core/counts.py) as of the clock date."""
    global _SOURCE
    if _SOURCE is None:
        _SOURCE = core.Source(REPO / "data")
    counts = core.report(_SOURCE, day)["activation"]["counts"]
    return {"never": counts["never_activated"], "total": sum(counts.values()), "as_of": day.isoformat(),
            "definition": core.DEFINITIONS["activation"]}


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
        n = 0
        for s in STEPS:
            port = self.apps.get(s["app"]) if s["app"] else None
            at = parse_t(s["at"]) if s["at"] else None
            status = ("here" if at is None else "unknown" if t_now is None else
                      "passed" if at < t_now else "here" if at == t_now else "ahead")
            n += 0 if s.get("optional") or s.get("close") else 1
            steps.append({**s, "n": None if s.get("optional") or s.get("close") else n, "status": status, "port": port,
                          "url": f"http://127.0.0.1:{port}/" if port else None,
                          "app_up": (bool(port) and port_open(port)) if s["app"] else True})
        try:
            prob = problem(t_now.date()) if t_now else None
        except (OSError, KeyError, ValueError) as ex:
            prob = {"error": str(ex)}
        return {"now": now, "mock": self.mock, "mock_up": now is not None, "steps": steps, "problem": prob,
                "can_restart": self.restart is not None}

    def go(self, step_id: str):
        step = next((s for s in STEPS if s["id"] == step_id), None)
        if not step:
            return 404, {"error": f"no step {step_id}"}
        with self.lock:
            code, clock = self.call("GET", "/clock")
            if code != 200:
                return 502, {"error": f"cannot read the mock clock at {self.mock}"}
            if step["at"] is None:
                return 200, self.state()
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
        path = self.path.split("?", 1)[0]
        if path in ("/", "/login"):  # mock sign-in, the app's entry point: any username and password
            return self._send(200, style_page((HERE / "login.html").read_bytes()), "text/html; charset=utf-8")
        if path in ("/console", "/index.html"):
            return self._send(200, style_page((HERE / "index.html").read_bytes()), "text/html; charset=utf-8")
        got = presenter.asset(path)
        if got:
            return self._send(200, *got)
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

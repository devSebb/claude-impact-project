"""Start the whole demo: one mock API, the prototypes pointed at it, and the demo console.

    python run_demo.py                   # mock on 8787, console on http://127.0.0.1:8800; Ctrl-C stops everything
    python run_demo.py --mock-port 8897  # another mock port (8787 busy)
    python run_demo.py --reset           # from a second terminal: restart the running demo's mock (rehearse again)

Ports: console 8800, gift notice 8801, next-step board 8802, Alex companion 8803, Monday digest 8804,
intake 8805 (only if prototypes/intake/app.py exists). A busy port stops the launch with its name.
The console owns the scenario clock: the Alex companion runs with SHELL_OWNS_CLOCK=1, so it never moves it back.
Presenter mode is on (DEMO_PRESENTER=1): each page shows only the story and folds the rest behind "Show details".
Start with DEMO_PRESENTER=0 to show every page in full.
Python 3.9+ standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load_env(path: Path = ROOT / ".env") -> None:
    """Read KEY=VALUE lines from .env into the environment; a variable already set wins. .env is git-ignored."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"').strip("'")
        if key.strip() and value:
            os.environ.setdefault(key.strip(), value)


load_env()
sys.path.insert(0, str(ROOT / "shell"))
import server as shell  # noqa: E402

PORTS = {"console": 8800, "gift": 8801, "board": 8802, "alex": 8803, "digest": 8804, "intake": 8805}
INTAKE = ROOT / "prototypes" / "intake" / "app.py"
GIFT_DATA = ROOT / "prototypes" / "gift-notice" / "data" / "demo-gifts.json"  # demo-only file; .gitignored folder


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        # Same option the servers use, so a port still cooling down (TIME_WAIT) after a restart counts as free.
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def wait_port(port: int, seconds: float = 15) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if shell.port_open(port):
            return True
        time.sleep(0.2)
    return False


def post(url: str, body: dict, timeout: float = 30):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


class Demo:
    def __init__(self, mock_port: int):
        self.mock_port = mock_port
        self.mock_url = f"http://127.0.0.1:{mock_port}"
        self.data_port = 8788
        if not port_free(self.data_port) or self.data_port == mock_port:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                self.data_port = sock.getsockname()[1]
        self.data_url = f"http://127.0.0.1:{self.data_port}"
        self.mock = None
        self.children = {}  # name -> Popen, apps only

    def spawn(self, args, env=None):
        # A new session keeps Ctrl-C away from the children; this process stops them in order.
        return subprocess.Popen([sys.executable, *args], cwd=ROOT, env={**os.environ, "MOCK_API": self.mock_url,
                                "QWELL_DATA_API": self.data_url, **(env or {})},
                                start_new_session=True)

    def start_mock(self):
        self.mock = self.spawn(["mock-api/server.py", "--port", str(self.mock_port)])
        if not wait_port(self.mock_port):
            raise SystemExit(f"The mock API did not start on port {self.mock_port}.")

    def restart_mock(self) -> str:
        """Called by the console's Restart button and by `run_demo.py --reset`."""
        stop(self.mock)
        for _ in range(50):  # the port is free again once the old server has closed it
            if port_free(self.mock_port):
                break
            time.sleep(0.1)
        self.start_mock()
        try:
            post(f"http://127.0.0.1:{PORTS['gift']}/api/reset", {}, timeout=5)
            gifts = " Gift notice emptied."
        except OSError:
            gifts = " Gift notice not reset (not answering): press its Reset all."
        return f"Mock API restarted: clock at Nov 2, 9:00 am; outbox and assignments empty.{gifts}"

    def start_apps(self, with_intake: bool):
        m, p = self.mock_url, PORTS
        self.children["data"] = self.spawn(["-m", "app.api", "--port", str(self.data_port), "--mock", m],
                                           env={"QWELL_LOCAL_DIR": str(ROOT / ".local" / "console")})
        if not wait_port(self.data_port) or self.children["data"].poll() is not None:
            raise SystemExit(f"Data API did not start on port {self.data_port}.")
        print(f"Data API      {self.data_url}")
        self.children["gift"] = self.spawn(["prototypes/gift-notice/app.py", "--port", str(p["gift"]),
                                            "--data", str(GIFT_DATA)])
        self.children["board"] = self.spawn(["prototypes/next-step-board/app.py", "--port", str(p["board"]), "--mock", m])
        self.children["alex"] = self.spawn(["prototypes/alex-companion/app.py", "--port", str(p["alex"]), "--api", m],
                                           env={"SHELL_OWNS_CLOCK": "1"})
        self.children["digest"] = self.spawn(["prototypes/monday-digest/digest.py", "--serve", "--port", str(p["digest"]),
                                              "--api", m])
        if with_intake:
            self.children["intake"] = self.spawn([str(INTAKE.relative_to(ROOT)), "--port", str(p["intake"]), "--mock", m])

    def stop_all(self):
        for proc in list(self.children.values()) + [self.mock]:
            stop(proc)


def stop(proc):
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def main():
    ap = argparse.ArgumentParser(description="Start the mock API, the prototypes and the demo console.")
    ap.add_argument("--mock-port", type=int, default=8787, help="mock API port (default 8787)")
    ap.add_argument("--reset", action="store_true",
                    help="restart the mock of a demo already running (clock to Nov 2, outbox empty), then exit")
    a = ap.parse_args()
    sys.stdout.reconfigure(line_buffering=True)  # live output when piped to a log

    if a.reset:
        try:
            out = post(f"http://127.0.0.1:{PORTS['console']}/api/restart", {})
        except OSError as ex:
            raise SystemExit(f"No demo console answering on port {PORTS['console']} ({ex}). Start run_demo.py first.")
        print(out.get("note") or out)
        return

    os.environ.setdefault("DEMO_PRESENTER", "1")  # read by the console here and by every app it spawns
    with_intake = INTAKE.exists()
    wanted = {"mock API": a.mock_port, **{k: v for k, v in PORTS.items() if k != "intake" or with_intake}}
    busy = [f"{name} port {port}" for name, port in wanted.items() if not port_free(port)]
    if busy:
        raise SystemExit("Port in use, nothing started: " + ", ".join(busy)
                         + ". Stop what holds it, or use --mock-port for the mock.")

    demo = Demo(a.mock_port)
    stopping = threading.Event()

    def on_signal(signum, frame):
        stopping.set()

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)
    try:
        demo.start_mock()
        demo.start_apps(with_intake)
        apps = {k: PORTS[k] for k in ("gift", "board", "alex", "digest")}
        if with_intake:
            apps["intake"] = PORTS["intake"]
        console = shell.make_server(PORTS["console"], demo.mock_url, apps, demo.restart_mock)
        threading.Thread(target=console.serve_forever, daemon=True).start()

        names = {"console": "Demo console (start here)", "gift": "Gift notice", "board": "Next-step board",
                 "alex": "Alex companion", "digest": "Monday digest", "intake": "Intake"}
        print(f"\nMock API      {demo.mock_url}  (clock starts Nov 2, 9:00 am)")
        for key in ["console", *apps]:
            ok = wait_port(PORTS[key])
            print(f"{names[key]:<26} http://127.0.0.1:{PORTS[key]}/" + ("" if ok else "  NOT ANSWERING"))
        if not with_intake:
            print("Intake: prototypes/intake/app.py not found; step 6 is disabled.")
        print("\nCtrl-C stops everything. `python run_demo.py --reset` in another terminal restarts the mock.")

        while not stopping.wait(1):
            for name, proc in demo.children.items():
                if proc.returncode is None and proc.poll() is not None:
                    print(f"{name} exited with code {proc.returncode}; the rest keeps running.")
    finally:
        print("\nStopping...")
        demo.stop_all()


if __name__ == "__main__":
    main()

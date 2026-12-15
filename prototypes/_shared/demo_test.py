"""Run a private data API beside a prototype's own temporary mock."""
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path


def start_data_api(test_case, mock, client):
    """Point the exact client imported by this prototype at its own server."""
    root = Path(__file__).resolve().parents[2]
    tmp = tempfile.TemporaryDirectory()
    test_case.addClassCleanup(tmp.cleanup)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    proc = subprocess.Popen([sys.executable, "-m", "app.api", "--port", str(port), "--mock", mock.base],
                            cwd=root, env=dict(os.environ, QWELL_LOCAL_DIR=tmp.name), stdout=subprocess.DEVNULL)
    test_case.addClassCleanup(proc.wait, 5)
    test_case.addClassCleanup(proc.terminate)
    test_case.addClassCleanup(setattr, client, "BASE", client.BASE)
    client.BASE = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            with urllib.request.urlopen(client.BASE + "/health", timeout=1):
                return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError("test data API did not start")

"""Common HTTP boundary for the five loopback services. No vault access."""
import csv
import json
import os
import re
from functools import lru_cache
from http.server import BaseHTTPRequestHandler
from pathlib import Path

DEFAULT_ORIGINS = ",".join(f"http://{host}:{port}" for host in ("localhost", "127.0.0.1")
                           for port in (5173, 3000))
OPT_OUT = re.compile(r"unsubscribe|opt[ -]?out|\bstop\b|change what you get", re.I)
AUTOMATION = re.compile("agent|claude|bot|auto", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE = re.compile(r"(?<!\d)(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}(?!\d)")
ZIP = re.compile(r"(?<![$\w])\d{5}(?:-\d{4})?\b(?!\.\d{2}\b)")
PUBLIC_LINES = {"1-866-488-7386", "877-565-8860"}


@lru_cache(maxsize=1)
def surnames():
    path = Path(__file__).resolve().parents[2] / "data/org-ops/volunteer-journey/signups.csv"
    with path.open(encoding="utf-8", newline="") as f:
        names = {r["last_name"] for r in csv.DictReader(f) if r["last_name"]}
    return re.compile(r"\b(?:" + "|".join(map(re.escape, names)) + r")\b", re.I)


def public_text(value):
    """Also cover pasted/edited notices and error messages. Keep public crisis lines."""
    value = EMAIL.sub("[email]", value)
    value = PHONE.sub(lambda m: m[0] if m[0] in PUBLIC_LINES else "[phone]", value)
    # One signup surname is also an ordinary word in the opportunity catalog.
    # Keep task descriptions readable while withholding surname tokens.
    value = value.replace("grant letter", "funding request letter")
    value = value.replace("grant writing", "proposal writing").replace("grant copy", "proposal copy")
    return surnames().sub("[surname]", ZIP.sub("[zip]", value))


def public_data(value):
    if isinstance(value, str):
        return public_text(value)
    if isinstance(value, dict):
        return {k: public_data(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [public_data(v) for v in value]
    return value


def approval_error(actor, body, subject=None):
    if not isinstance(actor, str) or not actor.strip() or AUTOMATION.search(actor):
        return 403, "a_person_must_approve"
    if not isinstance(body, str) or "QWELL" not in body or not OPT_OUT.search(body):
        return 400, "Every message must say it is from QWELL and how to opt out."
    if any(public_text(s) != s for s in (actor, body, subject) if s):
        return 400, "Remove private details and review the draft again."
    return None


class JsonHandler(BaseHTTPRequestHandler):
    def end_headers(self):
        origin = self.headers.get("Origin")
        allowed = os.getenv("QWELL_UI_ORIGINS", DEFAULT_ORIGINS)
        if origin and origin in {s.strip() for s in allowed.split(",")}:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_POST(self):
        self.send_json(405, {"error": "method_not_allowed"})

    def do_OPTIONS(self):
        self.send_response(204)
        self.end_headers()

    def send_json(self, code, body):
        raw = json.dumps(public_data(body), default=str, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(raw)

    def read_json(self, kind=dict):
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 <= length <= 2 * 1024 * 1024:
            raise ValueError
        body = json.loads(self.rfile.read(length)) if length else {}
        if not isinstance(body, kind):
            raise ValueError
        return body

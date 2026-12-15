#!/usr/bin/env python3
"""A read-mostly mock of the GREATER API, serving the synthetic data in ../data.

Standard library only (Python 3.9+). Nothing here talks to a real QWELL system.

    python mock-api/server.py            # http://127.0.0.1:8787
    python mock-api/server.py --port 9000
    python mock-api/server.py --code-seconds 30   # codes expire after 30 s, to demo expiry

Field names follow the real app's API contract (snake_case), so code written
against this mock is close to code that would work against the real API.
The redemption endpoints keep state in memory and reset when the server restarts.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import secrets
import sys
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

DATA = Path(__file__).resolve().parent.parent / "data"
CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"  # no 0/O/1/I, like the app
# Reward codes are read aloud and shown at a counter, so skip any that spell a slur or
# something crude. The alphabet has no I, O, 0 or 1, so words that need those can't occur.
BLOCKED_IN_CODES = (  # same list as tools/generate_data.py
    "FAG", "FGT", "DYK", "TRNY", "TRAP", "SHEM", "KKK", "NAZ", "NGR", "NGA", "KYK", "SPAZ",
    "CUNT", "CNT", "FUK", "FCK", "FUC", "FKN", "STFU", "WTF", "DTF", "CUM", "SEX", "XXX",
    "TWAT", "SLUT", "WHR", "RAPE", "ANAL", "PUSS", "WANK", "JEW", "GAY", "HATE", "H8", "KYS",
    "DEAD", "GUN", "666", "69", "420",
)
REDEEM_SECONDS = 15 * 60  # change with --code-seconds to demo expiry quickly


def _csv(rel):
    with (DATA / rel).open(encoding="utf-8") as f:
        out = []
        for r in csv.DictReader(f):
            out.append({k: _coerce(v) for k, v in r.items()})
        return out


def _coerce(v: str):
    if v == "":
        return None
    if v in ("True", "False"):
        return v == "True"
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    if re.fullmatch(r"-?\d+\.\d+", v):
        return float(v)
    return v


def _json(rel):
    return json.loads((DATA / rel).read_text(encoding="utf-8"))


PLACES = _json("shared/places.json")
REWARDS = _json("shared/rewards.json")
STATS = {s["place_id"]: s for s in _json("impact/place_vouch_stats.json")}
PLACE_BY_ID = {p["id"]: p for p in PLACES}
REWARD_BY_ID = {r["id"]: r for r in REWARDS}
PARTNER_MONTHLY = _csv("impact/partner_monthly.csv")
ORG_DAILY = _csv("impact/org_metrics_daily.csv")
SPONSORS = {s["sponsor_id"]: s for s in _csv("shared/sponsors.csv")}
SPONSOR_MONTHLY = _csv("impact/sponsor_monthly.csv")
EVENTS = _csv("impact/events.csv")
for _e in EVENTS:
    _e["sponsor_ids"] = [x for x in str(_e["sponsor_ids"] or "").split(";") if x]

# In-memory redemptions for the privacy track. Only the code, reward and times are
# kept: no member identity is stored or returned by any endpoint.
REDEMPTIONS: dict[str, dict] = {}
LOCK = threading.Lock()


def now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def reward_view(r):
    p = PLACE_BY_ID.get(r["place_id"], {})
    return {**r, "places": {"name": p.get("name")}}


def expire_old():
    t = now()
    for r in REDEMPTIONS.values():
        if r["status"] == "active" and dt.datetime.fromisoformat(r["expires_at"]) <= t:
            r["status"] = "expired"


def new_code():
    while True:
        code = "QW-" + "".join(secrets.choice(CODE_ALPHABET) for _ in range(4))
        if any(w in code[3:] for w in BLOCKED_IN_CODES):
            continue
        if not any(r["code"] == code for r in REDEMPTIONS.values()):  # codes are never reused in the mock
            return code


def staff_view(r):
    """What a cashier sees: enough to hand over the right thing, nothing about the member."""
    rw = REWARD_BY_ID[r["reward_id"]]
    return {"code": r["code"], "status": r["status"], "reward_title": rw["title"], "reward_description": rw["description"],
            "expires_at": r["expires_at"], "used_at": r["used_at"]}


ROUTES = []


def route(method, pattern):
    def deco(fn):
        ROUTES.append((method, re.compile("^" + pattern + "$"), fn))
        return fn
    return deco


@route("GET", r"/")
def index(q, body):
    return 200, {"name": "GREATER mock API (synthetic data)", "endpoints": [f"{m} {p.pattern[1:-1]}" for m, p, _ in ROUTES]}


@route("GET", r"/health")
def health(q, body):
    return 200, {"ok": True}


@route("GET", r"/places")
def list_places(q, body):
    items = PLACES
    if q.get("kind"):
        items = [p for p in items if p["kind"] == q["kind"]]
    if q.get("neighborhood"):
        items = [p for p in items if p["neighborhood"].lower() == q["neighborhood"].lower()]
    if q.get("query"):
        s = q["query"].lower()
        items = [p for p in items if s in p["name"].lower() or s in (p.get("subtype") or "").lower()]
    return 200, items


@route("GET", r"/places/(?P<pid>[0-9a-f-]+)")
def get_place(q, body, pid):
    return (200, PLACE_BY_ID[pid]) if pid in PLACE_BY_ID else (404, {"error": "not_found"})


@route("GET", r"/places/(?P<pid>[0-9a-f-]+)/stats")
def get_stats(q, body, pid):
    return (200, STATS[pid]) if pid in STATS else (404, {"error": "not_found"})


@route("GET", r"/rewards")
def list_rewards(q, body):
    items = [r for r in REWARDS if r["is_active"]]
    if q.get("category"):
        items = [r for r in items if r["category"] == q["category"]]
    if q.get("place_id"):
        items = [r for r in items if r["place_id"] == q["place_id"]]
    return 200, [reward_view(r) for r in items]


@route("GET", r"/rewards/(?P<rid>[0-9a-f-]+)")
def get_reward(q, body, rid):
    return (200, reward_view(REWARD_BY_ID[rid])) if rid in REWARD_BY_ID else (404, {"error": "not_found"})


@route("GET", r"/impact/org/daily")
def org_daily(q, body):
    items = ORG_DAILY
    if q.get("from"):
        items = [r for r in items if r["date"] >= q["from"]]
    if q.get("to"):
        items = [r for r in items if r["date"] <= q["to"]]
    return 200, items


@route("GET", r"/impact/places/(?P<pid>[0-9a-f-]+)/monthly")
def place_monthly(q, body, pid):
    if pid not in PLACE_BY_ID:
        return 404, {"error": "not_found"}
    return 200, [r for r in PARTNER_MONTHLY if r["place_id"] == pid]


# Impact endpoints show a sponsor's public record only. Contact details live in
# data/shared/sponsors.csv for the fundraising track and are left out here, so an
# impact page can't publish them by accident.
SPONSOR_PUBLIC = ("sponsor_id", "name", "sponsor_type", "tier", "annual_amount_usd", "start_date", "renewal_date", "status", "perks")


def sponsor_view(s):
    return {k: s[k] for k in SPONSOR_PUBLIC}


@route("GET", r"/impact/sponsors")
def list_sponsors(q, body):
    return 200, [sponsor_view(s) for s in SPONSORS.values()]


@route("GET", r"/impact/sponsors/(?P<sid>S\d+)/monthly")
def sponsor_monthly(q, body, sid):
    if sid not in SPONSORS:
        return 404, {"error": "not_found"}
    return 200, {"sponsor": sponsor_view(SPONSORS[sid]), "months": [r for r in SPONSOR_MONTHLY if r["sponsor_id"] == sid],
                 "events": [e for e in EVENTS if sid in e["sponsor_ids"]]}


@route("POST", r"/redemptions")
def create_redemption(q, body):
    """Member side: spend points on a reward and get a 15-minute code. (Points aren't checked in the mock.)"""
    rid = (body or {}).get("reward_id")
    if rid not in REWARD_BY_ID or not REWARD_BY_ID[rid]["is_active"]:
        return 400, {"error": "unknown_or_inactive_reward"}
    with LOCK:
        expire_old()
        t = now()
        red = {"id": secrets.token_hex(8), "reward_id": rid, "place_id": REWARD_BY_ID[rid]["place_id"], "code": new_code(),
               "check_in": bool((body or {}).get("check_in", False)), "status": "active", "created_at": t.isoformat(),
               "expires_at": (t + dt.timedelta(seconds=REDEEM_SECONDS)).isoformat(), "used_at": None}
        REDEMPTIONS[red["id"]] = red
    return 201, {**red, "rewards": reward_view(REWARD_BY_ID[rid])}


@route("POST", r"/redemptions/(?P<red_id>[0-9a-f]+)/cancel")
def cancel_redemption(q, body, red_id):
    with LOCK:
        expire_old()
        r = REDEMPTIONS.get(red_id)
        if not r:
            return 404, {"error": "not_found"}
        if r["status"] != "active":
            return 409, {"error": f"already_{r['status']}"}
        r["status"] = "cancelled"
        return 200, r


CODE_FORMAT = re.compile(r"^QW-[A-Z0-9]{4}$")


def _find_code(pid, code):
    """Codes are matched without regard to case, spaces or the dash. Anything that isn't
    a code issued at this place, including a badly typed one, is simply unknown."""
    flat = re.sub(r"[\s-]", "", code).upper()
    code = f"{flat[:2]}-{flat[2:]}"
    if not CODE_FORMAT.match(code):
        return None
    return next((r for r in REDEMPTIONS.values() if r["code"] == code and r["place_id"] == pid), None)


@route("GET", r"/staff/places/(?P<pid>[0-9a-f-]+)/codes/(?P<code>[^/]+)")
def staff_check(q, body, pid, code):
    """Counter side: check a code at one place. A code from another place looks the same as an unknown code."""
    with LOCK:
        expire_old()
        r = _find_code(pid, code)
        return (200, staff_view(r)) if r else (404, {"error": "unknown_code"})


@route("POST", r"/staff/places/(?P<pid>[0-9a-f-]+)/codes/(?P<code>[^/]+)/redeem")
def staff_redeem(q, body, pid, code):
    with LOCK:
        expire_old()
        r = _find_code(pid, code)
        if not r:
            return 404, {"error": "unknown_code"}
        if r["status"] != "active":
            return 409, {"error": f"already_{r['status']}", **staff_view(r)}
        r["status"], r["used_at"] = "used", now().isoformat()
        return 200, staff_view(r)



def _load_extensions():
    """Each mock-api/ext/*.py has register(route, ctx) and adds its own endpoints.
    Core routes are registered first, so an extension can't shadow them."""
    import importlib.util
    import os
    # "clock" is the shared scenario time (America/Chicago), separate from the wall clock.
    # The story extension moves it; any extension may read ctx["clock"]["now"].
    ctx = {"DATA": DATA, "csv": _csv, "json": _json, "now": now, "LOCK": LOCK,
           "clock": {"now": "2026-11-02T09:00:00-06:00", "start": "2026-11-02T09:00:00-06:00"}}
    only = os.environ.get("MOCK_EXT_ONLY")  # load just one extension (for testing it alone)
    for path in sorted((Path(__file__).resolve().parent / "ext").glob("*.py")):
        if path.name.startswith("_") or (only and path.stem != only):
            continue
        spec = importlib.util.spec_from_file_location("ext_" + path.stem, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.register(route, ctx)


_load_extensions()

class Handler(BaseHTTPRequestHandler):
    server_version = "GreaterMock/1.0"

    def _send(self, status, payload):
        data = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _dispatch(self, method):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        body = None
        if method == "POST":
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n < 0:
                return self._send(400, {"error": "bad_content_length"})
            if n > 10_000:
                return self._send(413, {"error": "body_too_large"})
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                return self._send(400, {"error": "invalid_json"})
            if not isinstance(body, dict):
                return self._send(400, {"error": "body_must_be_a_json_object"})
        path = unquote(url.path).rstrip("/") or "/"
        allowed = False
        for m, pat, fn in ROUTES:
            mt = pat.match(path)
            if mt and m != method:
                allowed = True
            if m == method and mt:
                try:
                    status, payload = fn(q, body, **mt.groupdict())
                except Exception as e:  # keep the server up mid-demo; say what broke
                    print(f"error in {fn.__name__}: {type(e).__name__}: {e}", file=sys.stderr)
                    status, payload = 500, {"error": "server_error"}
                return self._send(status, payload)
        if allowed:
            return self._send(405, {"error": "method_not_allowed"})
        self._send(404, {"error": "no_such_endpoint", "see": "/"})

    def do_GET(self):
        self._dispatch("GET")

    def do_HEAD(self):
        self._dispatch("GET")

    def do_PUT(self):
        self._send(405, {"error": "method_not_allowed"})

    do_PATCH = do_DELETE = do_PUT

    def do_POST(self):
        self._dispatch("POST")

    def log_message(self, fmt, *args):  # keep the console quiet; no client IPs are printed
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--code-seconds", type=int, default=15 * 60, help="how long a redemption code lasts (default 900)")
    a = ap.parse_args()
    global REDEEM_SECONDS
    REDEEM_SECONDS = a.code_seconds
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print(f"GREATER mock API on http://{a.host}:{a.port}  (synthetic data, {len(PLACES)} places, {len(REWARDS)} rewards)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

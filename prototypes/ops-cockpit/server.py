"""
prototypes/ops-cockpit/server.py — the cockpit web server (standard library + psycopg2).
======================================================================================

RUN (from the repo root, after `bash db/setup.sh`):
    python3 prototypes/ops-cockpit/server.py            # http://127.0.0.1:8810
    PORT=8811 python3 prototypes/ops-cockpit/server.py  # if 8810 is taken

ROUTES
    GET  /                          the cockpit page (static/index.html)
    GET  /design-system/...         the team's design-system files (same origin for its buttons)
    GET  /api/state?thread=T-..     roles (who is active), the thread, inter-agent messages,
                                    assignments, findings, audit tail. Polled every ~2.5 s.
    POST /api/discussion/start      "Start discussion with Chief of Staff": opens a new thread
    POST /api/chat                  {thread, message} -> the chief_of_staff plans + spawns roles
    POST /api/send-to-chief         {record_key, view, context, thread?} -> the record opens (or joins) a
                                    chief_of_staff discussion thread (audited agent_message rows)
    POST /api/send-to-operations    {record_key, view, context} -> an assignment for operations,
                                    created by the chief_of_staff (the only role that delegates)
    POST /api/curate                one curation run now, as operations
    POST /api/alex/run              the operations agent runs Alex's journey autonomously
                                    (escalates only fraud alerts + a final-approval summary)
    POST /api/escalations/<id>/decide  {decision: approved|rejected, by} -> a person's decision

Every DB call logs in as a specific role (db.py); RLS decides what it may write; every write
is audited. Binds to 127.0.0.1 only. Nothing is ever sent anywhere.
"""
from __future__ import annotations

import json
import mimetypes
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import alex_agent  # noqa: E402
import curator  # noqa: E402
from db import ROLES, query  # noqa: E402
from roles import REVIEW_THREAD, ROLE_INFO, ChiefOfStaff  # noqa: E402

REPO = HERE.parents[1]
COS = ChiefOfStaff()
CURATE_EVERY = int(os.environ.get("OPS_CURATE_EVERY", "3600"))   # hourly by default; 0 = off
LOCK = threading.Lock()   # one chief_of_staff request at a time, so assignment order stays readable


def state(thread: str) -> dict:
    """Everything the cockpit shows, read as chief_of_staff (full read, per RLS)."""
    r = "chief_of_staff"
    recent = query(r, "SELECT actor_role, max(ts) AS last FROM audit_log WHERE actor_role = ANY(%s) GROUP BY 1",
                   (list(ROLES),))
    last = {x["actor_role"]: x["last"] for x in recent}
    newest = max(last.values(), default=None)
    roles = [{"role": k, "about": ROLE_INFO[k], "last_write": last.get(k),
              "active": bool(newest and last.get(k) == newest)} for k in ROLES]
    return {
        "roles": roles,
        "thread": query(r, "SELECT id, ts, from_role, to_role, body FROM agent_message WHERE thread_id = %s "
                           "AND (from_role = 'ops_lead' OR to_role = 'ops_lead') ORDER BY id", (thread,)) if thread else [],
        "messages": query(r, "SELECT id, ts, thread_id, from_role, to_role, body FROM agent_message "
                             "WHERE from_role <> 'ops_lead' AND to_role <> 'ops_lead' ORDER BY id DESC LIMIT 40"),
        "assignments": query(r, "SELECT id, assigned_role, task, status, created_by_role FROM assignment "
                                "ORDER BY id DESC LIMIT 15"),
        "findings": query(r, "SELECT id, created_by_role, severity, note FROM finding ORDER BY id DESC LIMIT 10"),
        "audit": query(r, "SELECT id, ts, actor_role, action, target_table, target_id FROM audit_log "
                          "ORDER BY id DESC LIMIT 15"),
        "review_thread": REVIEW_THREAD,
        "escalations": query(r, "SELECT id, uri_or_text AS context, meta->>'trigger' AS trigger, "
                                "meta->>'status' AS status, meta->>'run_id' AS run_id, meta->>'summary' AS summary, "
                                "meta->>'decided_by' AS decided_by FROM artifact WHERE kind = 'escalation' "
                                "AND meta ? 'trigger' ORDER BY (meta->>'status' = 'pending') DESC, id DESC LIMIT 12"),
    }


class Handler(BaseHTTPRequestHandler):
    def _json(self, code: int, obj) -> None:
        data = json.dumps(obj, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _file(self, path: Path) -> None:
        if not path.is_file():
            return self._json(404, {"error": "not found"})
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            return {}

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/":
            return self._file(HERE / "static" / "index.html")
        if url.path.startswith("/design-system/"):
            target = (REPO / url.path.lstrip("/")).resolve()
            if REPO / "design-system" in target.parents:          # no path traversal
                return self._file(target)
            return self._json(404, {"error": "not found"})
        if url.path == "/api/state":
            return self._json(200, state(parse_qs(url.query).get("thread", [""])[0]))
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        body = self._body()
        try:
            with LOCK:
                if path == "/api/discussion/start":
                    return self._json(200, COS.start_discussion())
                if path == "/api/chat":
                    msg = (body.get("message") or "").strip()
                    if not msg:
                        return self._json(400, {"error": "empty message"})
                    return self._json(200, COS.handle(msg[:4000], body.get("thread") or "T-default"))
                if path == "/api/send-to-chief":
                    key = (body.get("record_key") or "").strip()
                    if not key:
                        return self._json(400, {"error": "record_key required"})
                    return self._json(200, COS.receive_record(key, body.get("view") or "data viewer",
                                                              body.get("context") or "", body.get("thread") or None))
                if path == "/api/send-to-operations":
                    key = (body.get("record_key") or "").strip()
                    if not key:
                        return self._json(400, {"error": "record_key required"})
                    aid = COS.send_to_operations(key, body.get("view") or "cockpit", body.get("context") or "")
                    return self._json(200, {"assignment_id": aid, "assigned_role": "operations"})
                if path == "/api/alex/run":
                    return self._json(200, alex_agent.run())
                if path.startswith("/api/escalations/") and path.endswith("/decide"):
                    eid = int(path.split("/")[3])
                    return self._json(200, COS.decide(eid, body.get("decision", ""), body.get("by") or "ops lead"))
                if path == "/api/curate":
                    return self._json(200, curator.run())
        except Exception as exc:                                     # show refusals instead of hiding them
            return self._json(500, {"error": str(exc).splitlines()[0]})
        return self._json(404, {"error": "not found"})

    def log_message(self, fmt, *args):
        pass


def _hourly_curation() -> None:
    while CURATE_EVERY > 0:
        time.sleep(CURATE_EVERY)
        try:
            print("curation run", curator.run(), flush=True)
        except Exception as exc:                                     # keep the server up; say why
            print("curation failed:", exc, flush=True)


def main() -> None:
    port = int(os.environ.get("PORT", "8810"))
    threading.Thread(target=_hourly_curation, daemon=True).start()
    print(f"QWELL ops cockpit on http://127.0.0.1:{port}  (curation every {CURATE_EVERY}s as operations; Ctrl-C stops)")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()

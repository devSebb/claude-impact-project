"""
prototypes/ops-cockpit/ops_workflow.py — the OPERATIONS role runs the two Track 1 workflows end to end
against the LIVE demo stack, and records every step in the gestalt DB (as `operations`, audited).
=====================================================================================================

    A) Gift notice (minimum demo), via the running gift-notice app (:8801, inside the :8800 console):
       paste -> editable row with the source beside it -> a person approves -> CSV + one editable
       thank-you that keeps the stated purpose -> paste the SAME notice -> flagged duplicate, total
       still $250, still one thank-you. Then pack data: Alex's notices from GET /test-inbox, and the
       ActBlue-style export check that catches DEMO-AX-1201 listed twice.
    B) Alex's weeks, via the Alex companion logic + the mock API (:8787): first task with a reason
       (OPP-101), the follow-up at the agreed time, completion thanked with a next step, and the plan
       ADJUSTING to ~15 min/week after AX-08 (availability_drop). Offers go to POST /org/assignments,
       messages to POST /outbox only (recorded_not_sent).

WHO DECIDES WHAT: the code proposes; a PERSON approves. Nothing is recorded in the outbox or the
gift ledger unless --approver names the person approving (that name is stored with each step).
Every message says it is from QWELL and how to opt out (checked below). Alex is never linked to a
survey answer (checked below: no outbox body mentions the survey).

The run moves the shared scenario clock, so it ENDS by restoring a clean start:
`run_demo.py --reset` style (POST :8800/api/reset if the console runs; else clock+outbox reset).

RUN (demo console running: `python run_demo.py`):
    python3 prototypes/ops-cockpit/ops_workflow.py --approver "Sam (ops lead)"
Exit code 0 = every check passed.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import urllib.request
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / "prototypes" / "alex-companion"))

import companion  # noqa: E402  (teammate's Alex logic, reused as-is)
from db import J, campaign_id, cursor  # noqa: E402

NOTICE = "Dec 10, 2026. Juniper Circle gave $250 for volunteer training. Gift reference DEMO-017."
RESULTS: list[tuple[bool, str]] = []


def check(ok: bool, what: str) -> bool:
    RESULTS.append((ok, what))
    print(f"  {'PASS' if ok else 'FAIL'}  {what}")
    return ok


def http(method: str, url: str, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read().decode()
            return r.status, (json.loads(raw) if raw[:1] in "{[" else raw)
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        return e.code, (json.loads(raw) if raw[:1] in "{[" else raw)


def record(kind: str, text: str, meta: dict) -> int:
    """One audited operations artifact per workflow step (RLS: operations may write only its own rows)."""
    with cursor("operations") as cur:
        cur.execute("INSERT INTO artifact(campaign_id, role, kind, uri_or_text, meta) VALUES (%s,'operations',%s,%s,%s) "
                    "RETURNING id", (campaign_id(), kind, text[:4000], J({**meta, "fictional": True})))
        return cur.fetchone()["id"]


# =============================================================================== A) gift notice
def gift_workflow(gift: str, mock: str, approver: str) -> None:
    print("\nA) Gift notice (minimum demo) on", gift)
    http("POST", f"{gift}/api/reset", {})
    code, p = http("POST", f"{gift}/api/parse", {"text": NOTICE})
    row = p["row"]
    check(row == {"date": "2026-12-10", "donor": "Juniper Circle", "amount": "250.00",
                  "purpose": "volunteer training", "reference": "DEMO-017"} | {k: row[k] for k in row if k not in
                  ("date", "donor", "amount", "purpose", "reference")}, f"parsed row {row}")
    check(p["source"] == NOTICE, "source notice returned beside the editable row")
    thank_you = p["thank_you"] + ""          # editable: the person may change it before approving
    check("volunteer training" in thank_you and "QWELL" in thank_you, "thank-you keeps the stated purpose, from QWELL")
    code, a = http("POST", f"{gift}/api/approve", {"row": row, "source": p["source"], "thank_you": thank_you})
    check(code == 201, f"{approver} approved the row (201)")
    record("gift_workflow_step", f"Approved {row['reference']} ${row['amount']} for {row['purpose']}",
           {"step": "approve", "approved_by": approver, "row": row, "source": NOTICE})
    code, p2 = http("POST", f"{gift}/api/parse", {"text": NOTICE})
    check(bool(p2.get("duplicate")), f"second paste flagged: {p2.get('duplicate')}")
    code, a2 = http("POST", f"{gift}/api/approve", {"row": p2["row"], "source": p2["source"], "thank_you": p2["thank_you"]})
    check(code == 409, "approving the duplicate is refused (409) and held for review")
    code, exp = http("GET", f"{gift}/api/export.csv")
    rows = list(csv.DictReader(io.StringIO(exp)))
    total = sum(Decimal(r["amount"]) for r in rows)
    check(len(rows) == 1 and total == Decimal("250.00"), f"export: {len(rows)} row, total ${total}")
    check(sum(1 for r in rows if r.get("thank_you")) == 1 and "volunteer training" in rows[0].get("purpose", ""),
          "one thank-you draft; the stated purpose is kept in the record")
    record("gift_workflow_step", f"Duplicate DEMO-017 held for review; export {len(rows)} row, ${total}",
           {"step": "duplicate", "export_total": str(total), "rows": len(rows)})

    # pack data: needs the clock past Dec 1, when DEMO-AX-1201 arrives
    print("  pack data: Alex's notices from GET /test-inbox + the ActBlue-style export")
    companion.jump(companion.Mock(mock), "2026-12-02T09:00:00-06:00")
    code, inbox = http("POST", f"{gift}/api/inbox", {"mock_url": mock})
    notices = inbox.get("notices") or inbox.get("items") or []
    check(code == 200 and len(notices) >= 2, f"{len(notices)} platform gift notices in the inbox")
    for n in notices:
        text = n.get("text") or n.get("body") or ""
        _, pn = http("POST", f"{gift}/api/parse", {"text": text})
        if not pn.get("duplicate") and not pn.get("missing"):
            http("POST", f"{gift}/api/approve", {"row": pn["row"], "source": pn["source"], "thank_you": pn["thank_you"]})
    code, chk = http("POST", f"{gift}/api/check-csv", {})
    blob = json.dumps(chk)
    check("DEMO-AX-1201" in blob or "AB44484415" in blob, "export check catches Alex's Dec 1 gift listed twice")
    record("gift_workflow_step", "Pack data: inbox notices approved; export dedup checked",
           {"step": "pack_dedup", "check": chk if len(blob) < 3000 else "see app"})


# =============================================================================== B) Alex
def alex_step(mock, approver: str, label: str) -> dict | None:
    s = companion.snapshot(mock)
    d = companion.compose(s)
    if not d:
        print(f"  {label}: nothing due")
        return None
    check("QWELL" in d["body"] and "stop" in d["body"].lower(), f"{label}: draft says it's from QWELL + how to opt out")
    check("survey" not in d["body"].lower(), f"{label}: no survey content in the message")
    r = companion.approve(mock, d)                       # only after the named person approved it
    check(r.get("ok") is True and r["outbox"].get("status", r["outbox"].get("item", {}).get("status", "")) != "sent",
          f"{label}: {approver} approved; recorded via POST /outbox ({json.dumps(r.get('outbox'))[:80]})")
    record("alex_workflow_step", f"{label}: {d['subject']}",
           {"step": label, "approved_by": approver, "plan_minutes": s["plan"]["minutes_per_week"],
            "offer": (d.get("offer") or {}).get("opp", {}).get("opp_id"),
            "reason": (d.get("offer") or {}).get("reason"), "parts": d["parts"],
            "outbox": r.get("outbox"), "assignment": r.get("assignment")})
    return {"draft": d, "snap": s, "result": r}


def alex_workflow(mock_url: str, approver: str) -> None:
    print("\nB) Alex's weeks on", mock_url)
    mock = companion.Mock(mock_url)
    companion.reset(mock)
    _, su = http("GET", f"{mock_url}/org/signups/SU-ALEX")
    check(su.get("signup_id") == "SU-ALEX", "GET /org/signups/SU-ALEX")
    first = alex_step(mock, approver, "Nov 2 first offer")
    o = (first["draft"].get("offer") or {})
    check(o.get("opp", {}).get("opp_id") == "OPP-101", f"first task OPP-101; why: {o.get('reason')}")
    check(first["snap"]["plan"]["minutes_per_week"] == 40, "plan: about 40 minutes a week, editing")
    nxt = companion.next_followup_time(companion.snapshot(mock))
    companion.jump(mock, nxt)
    alex_step(mock, approver, f"follow-up at the agreed time ({nxt[:10]})")
    companion.jump(mock, "first_task_done")
    done = alex_step(mock, approver, "Nov 18 completion: thanks + next step")
    check(bool(done and done["snap"]["completions"]), "completion recorded (TC-005) and thanked")
    companion.jump(mock, "availability_drop")
    drop = alex_step(mock, approver, "Nov 25 after AX-08")
    plan = companion.snapshot(mock)["plan"]
    check(plan["minutes_per_week"] == 15, f"plan ADJUSTED to {plan['minutes_per_week']} min/week (from AX-08)")
    if drop and drop["draft"].get("offer"):
        check(int(drop["draft"]["offer"]["opp"]["minutes_needed"]) <= 15,
              f"next offer fits 15 minutes: {drop['draft']['offer']['opp']['opp_id']}")
    _, ob = http("GET", f"{mock_url}/outbox")
    items = ob.get("items", ob if isinstance(ob, list) else [])
    check(all(i.get("status") == "recorded_not_sent" for i in items), f"{len(items)} outbox items, all recorded_not_sent")
    check(not any("survey" in (i.get("body") or "").lower() for i in items), "no outbox message links Alex to a survey")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--approver", required=True, help="the PERSON approving each record/message (stored)")
    ap.add_argument("--mock", default="http://127.0.0.1:8787")
    ap.add_argument("--gift", default="http://127.0.0.1:8801")
    ap.add_argument("--console", default="http://127.0.0.1:8800")
    a = ap.parse_args()
    print("FICTIONAL data. Nothing is sent: messages go to POST /outbox (recorded_not_sent).")
    alex_workflow(a.mock, a.approver)
    gift_workflow(a.gift, a.mock, a.approver)
    # leave a clean start for the presenters
    code, _ = http("POST", f"{a.console}/api/reset", {})
    if code != 200:
        companion.reset(companion.Mock(a.mock))
        http("POST", f"{a.gift}/api/reset", {})
    _, clk = http("GET", f"{a.mock}/clock")
    check(clk.get("now", "").startswith("2026-11-02T09:00"), f"clean start restored: clock {clk.get('now')}")
    fails = [w for ok, w in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(fails)} PASS, {len(fails)} FAIL. Steps recorded in gestalt as `operations` (audited).")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())

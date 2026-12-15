"""
prototypes/ops-cockpit/alex_agent.py — the OPERATIONS agent runs Alex's journey AUTONOMOUSLY.
===========================================================================================

No person approves each step. The agent moves the scenario clock through Alex's weeks and, at
each moment, drafts and records the next action itself (teammate logic: alex-companion/companion.py):

    Nov 2   first task offer with the reason it fits (OPP-101; editing, ~30 of Alex's 40 min/week)
    Nov 9   follow-up at the agreed check-in time
    Nov 18  completion recorded (TC-005), Alex thanked, a next step proposed
    Nov 25  Alex's email AX-08 cuts time to ~15 min/week -> the plan ADJUSTS, next offer fits 15 min

It hands off to a HUMAN only on two triggers, always through the chief_of_staff (the only role that
writes escalations; see roles.ChiefOfStaff.escalate):

    1. FRAUD ALERT    a suspicious, mismatched or duplicate gift/signup, or an anomaly
                      (e.g. Alex's Dec 1 gift DEMO-AX-1201 listed twice in the ActBlue export;
                      an offer longer than Alex's stated time; a message to a non-example address).
                      The affected item is held; the rest of the journey continues.
    2. FINAL APPROVAL before the run is finalized, a short SUMMARY of everything it queued.
                      The run stays "pending_final_approval" until a person approves or rejects it
                      in the cockpit (POST /api/escalations/<id>/decide).

GUARDRAILS: messages are recorded only through POST /outbox (status recorded_not_sent; the mock
never delivers anything). Every message says it is from QWELL + how to opt out, and never mentions
the survey (an anomaly -> fraud alert if it ever did). Synthetic data only. Every step is an
`operations` artifact and every write lands in audit_log.

The run moves the SHARED scenario clock; by default it restores a clean start at the end
(clock Nov 2, empty outbox). The journey itself is kept in the gestalt DB.

RUN:  python3 prototypes/ops-cockpit/alex_agent.py          (or the cockpit's "Run Alex's journey")
"""
from __future__ import annotations

import csv
import json
import re
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / "prototypes" / "alex-companion"))

import companion  # noqa: E402
import metrics  # noqa: E402
from db import J, campaign_id, cursor  # noqa: E402
from roles import ChiefOfStaff, post  # noqa: E402

AGENT = "operations agent (autonomous)"
MOMENTS = [("Nov 2: first offer", None), ("follow-up at the agreed time", "FOLLOWUP"),
           ("Nov 18: completion, thanks, next step", "first_task_done"),
           ("Nov 25: availability drop (AX-08)", "availability_drop")]


def _step(run_id: str, label: str, meta: dict) -> int:
    with cursor("operations") as cur:
        cur.execute("INSERT INTO artifact(campaign_id, role, kind, uri_or_text, meta) VALUES "
                    "(%s,'operations','alex_journey_step',%s,%s) RETURNING id",
                    (campaign_id(), f"{label}: {meta.get('summary', '')}"[:2000],
                     J({**meta, "run_id": run_id, "decided_by": AGENT, "fictional": True})))
        return cur.fetchone()["id"]


def fraud_scan() -> list[dict]:
    """Duplicate/mismatched gifts and signups for Alex, from the pack files. Each item -> FRAUD ALERT."""
    alerts = []
    with open(metrics.EXPORTS / "actblue_charities_export.csv", newline="", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["donor_email"].lower() == companion.ALEX_EMAIL]
    seen = {}
    for i, r in enumerate(rows):
        if r["receipt_id"] in seen:
            a, b = seen[r["receipt_id"]], r
            diff = [k for k in r if a[k] != b[k]]
            alerts.append({"kind": "duplicate gift", "ref": r["reference_code"],
                           "context": f"ActBlue receipt {r['receipt_id']} ({r['reference_code']}, ${r['amount']} on "
                                      f"{r['date'][:10]}) appears twice; the copies differ only in {', '.join(diff)}. "
                                      "Count it once; no second thank-you until a person confirms."})
        seen[r["receipt_id"]] = r
    with open(metrics.VJ / "signups.csv", newline="", encoding="utf-8") as f:
        sus = [r for r in csv.DictReader(f) if r["email"].lower() == companion.ALEX_EMAIL]
    if len(sus) > 1:
        alerts.append({"kind": "duplicate signup", "ref": ",".join(s["signup_id"] for s in sus),
                       "context": f"Alex appears {len(sus)} times in signups.csv."})
    return alerts


def draft_anomalies(d: dict, plan: dict) -> list[dict]:
    out = []
    offer = (d.get("offer") or {}).get("opp")
    if offer and int(offer["minutes_needed"]) > int(plan["minutes_per_week"]):
        out.append({"kind": "anomaly", "ref": offer["opp_id"],
                    "context": f"Offer {offer['opp_id']} needs {offer['minutes_needed']} min; Alex offers {plan['minutes_per_week']}."})
    if not re.search(r"@(example\.(org|com|net)|[\w.-]+\.example)$", d["to"].lower()):
        out.append({"kind": "anomaly", "ref": d["to"], "context": "message addressed outside the reserved example domains"})
    if "survey" in d["body"].lower():
        out.append({"kind": "anomaly", "ref": "survey", "context": "draft mentions the survey; Alex must never be linked to a survey answer"})
    if "QWELL" not in d["body"] or "stop" not in d["body"].lower():
        out.append({"kind": "anomaly", "ref": "opt-out", "context": "draft lacks the from-QWELL / opt-out line"})
    return out


def run(mock_url: str = "http://127.0.0.1:8787", restore: bool = True) -> dict:
    cos = ChiefOfStaff()
    run_id = f"AJ-{uuid.uuid4().hex[:6]}"
    thread = f"alex-journey-{run_id}"
    mock = companion.Mock(mock_url)
    companion.reset(mock)
    post("chief_of_staff", "operations", f"Run Alex's journey autonomously ({run_id}). Escalate only on fraud "
         "alerts and for final approval.", thread)
    done, alerts, held = [], [], []

    for a in fraud_scan():                                   # trigger 1, checked up front on Alex's records
        alerts.append(cos.escalate("fraud_alert", run_id, a["context"], {"item": a}, thread))
        held.append(a["ref"])

    for label, target in MOMENTS:
        if target == "FOLLOWUP":
            target = companion.next_followup_time(companion.snapshot(mock))
        if target:
            companion.jump(mock, target)
        s = companion.snapshot(mock)
        d = companion.compose(s)
        if not d:
            _step(run_id, label, {"summary": "nothing due"})
            continue
        bad = draft_anomalies(d, s["plan"])
        if bad:                                              # trigger 1: hold this item, continue the journey
            for b in bad:
                alerts.append(cos.escalate("fraud_alert", run_id, f"{label}: {b['context']}", {"item": b}, thread))
            _step(run_id, label, {"summary": "held for a person (fraud alert)", "draft": d["body"]})
            continue
        r = companion.approve(mock, d)                       # autonomous: assignment + POST /outbox (recorded_not_sent)
        offer = (d.get("offer") or {})
        summary = (f"{d['subject']}" + (f"; offered {offer['opp']['opp_id']} ({offer['opp']['minutes_needed']} min): "
                                        f"{offer['reason']}" if offer else "")
                   + f"; plan {s['plan']['minutes_per_week']} min/week")
        _step(run_id, label, {"summary": summary, "draft": d["body"], "outbox": r.get("outbox"),
                              "assignment": r.get("assignment"), "ok": r.get("ok"), "error": r.get("error"),
                              "plan_minutes": s["plan"]["minutes_per_week"]})
        post("operations", "chief_of_staff", f"{run_id} · {label}: {summary}", thread)
        done.append({"moment": label, "summary": summary, "outbox": (r.get("outbox") or {}).get("id"),
                     "status": (r.get("outbox") or {}).get("status"), "ok": r.get("ok")})

    lines = [f"Alex's journey {run_id} ran on its own (fictional data). {len(done)} messages queued in the outbox "
             f"as recorded_not_sent; nothing was delivered."]
    lines += [f"- {x['moment']}: {x['summary']} [{x['outbox']}]" for x in done]
    if alerts:
        lines.append(f"Fraud alerts raised: {len(alerts)} (held: {', '.join(held) or 'none'}). See the alert cards.")
    lines.append("Approve to finalize the journey; reject to stop it (nothing further is queued).")
    summary = "\n".join(lines)
    final = cos.escalate("final_approval", run_id, "Alex's journey is ready to finalize.",
                         {"summary": summary, "steps": done, "fraud_alerts": alerts}, thread)
    if restore:                                              # clean start for the presenters' console
        companion.reset(mock)
    return {"run_id": run_id, "steps": done, "fraud_alerts": alerts, "final_approval": final, "summary": summary}


if __name__ == "__main__":
    out = run()
    print(out["summary"])
    print("fraud alerts:", out["fraud_alerts"], "final approval escalation:", out["final_approval"])

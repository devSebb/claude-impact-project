"""
prototypes/ops-cockpit/curator.py — the hourly ops curation, run AS the `operations` role.
========================================================================================

Same three passes as the VM's ~/hackathon/gestalt/ops/ops_curator.py (dedup + insights + A/B),
written to the same tables (curation_run, curation_finding, cohort), with two fixes the redteam
found in that script:

  1. DEDUP: it keyed gifts on donor+amount+day but read no day from BetterUnite (`created_at`),
     so every monthly gift from one donor collapsed into a "duplicate" (44 groups). Here the
     rule is metrics.gift_dedup(): same platform id, or same donor+amount+day on BOTH platforms.
  2. A/B: the arms are a stable hash of the person id, but no variant has been delivered. The
     finding says "A/A baseline", never "result".

Every write opens an `operations` connection, so RLS checks it and audit_log records actor =
operations. Cohort rows already present (written earlier by `doer`) are left untouched; only
people missing from the table are added, with the same hash rule, so arms never change.

RUN
    python3 prototypes/ops-cockpit/curator.py          # one run now
    The cockpit server also runs it every OPS_CURATE_EVERY seconds (default 3600 = hourly).
"""
from __future__ import annotations

import hashlib
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import metrics  # noqa: E402
from db import J, cursor, query  # noqa: E402

TREATMENT = "onboarding-welcome-variant"   # same label the VM curator used, so arms stay comparable


def _arm(person_id: str) -> str:
    return "A" if int(hashlib.sha256(person_id.encode()).hexdigest(), 16) % 2 == 0 else "B"


def run() -> dict:
    dedup = metrics.gift_dedup()
    act = metrics._rows(metrics.VJ / "activation_status.csv")
    onb = metrics._rows(metrics.VJ / "onboarding_status.csv")
    su = metrics._rows(metrics.VJ / "signups.csv")
    counts = dict(metrics.activation_on(metrics.SNAPSHOT))
    days = [int(r["days_to_first_task"]) for r in act if r["days_to_first_task"]]
    stuck = metrics.stuck_points()["data"][0]

    # cohort: add only missing people (same stable hash), never rewrite an existing arm
    have = {r["person_id"] for r in query("operations", "SELECT person_id FROM cohort")}
    missing = [r["person_ref"] for r in act if r["person_ref"] not in have]
    with cursor("operations") as cur:
        for pid in missing:
            hit = bool(next((r for r in act if r["person_ref"] == pid))["days_to_first_task"])
            cur.execute("INSERT INTO cohort(person_id, arm, treatment, outcome) VALUES (%s,%s,%s,%s) "
                        "ON CONFLICT (person_id) DO NOTHING",
                        (pid, _arm(pid), TREATMENT, "first_task_within_7d" if hit else "no_first_task_7d"))
    ab = metrics.ab_conversion(query("operations", "SELECT person_id, arm, treatment, outcome FROM cohort"))
    arms = {d["label"]: {"n": d["n"], "first_task_within_7d": d["k"], "share": round(d["rate"], 3)} for d in ab["data"]}

    summary = {
        "curator": "ops-cockpit curator.py (operations)", "as_of": str(metrics.SNAPSHOT),
        "duplicates": {"gift_rows": dedup["denominator"]["n"], "duplicate_gift_groups": len(dedup["duplicates"]),
                       "rule": dedup["definition"]},
        "insights": {"status_counts": counts, "never_activated": counts.get("never_activated"),
                     "signups_no_reply": sum(1 for r in su if not r["first_reply_on"]),
                     "median_days_to_first_task": statistics.median(days) if days else None,
                     "n_with_first_task": len(days), "biggest_wait": stuck["label"]},
        "ab": {"treatment": TREATMENT, "arms": arms, "two_proportion_p": ab["p_value"],
               "verdict": "A/A baseline: no variant delivered; underpowered; no winner"},
    }
    findings = [("dup", f"gift:{d['platform']}:{d['id']}:line{d['line']}", d) for d in dedup["duplicates"]]
    findings += [("insight", k, {"value": v, "as_of": str(metrics.SNAPSHOT)}) for k, v in summary["insights"].items()]
    findings += [("ab", f"ab_test:{TREATMENT}", {**summary["ab"], "per_arm_n": {k: v["n"] for k, v in arms.items()}})]
    with cursor("operations") as cur:
        cur.execute("INSERT INTO curation_run(summary) VALUES (%s) RETURNING id", (J(summary),))
        run_id = cur.fetchone()["id"]
        for kind, subject, detail in findings:
            cur.execute("INSERT INTO curation_finding(run_id, kind, subject, detail) VALUES (%s,%s,%s,%s) "
                        "ON CONFLICT (run_id, kind, subject) DO NOTHING", (run_id, kind, subject[:300], J(detail)))
    return {"run_id": run_id, "duplicates": len(dedup["duplicates"]), "insights": len(summary["insights"]),
            "ab_arms": {k: v["n"] for k, v in arms.items()}, "cohort_added": len(missing)}


if __name__ == "__main__":
    print(run())

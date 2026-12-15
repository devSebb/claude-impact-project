"""
prototypes/ops-cockpit/metrics.py — every number the cockpit shows, recomputed from the pack data.
==================================================================================================

RULE: nothing on screen is typed in by hand. Each function here reads the synthetic pack files
(``data/`` at the repo root; override with OPS_DATA) and returns a FIGURE SPEC: a plain dict the
browser draws as an SVG chart (never an image). Every spec carries, by contract:

    title, subtitle   what the chart says, in one line each
    as_of             the date the numbers describe (the pack snapshot is the end of 2026-12-13)
    sources           the files (or DB tables) the numbers were computed from
    definition        what is being counted, in words
    denominator       {"n": int, "label": "..."} — what every share/percentage is OUT OF
    data              what the chart draws (shape depends on ``kind``)
    table             {"columns": [...], "rows": [[...]]} — the accessible table view of the same numbers
    caveats           honest limits a reader must see (small n, observational, ...)

Kinds the front end draws: "hbar" (funnel, stuck points, dedup), "line" (activation over time),
"ab" (cohort conversion with per-arm n + 95% interval), "tiles" (headline numbers).

Teammates: add a metric by writing one function that returns this shape, then route a phrase to it
in chief.py. Keep the math here and the words in chief.py.
"""
from __future__ import annotations

import csv
import math
import os
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get("OPS_DATA", REPO / "data"))
VJ = DATA / "org-ops" / "volunteer-journey"
EXPORTS = DATA / "fundraising" / "track2" / "platform-exports"
SNAPSHOT = date(2026, 12, 13)          # the pack's snapshot files describe the END of this day
ACTIVE_DAYS = 45                        # same rule as mock-api/ext/org_ops.py
FICTIONAL = "Fictional pack data (Claude Impact Lab)"


def _rows(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _d(s: str) -> date:
    return date.fromisoformat(str(s)[:10])


def _rel(p: Path) -> str:
    try:
        return str(p.relative_to(REPO))
    except ValueError:
        return str(p)


def _pct(n: int, d: int) -> str:
    return f"{(100 * n / d):.0f}%" if d else "n/a"


# --------------------------------------------------------------------------- funnel
FUNNEL_STEPS = [  # (column in onboarding_status.csv, label) in the order of onboarding_steps.json
    (None, "Signed up"),
    ("welcome_reply_on", "Got a welcome reply"),
    ("agreement_sent_on", "Agreement sent"),
    ("agreement_signed_on", "Agreement signed"),
    ("workspace_invite_on", "Workspace invite"),
    ("first_task_offered_on", "First task offered"),
    ("first_task_done_on", "First task done"),
    ("checkin_on", "Check-in after task"),
]


def funnel() -> dict:
    """Volunteer funnel, signup -> first task -> check-in, from onboarding_status.csv."""
    src = VJ / "onboarding_status.csv"
    rows = _rows(src)
    n = len(rows)
    data = []
    for col, label in FUNNEL_STEPS:
        v = n if col is None else sum(1 for r in rows if r[col])
        data.append({"label": label, "value": v, "share": v / n if n else 0})
    done = next(d["value"] for d in data if d["label"] == "First task done")
    return {
        "id": "funnel", "kind": "hbar",
        "title": "Volunteer funnel: signup to first task",
        "subtitle": f"{done} of {n} people ({_pct(done, n)}) have done a first task",
        "as_of": SNAPSHOT.isoformat(), "sources": [_rel(src)],
        "definition": "People with a date recorded for each onboarding step (the six steps in "
                      "onboarding_steps.json). A step counts once its date is filled in.",
        "denominator": {"n": n, "label": "people in onboarding_status.csv (the 84-person pipeline "
                                       "minus 2 withdrawn signups)"},
        "data": data, "value_label": "people",
        "table": {"columns": ["Step", "People", f"Share of {n}"],
                  "rows": [[d["label"], d["value"], _pct(d["value"], n)] for d in data]},
        "caveats": ["Counts people, not tasks. A volunteer who joined another way can skip a step."],
    }


def stuck_points() -> dict:
    """Where people are waiting: first missing onboarding step (stuck_at)."""
    src = VJ / "onboarding_status.csv"
    rows = _rows(src)
    n = len(rows)
    names = {"welcome_reply": "Waiting for a welcome reply", "agreement_signed": "Agreement not signed",
             "workspace_invite": "No workspace invite", "first_task_offered": "No first task offered",
             "first_task_done": "Offered, task not done", "checkin": "No check-in after task",
             "paused": "Paused (by request)", "": "Every step done"}
    c = Counter(r["stuck_at"] for r in rows)
    days = defaultdict(list)
    for r in rows:
        if r["stuck_for_days"]:
            days[r["stuck_at"]].append(int(r["stuck_for_days"]))
    data = [{"label": names.get(k, k), "value": v, "share": v / n,
             "detail": (f"median wait {sorted(days[k])[len(days[k]) // 2]} days" if days[k] else "")}
            for k, v in c.most_common()]
    return {
        "id": "stuck", "kind": "hbar",
        "title": "Where people are stuck in onboarding",
        "subtitle": f"Biggest single wait: {data[0]['label'].lower()} ({data[0]['value']} people)",
        "as_of": SNAPSHOT.isoformat(), "sources": [_rel(src)],
        "definition": "Each person's first onboarding step that is not done yet (stuck_at).",
        "denominator": {"n": n, "label": "people in onboarding_status.csv"},
        "data": data, "value_label": "people",
        "table": {"columns": ["Waiting at", "People", f"Share of {n}", "Typical wait"],
                  "rows": [[d["label"], d["value"], _pct(d["value"], n), d["detail"]] for d in data]},
        "caveats": ["stuck_at is a position, not a judgment; how long is too long is QWELL's call."],
    }


# --------------------------------------------------------------------------- activation over time
def _people():
    """The same population and contribution rule as mock-api/ext/org_ops.py (GET /org/activation)."""
    signups = _rows(VJ / "signups.csv")
    vols = {v["volunteer_id"]: v for v in _rows(DATA / "org-ops" / "volunteers.csv")}
    linked = {r["volunteer_id"] for r in signups if r["volunteer_id"]}
    shifts = defaultdict(list)
    for s in _rows(DATA / "org-ops" / "volunteer_shifts.csv"):
        if s["checked_in"] == "True":
            shifts[s["volunteer_id"]].append(_d(s["date"]))
    comps = defaultdict(list)
    for c in _rows(VJ / "task_completions.csv"):
        comps[c["person_ref"]].append(_d(c["completed_on"]))
    people = [{"ref": r["signup_id"], "signed_up": _d(r["submitted_at"]),
               "submitted_at": datetime.fromisoformat(r["submitted_at"]), "vol": r["volunteer_id"],
               "status": r["status"], "status_updated": _d(r["status_updated"])} for r in signups]
    people += [{"ref": vid, "signed_up": _d(v["joined"]), "submitted_at": None, "vol": vid,
                "status": None, "status_updated": None}
               for vid, v in vols.items() if v["status"] == "new" and vid not in linked]
    return people, shifts, comps


def activation_on(day: date, people=None, shifts=None, comps=None) -> Counter:
    """Counts of active/inactive/never_activated/paused/withdrawn at the END of ``day``."""
    if people is None:
        people, shifts, comps = _people()
    tz = timezone(timedelta(hours=-6 if day >= date(2026, 11, 1) else -5))
    cut = datetime(day.year, day.month, day.day, 23, 59, 59, tzinfo=tz)
    out = Counter()
    for p in people:
        if (p["submitted_at"] > cut) if p["submitted_at"] else (p["signed_up"] > day):
            continue                                  # not signed up yet on that day
        if p["status"] in ("paused", "withdrawn") and p["status_updated"] <= day:
            out[p["status"]] += 1
            continue
        cs = sorted([d for d in shifts.get(p["vol"] or "", []) if p["signed_up"] <= d <= day] +
                    [d for d in comps.get(p["ref"], []) if d <= day])
        if not cs:
            out["never_activated"] += 1
        else:
            out["active" if (day - cs[-1]).days < ACTIVE_DAYS else "inactive"] += 1
    return out


def activation_over_time(start: date = date(2026, 9, 6), end: date = SNAPSHOT) -> dict:
    """Weekly (Sunday) counts of active / inactive / never-activated people."""
    people, shifts, comps = _people()
    days, d = [], start
    while d <= end:
        days.append(d)
        d += timedelta(days=7)
    if days[-1] != end:
        days.append(end)
    counts = [activation_on(x, people, shifts, comps) for x in days]
    keys = [("active", "Active"), ("inactive", "Inactive"), ("never_activated", "Never activated")]
    last = counts[-1]
    total_last = sum(last.values())
    return {
        "id": "activation", "kind": "line",
        "title": "Activation over time",
        "subtitle": f"On {end:%b} {end.day}: {last['never_activated']} of {total_last} people have never "
                    f"contributed; {last['active']} are active",
        "as_of": end.isoformat(),
        "sources": [_rel(VJ / "signups.csv"), _rel(VJ / "task_completions.csv"),
                    _rel(DATA / "org-ops" / "volunteer_shifts.csv"), _rel(DATA / "org-ops" / "volunteers.csv")],
        "definition": f"Active = a contribution (checked-in shift or completed task) in the last {ACTIVE_DAYS} "
                      "days; inactive = contributed before but not since; never activated = no contribution "
                      "yet. Same rule as GET /org/activation.",
        "denominator": {"n": total_last, "label": f"people in the pipeline on {end.isoformat()} "
                                                  "(grows as people sign up; per-date totals in the table)"},
        "data": {"x": [x.isoformat() for x in days],
                 "series": [{"name": label, "values": [c[k] for c in counts]} for k, label in keys]},
        "value_label": "people",
        "table": {"columns": ["Week ending", "Active", "Inactive", "Never activated", "Paused",
                              "Withdrawn", "Pipeline total"],
                  "rows": [[x.isoformat(), c["active"], c["inactive"], c["never_activated"], c["paused"],
                            c["withdrawn"], sum(c.values())] for x, c in zip(days, counts)]},
        "caveats": ["Paused and withdrawn people are in the total but not drawn as lines."],
    }


# --------------------------------------------------------------------------- A/B cohort conversion
def _wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return max(0.0, mid - half), min(1.0, mid + half)


def _two_prop_p(k1, n1, k2, n2):
    if not (n1 and n2):
        return None
    p = (k1 + k2) / (n1 + n2)
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2))
    if se == 0:
        return None
    z = (k1 / n1 - k2 / n2) / se
    return 2 * (1 - 0.5 * (1 + math.erf(abs(z) / math.sqrt(2))))


def ab_conversion(cohort_rows: list[dict]) -> dict:
    """
    A/B cohort conversion from the DB ``cohort`` table (arm per person), with the outcome
    RECOMPUTED from activation_status.csv (first task within 7 days of signing up).
    """
    src = VJ / "activation_status.csv"
    act = {r["person_ref"]: r for r in _rows(src)}
    arms = defaultdict(lambda: {"n": 0, "k": 0})
    mismatched = 0
    treatment = sorted({r["treatment"] for r in cohort_rows if r.get("treatment")}) or ["(none)"]
    for r in cohort_rows:
        a = act.get(r["person_id"])
        if not a:
            continue
        hit = bool(a["days_to_first_task"]) and int(a["days_to_first_task"]) <= 7
        arms[r["arm"]]["n"] += 1
        arms[r["arm"]]["k"] += hit
        if r.get("outcome") and (r["outcome"] == "first_task_within_7d") != hit:
            mismatched += 1
    data = []
    for arm in sorted(arms):
        n, k = arms[arm]["n"], arms[arm]["k"]
        lo, hi = _wilson(k, n)
        data.append({"label": f"Arm {arm}", "n": n, "k": k, "rate": k / n if n else 0, "lo": lo, "hi": hi})
    p = _two_prop_p(data[0]["k"], data[0]["n"], data[1]["k"], data[1]["n"]) if len(data) == 2 else None
    total = sum(d["n"] for d in data)
    return {
        "id": "ab", "kind": "ab",
        "title": "A/B cohort conversion: first task within 7 days",
        "subtitle": "A/A baseline: arms are assigned, but no welcome variant has been sent yet",
        "as_of": SNAPSHOT.isoformat(),
        "sources": ["gestalt DB: cohort (arm per person)", _rel(src)],
        "definition": "Share of each arm who did a first task within 7 days of signing up "
                      "(days_to_first_task <= 7). Bars show the share; whiskers show the 95% interval (Wilson).",
        "denominator": {"n": total, "label": "people with an arm in the cohort table, split per arm (n on each bar)"},
        "data": data, "p_value": p,
        "table": {"columns": ["Arm", "n (people)", "First task in 7 days", "Share", "95% interval"],
                  "rows": [[d["label"], d["n"], d["k"], f"{100 * d['rate']:.1f}%",
                            f"{100 * d['lo']:.1f}% to {100 * d['hi']:.1f}%"] for d in data]},
        "caveats": [
            f"Treatment label in the DB: {', '.join(treatment)}. No variant was delivered, so any gap "
            "between arms is chance. This is a baseline, not a result.",
            (f"Two-proportion p = {p:.2f}: no detectable difference." if p is not None else "p not computable.")
            + f" With about {total // max(len(data), 1)} people per arm and a ~6% base rate, only a very "
              "large effect would show up.",
            f"Outcome recomputed from the data; {mismatched} DB outcome label(s) disagreed with it.",
        ],
    }


# --------------------------------------------------------------------------- gift dedup
def gift_dedup(curator_summary: dict | None = None) -> dict:
    """Duplicate gifts across the two platform exports, by platform id and cross-platform match."""
    ab = _rows(EXPORTS / "actblue_charities_export.csv")
    bu = _rows(EXPORTS / "betterunite_export.csv")
    gifts = [{"platform": "ActBlue", "id": r["receipt_id"], "email": r["donor_email"].lower(),
              "amount": float(r["amount"]), "day": r["date"][:10], "line": i + 2} for i, r in enumerate(ab)]
    gifts += [{"platform": "BetterUnite", "id": r["transaction_id"], "email": r["email"].lower(),
               "amount": float(r["amount_usd"]), "day": r["created_at"][:10], "line": i + 2}
              for i, r in enumerate(bu)]
    seen_id, dups = {}, []
    for g in gifts:                                  # rule 1: same platform id = same gift
        key = (g["platform"], g["id"])
        if key in seen_id:
            dups.append({**g, "rule": "same platform id", "original": seen_id[key]})
        else:
            seen_id[key] = g
    firsts = list(seen_id.values())
    by_match = defaultdict(list)                     # rule 2: same donor+amount+day on BOTH platforms
    for g in firsts:
        by_match[(g["email"], g["amount"], g["day"])].append(g)
    for key, gs in by_match.items():
        if len({g["platform"] for g in gs}) > 1:
            gs = sorted(gs, key=lambda g: g["platform"])
            for g in gs[1:]:
                dups.append({**g, "rule": "same donor, amount and day on both platforms", "original": gs[0]})
    raw = sum(g["amount"] for g in gifts)
    over = sum(d["amount"] for d in dups)
    data = [{"label": "Rows in both exports", "value": len(gifts)},
            {"label": "Duplicate rows", "value": len(dups)},
            {"label": "Unique gifts", "value": len(gifts) - len(dups)}]
    caveats = ["Within one platform a donor's monthly gifts share donor+amount, so donor+amount alone is "
               "NOT a duplicate; the day or the platform id must match too."]
    if curator_summary:
        groups = curator_summary.get("duplicate_gift_groups")
        caveats.append(f"The VM's ops_curator.py run reported {groups} duplicate groups "
                       f"(${curator_summary.get('overcount_from_dupes')} overcount). It keyed on donor+amount+day "
                       "but read no day from BetterUnite (column created_at), so monthly gifts collapsed together. "
                       f"Recomputed here: {len(dups)} duplicates, ${over:,.2f}.")
    return {
        "id": "gift_dedup", "kind": "tiles",
        "title": "Gift duplicates across platform exports",
        "subtitle": f"{len(dups)} duplicate rows found; ${over:,.2f} would have been double-counted",
        "as_of": "2026-12-14 (export files as delivered)",
        "sources": [_rel(EXPORTS / "actblue_charities_export.csv"), _rel(EXPORTS / "betterunite_export.csv")],
        "definition": "A duplicate is (1) the same platform receipt/transaction id seen twice, or (2) the same "
                      "donor email, amount and day appearing on both platforms.",
        "denominator": {"n": len(gifts), "label": f"export rows ({len(ab)} ActBlue + {len(bu)} BetterUnite)"},
        "tiles": [
            {"label": "Export total as delivered", "value": f"${raw:,.2f}", "note": f"{len(gifts)} rows"},
            {"label": "Double-counted", "value": f"${over:,.2f}", "note": f"{len(dups)} duplicate rows"},
            {"label": "Deduplicated total", "value": f"${raw - over:,.2f}", "note": f"{len(gifts) - len(dups)} gifts"},
        ],
        "data": data, "value_label": "rows",
        "duplicates": [{"platform": d["platform"], "id": d["id"], "line": d["line"], "donor": d["email"],
                        "amount": d["amount"], "day": d["day"], "rule": d["rule"],
                        "original": f"{d['original']['platform']} {d['original']['id']} line {d['original']['line']}"}
                       for d in dups],
        "table": {"columns": ["Platform", "Id", "File line", "Donor", "Amount", "Day", "Why it is a duplicate", "Original"],
                  "rows": [[d["platform"], d["id"], d["line"], d["email"], f"${d['amount']:.2f}", d["day"], d["rule"],
                            f"{d['original']['platform']} {d['original']['id']} line {d['original']['line']}"]
                           for d in dups]},
        "caveats": caveats,
    }


# --------------------------------------------------------------------------- never-activated list
def never_activated() -> dict:
    """The never-activated list, longest wait first, with where each person is stuck."""
    act = _rows(VJ / "activation_status.csv")
    onb = {r["person_ref"]: r for r in _rows(VJ / "onboarding_status.csv")}
    rows = []
    for a in act:
        if a["status"] != "never_activated":
            continue
        o = onb.get(a["person_ref"], {})
        rows.append([a["person_ref"], a["signed_up"], (SNAPSHOT - _d(a["signed_up"])).days,
                     o.get("stuck_at", ""), o.get("stuck_note", "")])
    rows.sort(key=lambda r: -r[2])
    n_all = len(act)
    buckets = [("Under 7 days", 0, 6), ("7 to 29 days", 7, 29), ("30 to 59 days", 30, 59), ("60+ days", 60, 10 ** 6)]
    data = [{"label": b, "value": sum(1 for r in rows if lo <= r[2] <= hi)} for b, lo, hi in buckets]
    return {
        "id": "never_activated", "kind": "hbar",
        "title": "Never activated: how long they have waited",
        "subtitle": f"{len(rows)} of {n_all} people have never contributed; "
                    f"{data[2]['value'] + data[3]['value']} signed up 30+ days ago",
        "as_of": SNAPSHOT.isoformat(),
        "sources": [_rel(VJ / "activation_status.csv"), _rel(VJ / "onboarding_status.csv")],
        "definition": "status = never_activated in activation_status.csv; days since signing up as of the snapshot.",
        "denominator": {"n": n_all, "label": "people in activation_status.csv (the whole pipeline)"},
        "data": data, "value_label": "people",
        "table": {"columns": ["Person", "Signed up", "Days waiting", "Stuck at", "Note"], "rows": rows},
        "caveats": ["Includes people who signed up this week; use the days column before chasing anyone."],
    }


# --------------------------------------------------------------------------- first task that fits
def first_task_for(signup_id: str) -> dict | None:
    """Pick a first task for one signup, with the reasons it fits. Returns None if unknown."""
    su = {r["signup_id"]: r for r in _rows(VJ / "signups.csv")}.get(signup_id.upper())
    if not su:
        return None
    opps = [o for o in _rows(VJ / "opportunities.csv") if o["status"] == "open"]
    text = " ".join([su["skills_free_text"], su["availability_free_text"], su["interests_free_text"]]).lower()
    m = re.search(r"(\d+)\s*min", su["availability_free_text"].lower())
    minutes = int(m.group(1)) if m else None
    remote_only = bool(re.search(r"remote|online|from home", su["availability_free_text"].lower()))
    best, best_score, best_why = None, -1, []
    for o in opps:
        why, score = [], 0
        skills = [s.strip() for s in o["skills"].split(";") if s.strip()]
        hits = [s for s in skills if s.split()[0] in text]
        if hits:
            score += 3 * len(hits); why.append(f"uses your {', '.join(hits)}")
        if minutes is not None:
            if int(o["minutes_needed"]) <= minutes:
                score += 2; why.append(f"takes about {o['minutes_needed']} minutes, inside the {minutes} you offered")
            else:
                continue                                  # never offer more time than they gave
        if o["remote_ok"] == "True":
            score += 1; why.append("you can do it from home")
        elif remote_only:
            continue
        if score > best_score:
            best, best_score, best_why = o, score, why
    return {"signup": su, "opp": best, "why": best_why, "minutes": minutes}

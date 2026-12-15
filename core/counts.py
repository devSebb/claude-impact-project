"""One definition per volunteer-pipeline count, shared by the next-step board and the Monday digest.

Standard library only (Python 3.9+). Reads the synthetic files under data/ and answers "as of the end
of" a day. Both apps call report() so the same fact always shows the same number and definition.

    from core import counts
    rep = counts.report(counts.Source(REPO / "data"), datetime.date(2026, 12, 13))
    rep["activation"]["counts"], rep["stuck"]["counts"], rep["exceptions"]["items"], rep["people"]

Rules reused from the apps: activation and the onboarding stuck point recomputed for a day come from the
digest (they match GET /org/activation and GET /org/onboarding/status); the duplicate merge (same
lower-cased email or same phone, latest signup is the row) comes from the board.
"""
from __future__ import annotations

import csv
import datetime as dt
import re
from collections import Counter, defaultdict
from pathlib import Path

SNAPSHOT = dt.date(2026, 12, 13)  # onboarding_status.csv and lead_touches are as of this day
ACTIVE_DAYS = 45  # a contribution in the 45 days up to and including the as-of date
STATUSES = ("active", "inactive", "never_activated", "paused", "withdrawn")
STEPS = [("welcome_reply", "welcome_reply_on"), ("agreement_signed", "agreement_signed_on"),
         ("workspace_invite", "workspace_invite_on"), ("first_task_offered", "first_task_offered_on"),
         ("first_task_done", "first_task_done_on"), ("checkin", "checkin_on")]
DATE_COLS = ["welcome_reply_on", "agreement_sent_on", "agreement_signed_on", "workspace_invite_on",
             "first_task_offered_on", "first_task_done_on", "checkin_on"]
ACCESS_WORDS = ("wheelchair", "step-free", "step free", "accessible", "accessibility", "mobility")

DEFINITIONS = {
    "activation": (
        "Pipeline records by activation status at the end of the as-of day; same rule and unit as GET /org/activation. "
        "A record is a website signup, or a volunteer with status new who joined without one, so a duplicate signup "
        "counts once per record. active: a contribution in the last 45 days; inactive: contributed before, not in the "
        "last 45; never_activated: no contribution; paused and withdrawn come from the signup."),
    "stuck": (
        "People by first missing onboarding step at the end of the as-of day (onboarding_status.csv recomputed for "
        "that day). Duplicate signups (same lower-cased email or phone) are merged into one person: the latest "
        "signup's step counts, and a merged 'no reply' waits since the first signup. Paused people are left out. "
        "agreement_signed splits into agreement_never_sent and agreement_unsigned."),
    "exceptions": (
        "Stalls and hand-offs that need a person, one item per person; a duplicate signup with no reply to either is one "
        "item. Kinds: hand-offs "
        "(business owner, access request with no first task), no reply over 7 days, placed with no follow-up over 7 "
        "days, workspace invite missed over 1 day, agreement unsigned 12 days or more."),
}


def _d(s) -> dt.date:
    return dt.date.fromisoformat(str(s)[:10])


def _csv(path: Path) -> list:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _norm_phone(p) -> str:
    return re.sub(r"\D", "", p or "")[-10:]


class Source:
    """The files every count reads, loaded once."""

    def __init__(self, data_dir):
        org = Path(data_dir) / "org-ops"
        vj = org / "volunteer-journey"
        self.signups = _csv(vj / "signups.csv")
        self.su = {r["signup_id"]: r for r in self.signups}
        self.onb = _csv(vj / "onboarding_status.csv")
        self.opps = _csv(vj / "opportunities.csv")
        self.shifts = defaultdict(list)
        for s in _csv(org / "volunteer_shifts.csv"):
            if s["checked_in"] == "True":  # unchecked shifts are not contributions
                self.shifts[s["volunteer_id"]].append(_d(s["date"]))
        self.comps = defaultdict(list)
        for c in _csv(vj / "task_completions.csv"):
            self.comps[c["person_ref"]].append(_d(c["completed_on"]))
        linked = {r["volunteer_id"] for r in self.signups if r["volunteer_id"]}
        # The pipeline: every website signup, plus volunteers with status new who joined another way.
        self.people = [{"ref": r["signup_id"], "signed_up": _d(r["submitted_at"]), "vid": r["volunteer_id"], "su": r}
                       for r in self.signups]
        self.people += [{"ref": v["volunteer_id"], "signed_up": _d(v["joined"]), "vid": v["volunteer_id"], "su": None}
                        for v in _csv(org / "volunteers.csv") if v["status"] == "new" and v["volunteer_id"] not in linked]
        self.by_ref = {p["ref"]: p for p in self.people}

    def visible(self, day):
        return [p for p in self.people if p["signed_up"] <= day]

    def held(self, p, day):
        """paused / withdrawn from the signup's status, from its status_updated date on."""
        r = p["su"]
        if r and r["status"] in ("paused", "withdrawn") and _d(r["status_updated"]) <= day:
            return r["status"], _d(r["status_updated"])
        return None, None

    def signup_status(self, r, day):
        """The signup's status as it stood at the end of `day`."""
        if _d(r["status_updated"]) <= day:
            return r["status"]
        return "contacted" if r["first_reply_on"] and _d(r["first_reply_on"]) <= day else "new"


# ---------------------------------------------------------------- per record

def activation(src: Source, day: dt.date) -> dict:
    """{ref: {status, signed_up, first, last, n}} per pipeline record, as GET /org/activation?as_of=day."""
    out = {}
    for p in src.visible(day):
        cs = sorted([x for x in src.shifts.get(p["vid"] or "", []) if p["signed_up"] <= x <= day]
                    + [x for x in src.comps.get(p["ref"], []) if x <= day])
        held, _ = src.held(p, day)
        if held:
            st = held
        elif not cs:
            st = "never_activated"
        else:
            st = "active" if (day - cs[-1]).days < ACTIVE_DAYS else "inactive"
        out[p["ref"]] = {"status": st, "signed_up": p["signed_up"], "first": cs[0] if cs else None,
                         "last": cs[-1] if cs else None, "n": len(cs)}
    return out


def status_counts(act: dict) -> dict:
    c = Counter(r["status"] for r in act.values())
    return {k: c.get(k, 0) for k in STATUSES}


def onboarding(src: Source, day: dt.date) -> list:
    """onboarding_status.csv as it stood at the end of `day`: later dates hidden, stuck point recomputed."""
    out = []
    for o in src.onb:
        p = src.by_ref[o["person_ref"]]
        if p["signed_up"] > day:
            continue
        v = {c: (o[c] if o[c] and _d(o[c]) <= day else "") for c in DATE_COLS}
        v.update(ref=o["person_ref"], signed_up=p["signed_up"],
                 lead_touches=int(o["lead_touches"]) if day == SNAPSHOT else None)
        held, since = src.held(p, day)
        if held == "paused":
            v.update(stuck_at="paused", days=(day - since).days)
            out.append(v)
            continue
        last, v["stuck_at"], v["days"] = p["signed_up"], "", None
        for step, col in STEPS:
            if not v[col]:
                if step == "agreement_signed" and v["agreement_sent_on"]:
                    last = _d(v["agreement_sent_on"])
                v["stuck_at"], v["days"] = step, (day - last).days
                break
            last = _d(v[col])
        out.append(v)
    return out


def reason(o) -> str:
    """The stuck reason code: agreement_signed split by whether the agreement was sent."""
    if o["stuck_at"] == "agreement_signed":
        return "agreement_unsigned" if o["agreement_sent_on"] else "agreement_never_sent"
    return o["stuck_at"]


# ---------------------------------------------------------------- per person (duplicates merged)

def groups(signups) -> list:
    """Signup IDs of the same person, oldest first: same lower-cased email or same phone. The last one is the row."""
    out, key_of = {}, {}
    for s in sorted(signups, key=lambda s: s["submitted_at"]):
        keys = [("e", s["email"].strip().lower())] + ([("p", _norm_phone(s["phone"]))] if s["phone"] else [])
        g = next((key_of[k] for k in keys if k in key_of), s["signup_id"])
        out.setdefault(g, []).append(s["signup_id"])
        for k in keys:
            key_of[k] = g
    return list(out.values())


def people(src: Source, day: dt.date, act: dict, onb: list) -> list:
    """One entry per person visible on `day`: {ref (the row), refs, status, stuck_at (reason code or None), days}."""
    by = {o["ref"]: o for o in onb}
    merged = {}
    for refs in groups(src.signups):
        refs = [r for r in refs if r in act]
        for r in refs:
            merged[r] = refs
    out = []
    for ref in act:
        refs = merged.get(ref, [ref])
        if ref != refs[-1]:
            continue  # folded into the latest signup's row
        o = next((by[r] for r in reversed(refs) if r in by), None)
        stuck = reason(o) if o and o["stuck_at"] else None
        days = o["days"] if o else None
        if stuck == "welcome_reply" and len(refs) > 1:
            days = (day - min(act[r]["signed_up"] for r in refs)).days
        out.append({"ref": ref, "refs": refs, "status": act[ref]["status"], "stuck_at": stuck, "days": days})
    return out


def stuck_counts(ppl: list) -> dict:
    """{reason: [{ref, refs, days}]} for every person with a stuck reason, paused left out."""
    out = defaultdict(list)
    for p in ppl:
        if p["stuck_at"] and p["stuck_at"] != "paused":
            out[p["stuck_at"]].append({"ref": p["ref"], "refs": p["refs"], "days": p["days"]})
    return dict(out)


# ---------------------------------------------------------------- exceptions

def open_remote_opps(src: Source, day: dt.date, max_minutes=30) -> list:
    return [o["opp_id"] for o in src.opps
            if o["remote_ok"] == "True" and int(o["minutes_needed"]) <= max_minutes and _d(o["posted_on"]) <= day
            and _d(o["due"]) >= day and (o["status"] == "open" or (o["closed_on"] and _d(o["closed_on"]) > day))]


def exceptions(src: Source, day: dt.date, onb: list, labels: dict) -> list:
    """Stalls and hand-offs that need a person. IDs and the stuck step only; no names, no ranking.
    labels: {reason: plain label} for the business hand-off's text."""
    by = {o["ref"]: o for o in onb}
    items, done = [], set()

    def add(kind, refs, stuck, days, action, owner):
        items.append({"kind": kind, "refs": refs, "stuck": stuck, "days": days, "action": action, "owner": owner})
        done.update(refs)

    for r in src.signups:  # hand-offs first: they leave the volunteer queue
        o = by.get(r["signup_id"])
        if not o or o["stuck_at"] == "paused":
            continue
        if "Partner my business" in r["how_to_help"]:
            add("Hand-off", [r["signup_id"]], "A business owner in the volunteer queue" + (f"; {labels[reason(o)].lower()}" if reason(o) in labels else ""),
                o["days"], "Hand to the CRO to answer the partnership ask; take out of the volunteer count.", "CRO")
        elif any(w in (r["skills_free_text"] + " " + r["availability_free_text"] + " " + r["notes"]).lower()
                 for w in ACCESS_WORDS) and not o["first_task_offered_on"]:
            fits = ", ".join(open_remote_opps(src, day)[:3]) or "none open today"
            add("Hand-off", [r["signup_id"]], "Asked for an access accommodation; no first task offered",
                o["days"], f"A person confirms the accommodation and offers a remote task (fits today: {fits}).", "ops_lead")

    for refs in groups(src.signups):  # same person twice: one item, waiting since the first signup
        refs = [x for x in refs if x in by and x not in done]
        if len(refs) > 1 and all(by[x]["stuck_at"] == "welcome_reply" for x in refs):
            add("No reply over 7 days", refs, "Same person signed up twice; no reply to either",
                max(by[x]["days"] for x in refs), "Merge into one record and send one reply that apologizes for the wait.", "ops_lead")

    for o in sorted(onb, key=lambda o: -(o["days"] or 0)):
        ref, st, n = o["ref"], o["stuck_at"], o["days"]
        if ref in done:
            continue
        su = src.su.get(ref)
        if st == "welcome_reply" and n > 7:
            add("No reply over 7 days", [ref], "No reply to the signup", n,
                "Send the welcome reply with the agreement link this week.", "ops_lead")
        elif st == "first_task_done" and su and src.signup_status(su, day) == "placed" and n > 7:
            add("Placed, no follow-up", [ref], "On the roster; first task offered, not done, no follow-up", n,
                "Check in: ask if the task still fits, offer a smaller or remote one.", "ops_lead")
        elif st == "workspace_invite" and n > 1:
            add("Missed workspace invite", [ref], "Agreement signed; the automatic workspace invite never went", n,
                "Send the workspace invite today and check why the automation missed it.", "ops_lead")
        elif st == "agreement_signed" and o["agreement_sent_on"] and n >= 12:
            add("Agreement unsigned 12+ days", [ref], "Volunteer agreement sent, not signed", n,
                "A friendly reminder, and ask if anything in the agreement is unclear.", "ops_lead")
    return items


# ---------------------------------------------------------------- the one entry point

def report(src: Source, day: dt.date, labels: dict | None = None) -> dict:
    """Every shared fact for `day`, each count with its definition."""
    act = activation(src, day)
    onb = onboarding(src, day)
    ppl = people(src, day, act, onb)
    stuck = stuck_counts(ppl)
    return {
        "as_of": day, "act": act, "onb": onb, "people": ppl,
        "activation": {"definition": DEFINITIONS["activation"], "records": len(act), "counts": status_counts(act)},
        "stuck": {"definition": DEFINITIONS["stuck"], "people": len(ppl),
                  "counts": {k: len(v) for k, v in stuck.items()}, "members": stuck},
        "exceptions": {"definition": DEFINITIONS["exceptions"], "items": exceptions(src, day, onb, labels or {})},
    }

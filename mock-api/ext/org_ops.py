"""Track 1 (Modern Organization Operations): the volunteer journey, under /org/.

Serves data/org-ops/volunteer-journey/ "as of" the scenario clock (ctx["clock"]["now"]),
so a signup only appears once it has been submitted and a status only shows once it was
set. GET /org/activation and GET /org/onboarding/status also take ?as_of=YYYY-MM-DD to
look at the end of any day. Assignments are kept in memory and reset on restart.
Nothing is sent from here: drafting and "sending" go through the story extension's /outbox.
"""
from __future__ import annotations

import datetime as dt
import re

BASE = "org-ops/volunteer-journey"
SNAPSHOT = dt.date(2026, 12, 13)  # activation_status.csv and onboarding_status.csv are as of the end of this day
ACTIVE_DAYS = 45
STEPS = [("welcome_reply", "welcome_reply_on"), ("agreement_signed", "agreement_signed_on"),
         ("workspace_invite", "workspace_invite_on"), ("first_task_offered", "first_task_offered_on"),
         ("first_task_done", "first_task_done_on"), ("checkin", "checkin_on")]
DATE_COLS = ["welcome_reply_on", "agreement_sent_on", "agreement_signed_on", "workspace_invite_on",
             "first_task_offered_on", "first_task_done_on", "checkin_on"]
ACT_STATUSES = ("active", "inactive", "never_activated", "paused", "withdrawn")
MAX_ASSIGNMENTS = 2000


def _d(s) -> dt.date:
    return dt.date.fromisoformat(str(s)[:10])


def register(route, ctx):
    signups = ctx["csv"](f"{BASE}/signups.csv")
    for r in signups:  # the loader turns digit-only strings into ints; keep ZIPs as text
        r["zip"] = None if r["zip"] is None else str(r["zip"])
    su_by_id = {r["signup_id"]: r for r in signups}
    opps = ctx["csv"](f"{BASE}/opportunities.csv")
    opp_by_id = {o["opp_id"]: o for o in opps}
    onb_rows = ctx["csv"](f"{BASE}/onboarding_status.csv")
    steps = ctx["json"](f"{BASE}/onboarding_steps.json")
    completions = ctx["csv"](f"{BASE}/task_completions.csv")
    vols = {v["volunteer_id"]: v for v in ctx["csv"]("org-ops/volunteers.csv")}
    shifts_by_vol: dict[str, list] = {}
    for s in ctx["csv"]("org-ops/volunteer_shifts.csv"):
        shifts_by_vol.setdefault(s["volunteer_id"], []).append(s)
    comp_by_ref: dict[str, list] = {}
    for c in completions:
        comp_by_ref.setdefault(c["person_ref"], []).append(c)
    linked = {r["volunteer_id"] for r in signups if r["volunteer_id"]}
    people = [{"person_ref": r["signup_id"], "signed_up": _d(r["submitted_at"]), "volunteer_id": r["volunteer_id"],
               "submitted_at": dt.datetime.fromisoformat(r["submitted_at"]), "signup": r} for r in signups]
    people += [{"person_ref": vid, "signed_up": _d(v["joined"]), "volunteer_id": vid, "submitted_at": None, "signup": None}
               for vid, v in vols.items() if v["status"] == "new" and vid not in linked]
    assignments: list[dict] = []

    # ---------------------------------------------------------------- time helpers

    def clock_now() -> dt.datetime:
        return dt.datetime.fromisoformat(ctx["clock"]["now"])

    def cutoff(q):
        """(datetime cutoff, date) for the request: the clock, or the end of ?as_of=YYYY-MM-DD."""
        if q.get("as_of"):
            try:
                day = dt.date.fromisoformat(q["as_of"])
            except ValueError:
                return None, None
            tz = dt.timezone(dt.timedelta(hours=-6 if day >= dt.date(2026, 11, 1) else -5))
            return dt.datetime(day.year, day.month, day.day, 23, 59, 59, tzinfo=tz), day
        now = clock_now()
        return now, now.date()

    def visible(p, cut, day) -> bool:
        return p["submitted_at"] <= cut if p["submitted_at"] else p["signed_up"] <= day

    def signup_view(r, day):
        """The signup row as it looked at the end of `day`: later replies, placements and notes are hidden."""
        out = dict(r)
        if _d(r["status_updated"]) > day:
            out["volunteer_id"] = None
            out["notes"] = None
            if r["first_reply_on"] and _d(r["first_reply_on"]) <= day:
                out["status"], out["status_updated"] = "contacted", r["first_reply_on"]
            else:
                out["status"], out["first_reply_on"], out["status_updated"] = "new", None, str(r["submitted_at"])[:10]
        return out

    def status_on(p, day):
        r = p["signup"]
        if r and r["status"] in ("paused", "withdrawn") and _d(r["status_updated"]) <= day:
            return r["status"], _d(r["status_updated"])
        return None, None

    def contributions(p, day):
        out = [_d(s["date"]) for s in shifts_by_vol.get(p["volunteer_id"] or "", [])
               if s["checked_in"] is True and p["signed_up"] <= _d(s["date"]) <= day]
        out += [_d(c["completed_on"]) for c in comp_by_ref.get(p["person_ref"], []) if _d(c["completed_on"]) <= day]
        return sorted(out)

    def activation(p, day):
        cs = contributions(p, day)
        held, _ = status_on(p, day)
        if held:
            st = held
        elif not cs:
            st = "never_activated"
        else:
            st = "active" if (day - cs[-1]).days < ACTIVE_DAYS else "inactive"
        return {"person_ref": p["person_ref"], "status": st, "signed_up": p["signed_up"].isoformat(),
                "first_task_on": cs[0].isoformat() if cs else None, "last_contribution_on": cs[-1].isoformat() if cs else None,
                "days_to_first_task": (cs[0] - p["signed_up"]).days if cs else None,
                "contributions_90d": sum(1 for c in cs if (day - c).days < 90)}

    # ---------------------------------------------------------------- signups

    @route("GET", r"/org/signups")
    def list_signups(q, body):
        now = clock_now()
        items = [signup_view(r, now.date()) for r in signups if dt.datetime.fromisoformat(r["submitted_at"]) <= now]
        if q.get("status"):
            items = [r for r in items if r["status"] == q["status"]]
        return 200, items

    @route("GET", r"/org/signups/(?P<signup_id>[A-Za-z0-9-]+)")
    def get_signup(q, body, signup_id):
        r = su_by_id.get(signup_id)
        now = clock_now()
        if not r or dt.datetime.fromisoformat(r["submitted_at"]) > now:
            return 404, {"error": "not_found"}
        return 200, signup_view(r, now.date())

    # ---------------------------------------------------------------- activation

    @route("GET", r"/org/activation")
    def get_activation(q, body):
        cut, day = cutoff(q)
        if cut is None:
            return 400, {"error": "as_of must be YYYY-MM-DD"}
        if q.get("status") and q["status"] not in ACT_STATUSES:
            return 400, {"error": "status must be one of " + ", ".join(ACT_STATUSES)}
        rows = [activation(p, day) for p in people if visible(p, cut, day)]
        counts = {k: sum(1 for r in rows if r["status"] == k) for k in ACT_STATUSES}
        if q.get("status"):
            rows = [r for r in rows if r["status"] == q["status"]]
        return 200, {"as_of": day.isoformat(),
                     "rule": f"active: a contribution in the last {ACTIVE_DAYS} days; inactive: contributed before but not in the last {ACTIVE_DAYS} days; "
                             "never_activated: no contribution yet; paused and withdrawn come from the signup. "
                             "Contributions are checked-in shifts (volunteer_shifts.csv) plus task_completions.csv.",
                     "counts": counts, "items": rows}

    # ---------------------------------------------------------------- opportunities

    @route("GET", r"/org/opportunities")
    def list_opps(q, body):
        day = clock_now().date()
        items = []
        for o in opps:
            if _d(o["posted_on"]) > day:
                continue
            v = dict(o)
            v["status"] = "filled" if o["closed_on"] and _d(o["closed_on"]) <= day else "open"
            if v["status"] == "open":
                v["closed_on"] = None
            items.append(v)
        if q.get("remote") in ("1", "true", "yes"):
            items = [o for o in items if o["remote_ok"] is True]
        elif q.get("remote") in ("0", "false", "no"):
            items = [o for o in items if o["remote_ok"] is not True]
        if q.get("max_minutes"):
            if not re.fullmatch(r"\d{1,4}", q["max_minutes"]):
                return 400, {"error": "max_minutes must be a whole number"}
            items = [o for o in items if o["minutes_needed"] <= int(q["max_minutes"])]
        for k in ("program_id", "status"):
            if q.get(k):
                items = [o for o in items if o[k] == q[k]]
        return 200, items

    # ---------------------------------------------------------------- onboarding

    @route("GET", r"/org/onboarding/steps")
    def get_steps(q, body):
        return 200, steps

    def onboarding_view(o, day, p):
        v = dict(o)
        for c in DATE_COLS:
            if v[c] and _d(v[c]) > day:
                v[c] = None
        if not v["agreement_signed_on"] and v["photo_permission"] in ("yes", "no"):
            v["photo_permission"] = "no_answer" if v["agreement_sent_on"] else "not_asked"
        if day < SNAPSHOT:
            v["lead_touches"] = None  # only counted for the snapshot
        held, since = status_on(p, day)
        if held == "paused":
            n = (day - since).days
            v["stuck_at"], v["stuck_for_days"], v["stuck_note"] = "paused", n, f"Paused at their request {n} days ago; no asks until they're ready"
            return v
        last = _d(v["signed_up"])
        v["stuck_at"], v["stuck_for_days"], v["stuck_note"] = None, None, "All steps done"
        for step, col in STEPS:
            if not v[col]:
                if step == "agreement_signed" and v["agreement_sent_on"]:
                    last = _d(v["agreement_sent_on"])
                n = (day - last).days
                v["stuck_at"], v["stuck_for_days"] = step, n
                v["stuck_note"] = {
                    "welcome_reply": f"No reply to the signup yet ({n} days)",
                    "agreement_signed": (f"Volunteer agreement unsigned for {n} days" if v["agreement_sent_on"]
                                         else f"Volunteer agreement never sent ({n} days since the last step)"),
                    "workspace_invite": f"Agreement signed {n} days ago; workspace invite not sent",
                    "first_task_offered": f"No first task offered ({n} days since the last step)",
                    "first_task_done": f"First task offered {n} days ago and not done yet",
                    "checkin": f"First task done {n} days ago; no check-in yet",
                }[step]
                break
            last = _d(v[col])
        return v

    @route("GET", r"/org/onboarding/status")
    def get_onboarding(q, body):
        cut, day = cutoff(q)
        if cut is None:
            return 400, {"error": "as_of must be YYYY-MM-DD"}
        by_ref = {p["person_ref"]: p for p in people}
        items = [onboarding_view(o, day, by_ref[o["person_ref"]]) for o in onb_rows if visible(by_ref[o["person_ref"]], cut, day)]
        if q.get("stuck_at"):
            items = [o for o in items if o["stuck_at"] == q["stuck_at"]]
        return 200, items

    # ---------------------------------------------------------------- assignments (in memory)

    @route("GET", r"/org/assignments")
    def list_assignments(q, body):
        with ctx["LOCK"]:
            items = [dict(a) for a in assignments]
        if q.get("person_ref"):
            items = [a for a in items if a["person_ref"] == q["person_ref"]]
        return 200, items

    @route("POST", r"/org/assignments")
    def create_assignment(q, body):
        if not isinstance(body, dict):
            return 400, {"error": "body must be a JSON object"}
        person_ref, opp_id, note = body.get("person_ref"), body.get("opp_id"), body.get("note")
        if not isinstance(person_ref, str) or not isinstance(opp_id, str):
            return 400, {"error": "person_ref and opp_id are required strings"}
        if note is not None and (not isinstance(note, str) or len(note) > 500):
            return 400, {"error": "note must be a string of at most 500 characters"}
        now = clock_now()
        day = now.date()
        p = next((x for x in people if x["person_ref"] == person_ref), None)
        if p is None and person_ref in vols:  # any rostered volunteer can take a task
            p = {"person_ref": person_ref, "signed_up": _d(vols[person_ref]["joined"]), "submitted_at": None, "signup": None,
                 "volunteer_id": person_ref}
        if p is None or not visible(p, now, day):
            return 404, {"error": "unknown_person", "detail": "person_ref must be a signup submitted by now or a volunteer_id"}
        held, since = status_on(p, day)
        if held:
            return 409, {"error": f"person_{held}", "detail": f"{person_ref} is {held} since {since.isoformat()}. Don't send asks."}
        o = opp_by_id.get(opp_id)
        if o is None or _d(o["posted_on"]) > day:
            return 404, {"error": "unknown_opportunity"}
        if o["closed_on"] and _d(o["closed_on"]) <= day:
            return 409, {"error": "opportunity_filled"}
        if _d(o["due"]) < day:
            return 409, {"error": "opportunity_past_due", "due": o["due"]}
        with ctx["LOCK"]:
            if any(a["person_ref"] == person_ref and a["opp_id"] == opp_id for a in assignments):
                return 409, {"error": "already_assigned"}
            if len(assignments) >= MAX_ASSIGNMENTS:
                return 429, {"error": "too_many_assignments", "detail": "restart the server to clear them"}
            a = {"assignment_id": f"AS-{len(assignments) + 1:04d}", "person_ref": person_ref, "opp_id": opp_id,
                 "opp_title": o["title"], "minutes_needed": o["minutes_needed"], "note": note,
                 "created_at": ctx["clock"]["now"], "status": "offered"}
            assignments.append(a)
        return 201, {"assignment": a, "sent": False,
                     "next": "Nothing was sent. Draft the offer and record it with POST /outbox (purpose volunteer_asks) after a person approves it."}

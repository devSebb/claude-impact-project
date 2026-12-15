"""Alex companion: the logic behind app.py.

Reads Alex's record from the mock GREATER API as of the scenario clock, extracts what Alex said
with deterministic rules, keeps Alex's plan, and composes at most one draft per moment.
Nothing is sent: an approved draft is recorded with POST /org/assignments (offers) and POST /outbox/approved.
Python 3.9+ standard library only. Claude is optional (see claude_* functions).
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "_shared"))
import qwell_data as data_api
from http_json import approval_error, public_data

REPO = Path(__file__).resolve().parents[2]
TASK_COMPLETIONS = REPO / "data" / "org-ops" / "volunteer-journey" / "task_completions.csv"

ALEX_PERSON = "P-ALEX"
ALEX_SIGNUP = "SU-ALEX"
PURPOSES = ("fundraising_appeals", "program_updates", "volunteer_asks", "event_invites")
BLOCKING = ("paused", "opted_out")
FOLLOW_UP_DAYS = 7  # the onboarding target: a first task and each check-in within a week

# Jump buttons: (label, target). Names come from data/story/clock.json; ISO times are used as given.
JUMPS = [
    ("Nov 2: signup", "start"),
    ("Nov 18: first task done", "first_task_done"),
    ("Nov 25: availability drop", "availability_drop"),
    ("Dec 8: appeals paused", "appeals_paused"),
    ("Jan 7, noon", "2027-01-07T12:00:00-06:00"),
    ("Jan 8: after Alex's Jan 7 reply", "2027-01-08T09:00:00-06:00"),
]

OPT_OUT_LINE = ("This note is from QWELL Community Foundation. To stop volunteer emails or change what you get "
                "from us, just reply and tell us.")

# --------------------------------------------------------------------------- mock API client


class Mock:
    def __init__(self, base: str):
        self.base = base.rstrip("/")

    def call(self, method: str, path: str, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, {"error": raw.decode(errors="replace")}

    def get(self, path):
        code, out = self.call("GET", path)
        if code != 200:
            raise RuntimeError(f"GET {path} gave {code}: {out}")
        return out


def parse_t(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s)


def nice_date(d) -> str:
    if isinstance(d, str):
        d = dt.date.fromisoformat(d[:10])
    return f"{d:%A}, {d:%B} {d.day}"


def short_date(d) -> str:
    if isinstance(d, str):
        d = dt.date.fromisoformat(d[:10])
    return f"{d:%b} {d.day}"


# --------------------------------------------------------------------------- extraction (deterministic rules)

SKILL_WORDS = [(r"\bedit", "editing"), (r"typo|proofread", "proofreading"), (r"translat", "translation"),
               (r"\bspanish\b", "Spanish"), (r"data entry", "data entry"), (r"photo", "photography")]
INTEREST_WORDS = [(r"newsletter", "newsletter"), (r"grant", "grant copy")]
WHEN_RE = re.compile(r"weekday evenings|weeknights|weekends|weekday mornings|weekday afternoons", re.I)
MINUTES_RE = re.compile(r"(\d{1,3})\s*minutes?\s*(?:a|per|each)\s*week", re.I)
TOOK_RE = re.compile(r"took (?:me )?(?:about |around )?(\d{1,3})\s*minutes", re.I)
CRISIS_RE = re.compile(r"suicid|kill myself|self[- ]harm|hurt myself|not safe|in danger|crisis", re.I)
KEPT_OUT_RE = re.compile(r"survey|research", re.I)  # research stays outside the relationship record
RECORDS_RE = re.compile(r"summary of what i gave|for my taxes|delete my|my data", re.I)


def sentence_with(body: str, m: re.Match) -> str:
    start = max(body.rfind(".", 0, m.start()), body.rfind("\n", 0, m.start()), body.rfind("!", 0, m.start())) + 1
    ends = [i for i in (body.find(".", m.end()), body.find("\n", m.end()), body.find("!", m.end())) if i != -1]
    return body[start:(min(ends) + 1 if ends else len(body))].strip()


def extract(msg: dict) -> dict:
    """What one message from Alex says, as facts with the quote they came from.

    Returns {kind, facts: [{key, value, quote}], needs_reply, handoff, kept_out}.
    """
    body, subj = msg.get("body") or "", msg.get("subject") or ""
    facts = []
    out = {"id": msg["message_id"], "at": msg["received_at"], "facts": facts,
                      "needs_reply": False, "handoff": None, "kept_out": False, "kind": "note"}
    if CRISIS_RE.search(body):
        out.update(kind="crisis", handoff="Possible crisis: a person on the team responds now. Share 988, "
                   "The Trevor Project 1-866-488-7386, Trans Lifeline 877-565-8860, 911 in danger.")
        return out
    if KEPT_OUT_RE.search(body + " " + subj):
        out.update(kind="kept_out", kept_out=True)
        return out  # nothing from this message is read into the record or shown
    if RECORDS_RE.search(body):
        out.update(kind="records_request", handoff="Asks about their own gift records: a person answers (finance).")
        return out
    if msg.get("channel") == "web_form":
        out["kind"] = "signup"
        out["needs_reply"] = True
        help_line = re.search(r"How would you like to help\?(.*)", body)
        text = help_line.group(1) if help_line else body
        for pat, skill in SKILL_WORDS:
            m = re.search(pat, text, re.I)
            if m:
                facts.append({"key": "skill", "value": skill, "quote": sentence_with(text, m)})
        for pat, interest in INTEREST_WORDS:
            m = re.search(pat, text, re.I)
            if m:
                facts.append({"key": "interest", "value": interest, "quote": sentence_with(text, m)})
        keep = re.search(r"Keep me posted about:(.*)", body)
        if keep:
            k = keep.group(1).lower()
            if "volunteer" in k:
                facts.append({"key": "wants", "value": "volunteer_asks", "quote": keep.group(0).strip()})
            if "program" in k or "newsletter" in k:
                facts.append({"key": "wants", "value": "program_updates", "quote": keep.group(0).strip()})
    m = MINUTES_RE.search(body)
    if m:
        facts.append({"key": "minutes_per_week", "value": int(m.group(1)), "quote": sentence_with(body, m)})
        out["needs_reply"] = True
        if out["kind"] == "note":
            out["kind"] = "availability"
    m = WHEN_RE.search(body)
    if m:
        facts.append({"key": "when", "value": m.group(0).lower(), "quote": sentence_with(body, m)})
    m = re.search(r"new job", body, re.I)
    if m:
        facts.append({"key": "reason", "value": "started a new job", "quote": sentence_with(body, m)})
    m = re.search(r"\ball done\b|\bfinished\b|\bi'?m done\b", body, re.I)
    if m:
        out.update(kind="task_done", needs_reply=True)
        facts.append({"key": "task_done", "value": True, "quote": sentence_with(body, m)})
        t = TOOK_RE.search(body)
        if t:
            facts.append({"key": "actual_minutes", "value": int(t.group(1)), "quote": sentence_with(body, t)})
    m = re.search(r"give more", body, re.I)
    if m:
        amt = re.search(r"\$\s?\d[\d,]*", body)
        out.update(kind="giving_interest", needs_reply=True)
        facts.append({"key": "giving_interest", "value": amt.group(0) if amt else "no amount given",
                      "quote": sentence_with(body, m)})
    m = re.search(r"pause (?:the )?fundraising|stop (?:the )?fundraising|no more fundraising", body, re.I)
    if m:
        out.update(kind="preference_change", needs_reply=True)
        facts.append({"key": "pause", "value": "fundraising_appeals", "quote": sentence_with(body, m)})
        k = re.search(r"still .{0,40}(program updates|newsletter)", body, re.I)
        if k:
            facts.append({"key": "keep", "value": "program_updates", "quote": sentence_with(body, k)})
    m = re.search(r"\byes\b.{0,30}(love to|happy to)", body, re.I)
    if m and out["kind"] == "note":
        out["kind"] = "accepted"
        facts.append({"key": "accepted", "value": True, "quote": sentence_with(body, m)})
    if out["kind"] == "availability" and msg.get("in_reply_to"):
        out["kind"] = "plan_confirmed"
    return out


# --------------------------------------------------------------------------- state as of the clock


def load_completions(day: dt.date) -> list:
    with TASK_COMPLETIONS.open(encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if r["person_ref"] == ALEX_SIGNUP and dt.date.fromisoformat(r["completed_on"]) <= day]


def parse_tokens(related: str) -> list:
    return [t for t in (related or "").split(",") if t]


def snapshot(mock: Mock) -> dict:
    alex_ref = data_api.vol_ref_for("signup", ALEX_SIGNUP)
    if not alex_ref:
        raise data_api.DataApiUnavailable("held, Alex is not linked")
    clock = mock.get("/clock")
    now = parse_t(clock["now"])
    today = now.date()
    inbox = mock.get("/test-inbox")["messages"]
    alex_msgs = [m for m in inbox if m["message_id"].startswith("AX-") and m["channel"] != "platform"]
    gift_msgs = [m for m in inbox if m["channel"] == "platform"]
    profile = mock.get("/story/alex/profile")
    prefs_raw = mock.get(f"/contact-preferences?entity_id={ALEX_PERSON}")["entities"][0]
    prefs = {p["purpose"]: p for p in prefs_raw["preferences"]}
    opps = mock.get("/org/opportunities?remote=1")
    outbox = mock.get("/outbox")

    def related(items):
        # Never copy the mock recipient or its identity matches into the relationship record.
        keys = ("id", "at", "status", "purpose", "subject", "body", "related_id", "warnings", "channel", "reason")
        return [dict({k: i[k] for k in keys if k in i}, to=alex_ref)
                for i in items if any(m["entity_id"] == ALEX_PERSON for m in i.get("matched", []))
                or ("matched" not in i and ALEX_SIGNUP in parse_tokens(i.get("related_id")))]

    mine, suppressed = related(outbox["items"]), related(outbox["suppressed"])
    assignments = mock.get(f"/org/assignments?person_ref={ALEX_SIGNUP}")
    completions = load_completions(today)
    extracted = [extract(m) for m in alex_msgs]
    for item in extracted:
        for fact in item["facts"]:
            if fact.get("quote"):
                fact["quote"] = fact["quote"].replace("grant writing", "[proposal writing]")
    extracted = public_data(extracted)
    messages = [{} if x["kept_out"] else public_data({
                    "subject": "Volunteer signup" if x["kind"] == "signup" else m["subject"], "body": m["body"]})
                for x, m in zip(extracted, alex_msgs)]
    s = {"clock": clock, "now": now, "today": today, "messages": messages, "extracted": extracted,
         "vol_ref": alex_ref, "chosen_name": "Alex",
         "profile": {"state": profile["state"]}, "prefs": prefs, "do_not_contact": prefs_raw["do_not_contact"], "opps": opps,
         "outbox": mine, "suppressed": suppressed, "assignments": assignments, "completions": completions,
         "gifts": gifts_from(gift_msgs)}
    s["plan"] = build_plan(s)
    for purpose, contact in s["plan"]["contact"].items():
        decision = data_api.contact_check(alex_ref, purpose)
        contact["allowed"] = contact["allowed"] and decision["decision"] == "allowed"
        contact["reason"] = data_api.reasons(decision)
    s["plan"]["fundraising_allowed"] = s["plan"]["contact"]["fundraising_appeals"]["allowed"]
    s["followups"] = followups(s)
    s["draft"] = public_data(compose(s))
    return s


def public_state(s):
    """Project the same snapshot used by the form. Omit raw messages, profile and preference notes."""
    result = {k: s[k] for k in ("vol_ref", "chosen_name", "plan", "outbox", "suppressed", "gifts",
                                "followups", "draft", "do_not_contact")}
    result["clock"] = {k: s["clock"][k] for k in ("now", "start", "end")}
    result["jumps"] = [{"label": label, "to": to} for label, to in JUMPS]
    result["prefs"] = s["plan"]["contact"]
    result["offers"] = recorded_offers(s)
    result["kept_out"] = [x["id"] for x in s["extracted"] if x["kept_out"]]
    result["extracted"] = [x for x in s["extracted"] if not x["kept_out"]]
    return public_data(result)


def gifts_from(msgs: list) -> list:
    """Gift notices from the platform, one row per gift reference (a repeated notice counts once)."""
    out = {}
    for m in msgs:
        ref = re.search(r"Reference:\s*(\S+)", m["body"])
        amt = re.search(r"Amount:\s*\$([\d,.]+)", m["body"])
        if ref and amt:
            out.setdefault(ref.group(1), {"ref": ref.group(1), "amount_usd": float(amt.group(1).replace(",", "")),
                                          "date": m["received_at"][:10], "monthly": "monthly" in m["body"].lower()})
    return sorted(out.values(), key=lambda g: g["date"])


def build_plan(s: dict) -> dict:
    plan = {"minutes_per_week": None, "minutes_source": None, "when": None, "skills": [], "interests": [],
            "reason": None, "history": [], "roles": ["volunteer"] + (["donor"] if s["gifts"] else [])}
    for x in s["extracted"]:
        for f in x["facts"]:
            k, v = f["key"], f["value"]
            if k == "minutes_per_week":
                if plan["minutes_per_week"] != v:
                    plan["history"].append({"at": x["at"], "id": x["id"], "from": plan["minutes_per_week"], "to": v})
                plan["minutes_per_week"], plan["minutes_source"] = v, x["id"]
            elif k == "when":
                plan["when"] = v
            elif k == "skill" and v not in plan["skills"]:
                plan["skills"].append(v)
            elif k == "interest" and v not in plan["interests"]:
                plan["interests"].append(v)
            elif k == "reason":
                plan["reason"] = v
    rec = s["profile"]["state"].get("volunteer", {}).get("availability", {})
    plan["record_minutes"] = rec.get("minutes_per_week")
    plan["record_matches"] = plan["record_minutes"] == plan["minutes_per_week"]
    plan["contact"] = {}
    said = {}
    for x in s["extracted"]:
        for f in x["facts"]:
            if f["key"] == "wants":
                said[f["value"]] = ("opted_in", x["id"])
            elif f["key"] == "pause":
                said[f["value"]] = ("paused", x["id"])
            elif f["key"] == "keep":
                said[f["value"]] = ("opted_in", x["id"])
    for p in PURPOSES:
        rec_p = s["prefs"][p]
        allowed = not s["do_not_contact"] and rec_p["status"] not in BLOCKING
        plan["contact"][p] = {"status": rec_p["status"], "since": rec_p["updated_at"], "source": rec_p["source"],
                              "allowed": allowed, "said": said.get(p)}
    plan["fundraising_allowed"] = plan["contact"]["fundraising_appeals"]["allowed"]
    return plan


def recorded_offers(s: dict) -> list:
    """Offers the companion recorded: outbox items to Alex whose related_id names an OPP id."""
    by_id = {o["opp_id"]: o for o in s["opps"]}
    done = {c["opp_id"]: c for c in s["completions"]}
    out = []
    for item in s["outbox"]:
        for t in parse_tokens(item.get("related_id")):
            if t.startswith("OPP-") and t in by_id:
                o = by_id[t]
                at = parse_t(item["at"]).date()
                check_in = min(dt.date.fromisoformat(o["due"]), at + dt.timedelta(days=FOLLOW_UP_DAYS))
                state = ("done" if t in done else "lapsed" if dt.date.fromisoformat(o["due"]) < s["today"] else "open")
                out.append({"opp": o, "offered_on": at, "check_in": check_in, "state": state, "outbox_id": item["id"],
                            "completion": done.get(t)})
    return out


def handled_tokens(s: dict) -> set:
    return {t for i in s["outbox"] for t in parse_tokens(i.get("related_id"))}


def followups(s: dict) -> list:
    """Every follow-up date the companion set, with its state as of the clock."""
    handled = handled_tokens(s)
    out = []
    for r in recorded_offers(s):
        if r["state"] == "done":
            state = f"closed: done {r['completion']['completed_on']} ({r['completion']['completion_id']})"
        elif "CHK-" + r["opp"]["opp_id"] in handled:
            state = "checked in" + ("; task set aside after its due date" if r["state"] == "lapsed" else "")
        elif r["check_in"] <= s["today"]:
            state = "due check-in"
        else:
            state = "scheduled"
        out.append({"date": r["check_in"], "what": f"Check in on {r['opp']['opp_id']} ({r['opp']['title']})",
                    "token": "CHK-" + r["opp"]["opp_id"], "state": state, "opp_id": r["opp"]["opp_id"]})
    items = sorted(s["outbox"], key=lambda i: i["id"])
    seen = set()
    for n, item in enumerate(items):
        for t in parse_tokens(item.get("related_id")):
            if t.startswith("NEXT-") and t not in seen:
                seen.add(t)
                d = dt.date.fromisoformat(t[5:])
                later = items[n + 1:]
                state = ("closed: next message " + later[0]["id"]) if later else ("due: offer the next task that fits"
                                                                                  if d <= s["today"] else "scheduled")
                out.append({"date": d, "what": "Write with the next task that fits", "token": t, "state": state})
    return sorted(out, key=lambda f: f["date"])


# --------------------------------------------------------------------------- matching


def candidates(s: dict) -> list:
    plan = s["plan"]
    mins = plan["minutes_per_week"] or 0
    skills = set(plan["skills"])
    offered = {r["opp"]["opp_id"] for r in recorded_offers(s)}
    done = {c["opp_id"] for c in s["completions"]}
    out = []
    for o in s["opps"]:
        if o["status"] != "open" or not o["remote_ok"] or o["minutes_needed"] > mins:
            continue
        if dt.date.fromisoformat(o["due"]) < s["today"] or o["opp_id"] in offered | done:
            continue
        osk = set(o["skills"].split(";"))
        match = sorted(osk & skills)
        if not match:
            continue  # an ask that ignores what the person offered is not a fit
        interest = sum(1 for i in plan["interests"] if i.split()[0] in o["title"].lower())
        out.append({"opp": o, "matched": match, "score": (len(match), interest)})
    out.sort(key=lambda c: (-c["score"][0], -c["score"][1], c["opp"]["due"], c["opp"]["opp_id"]))
    return out


def fit_reason(s: dict, c: dict) -> str:
    plan, o = s["plan"], c["opp"]
    r = (f"Fits because Alex offered {' and '.join(plan['skills'])}; {o['opp_id']} is {', '.join(c['matched'])} work "
         f"of about {o['minutes_needed']} minutes, within Alex's {plan['minutes_per_week']} minutes a week; it is remote "
         f"and can be done any time before {short_date(o['due'])}, so {plan['when'] or 'any time'} work.")
    if plan["history"] and len(plan["history"]) > 1:
        last = plan["history"][-1]
        r += (f" Alex cut their time from {last['from']} to {last['to']} minutes a week on {short_date(last['at'])} "
              f"({last['id']}), so only tasks of {last['to']} minutes or less qualify.")
    return r


# --------------------------------------------------------------------------- composing one draft per moment


def compose(s: dict):
    """At most one draft for this moment, merging every role (volunteer, donor). None when nothing is due."""
    if s["do_not_contact"] or any(x["kind"] == "crisis" for x in s["extracted"]):
        return None
    plan, handled = s["plan"], handled_tokens(s)
    vol_ok = plan["contact"]["volunteer_asks"]["allowed"]
    pending = [x for x in s["extracted"] if x["needs_reply"] and x["id"] not in handled and not x["handoff"]]
    paras, tokens, parts = [], [], []  # parts: (role, what) so the page can show the merge
    subject = None
    reply_to = None
    # completions not yet thanked
    thanks = [c for c in s["completions"] if c["completion_id"] not in handled]
    for x in pending:
        tokens.append(x["id"])
        reply_to = x["id"]
    by_kind = {x["kind"]: x for x in pending}
    if "signup" in by_kind:
        paras.append("Thank you for signing up to volunteer with QWELL. We read what you wrote, and we have "
                     "something that fits.")
        parts.append(("volunteer", "welcome reply to the signup (AX-01)"))
        subject = "Thanks for signing up, Alex (and a first editing task)"
    for c in thanks:
        title = next((o["title"] for o in s["opps"] if o["opp_id"] == c["opp_id"]), "your task")
        detail = c["note"].split(";", 1)[1].strip().rstrip(".") if ";" in c["note"] else ""
        p = f"Thank you for your work on \"{title}\". It took you about {c['minutes']} minutes"
        p += f", and you {detail}." if detail else "."
        paras.append(p)
        tokens.append(c["completion_id"])
        parts.append(("volunteer", f"thanks with recognition from {c['completion_id']}"))
        subject = subject or "Thank you, Alex"
    if "availability" in by_kind:
        x = by_kind["availability"]
        why = f" with the new job" if plan["reason"] == "started a new job" else ""
        paras.append(f"Thanks for telling us your time is tighter{why}. We've changed your plan to about "
                     f"{plan['minutes_per_week']} minutes a week, so we'll only send short jobs.")
        parts.append(("volunteer", f"new plan from {x['id']}: {plan['minutes_per_week']} minutes a week"))
        subject = subject or "Your new plan with QWELL: short jobs only"
    if "plan_confirmed" in by_kind:
        x = by_kind["plan_confirmed"]
        paras.append(f"Thanks for your note. We'll keep your plan at about {plan['minutes_per_week']} minutes a week.")
        parts.append(("volunteer", f"plan holds at {plan['minutes_per_week']} minutes ({x['id']})"))
        subject = subject or "Re: your time with QWELL"
    if "giving_interest" in by_kind:
        paras.append("Thank you for your monthly gift, and for letting us know. There's nothing more you need to do.")
        parts.append(("donor", "thank-you for the monthly gift; no ask (an ask would be a fundraising appeal)"))
    if "preference_change" in by_kind:
        x = by_kind["preference_change"]
        keep = " You'll still get program updates and the newsletter." if plan["contact"]["program_updates"]["allowed"] else ""
        paras.append(f"We've paused fundraising emails for you.{keep}")
        parts.append(("donor", f"confirm the fundraising pause ({x['id']}); program updates stay on"))
        subject = subject or "Fundraising emails paused"
    # check-ins due
    fus = s["followups"]
    for f in fus:
        if f["state"] == "due check-in" and vol_ok:
            r = next(r for r in recorded_offers(s) if r["opp"]["opp_id"] == f["opp_id"])
            if r["state"] == "lapsed":
                paras.append(f"\"{r['opp']['title']}\" has passed its date, so we've set it aside. No worries at all.")
            else:
                paras.append(f"Checking in on \"{r['opp']['title']}\". No rush: any time before "
                             f"{nice_date(r['opp']['due'])} works. If it doesn't fit right now, just tell us and we'll set it aside.")
            tokens.append(f["token"])
            parts.append(("volunteer", f"check-in on {f['opp_id']} (set {short_date(f['date'])})"))
            subject = subject or "Checking in"
    next_due = [f for f in fus if f["token"].startswith("NEXT-") and f["state"].startswith("due")]
    open_offer = [r for r in recorded_offers(s) if r["state"] == "open"]
    offer = None
    if vol_ok and not open_offer and (paras or next_due) and plan["minutes_per_week"]:
        cands = candidates(s)
        if cands:
            c = cands[0]
            o = c["opp"]
            check_in = min(dt.date.fromisoformat(o["due"]), s["today"] + dt.timedelta(days=FOLLOW_UP_DAYS))
            fit = f"We picked it because you offered {plan['skills'][0]} help"
            if len(plan["history"]) > 1:
                fit += f" and said about {plan['minutes_per_week']} minutes a week is right for now"
            when = f", so a {plan['when'][:-1]} works" if plan["when"] else ""  # "weekday evenings" -> "weekday evening"
            size = "" if "minute" in o["voice_cue"].lower() else f" It takes about {o['minutes_needed']} minutes."
            paras.append(f"{o['voice_cue']}{size} Any time before {nice_date(o['due'])} is fine{when}. {fit}. "
                         f"If you'd like it, just reply yes. We'll check in on {nice_date(check_in)}.")
            offer = {"opp": o, "reason": fit_reason(s, c), "check_in": check_in.isoformat(), "alternatives": cands[1:4]}
            tokens.append(o["opp_id"])
            parts.append(("volunteer", f"offer {o['opp_id']} ({o['minutes_needed']} min); check-in {short_date(check_in)}"))
            subject = subject or "A short editing job, if you'd like it"
        elif paras or next_due:
            nxt = s["today"] + dt.timedelta(days=FOLLOW_UP_DAYS)
            skill = plan["skills"][0] if plan["skills"] else "volunteer"
            art = "an" if skill[0].lower() in "aeiou" else "a"
            paras.append(f"We don't have {art} {skill} job of {plan['minutes_per_week']} minutes or less open right now. "
                         f"We'll write by {nice_date(nxt)} with the next one that fits.")
            tokens.append(f"NEXT-{nxt.isoformat()}")
            parts.append(("volunteer", f"no fitting task open; follow-up set for {short_date(nxt)}"))
    if not paras:
        return None
    if offer:
        purpose = "volunteer_asks"
    elif reply_to:
        purpose = "direct_reply"
    else:
        purpose = "volunteer_asks"
    body = "Hi Alex,\n\n" + "\n\n".join(paras) + "\n\nThank you,\nQWELL Community Foundation\n\n" + OPT_OUT_LINE
    roles = sorted({r for r, _ in parts})
    return {"to": s["vol_ref"], "channel": "email", "purpose": purpose, "subject": subject or "A note from QWELL",
            "body": body, "related_id": ",".join(dict.fromkeys([ALEX_SIGNUP] + tokens)), "reply_to": reply_to, "offer": offer,
            "parts": parts, "roles": roles, "clock": s["clock"]["now"]}


# --------------------------------------------------------------------------- recording (after a person approves)


def approve(mock: Mock, draft: dict, subject: str = None, body: str = None,
            approved_by: str = "Operations lead") -> dict:
    """Re-check the clock, consent and local pause before recording an offer."""
    s_now = mock.get("/clock")["now"]
    if draft.get("clock") != s_now:
        return {"ok": False, "status": 409, "error": "The clock moved. Reload this draft."}
    purpose = draft["purpose"]
    subject = subject if subject is not None else draft["subject"]
    body = body if body is not None else draft["body"]
    error = approval_error(approved_by, body, subject)
    if error:
        return {"ok": False, "status": error[0], "error": error[1]}
    prefs = mock.get(f"/contact-preferences?entity_id={ALEX_PERSON}")["entities"][0]
    paused = any(p["purpose"] == purpose and p["status"] in BLOCKING for p in prefs["preferences"])
    decision = data_api.contact_check(draft["to"], purpose)
    if decision["decision"] != "allowed" or paused or prefs["do_not_contact"]:
        reason = data_api.reasons(decision) if decision["decision"] != "allowed" else "local pause or do-not-contact"
        return {"ok": False, "status": 409, "error": f"Held (409): {reason}", "decision": decision}
    result = {"ok": True}
    if draft.get("offer"):
        o = draft["offer"]["opp"]
        code, out = mock.call("POST", "/org/assignments", {
            "person_ref": ALEX_SIGNUP, "opp_id": o["opp_id"],
            "note": f"check-in on {draft['offer']['check_in']}; {draft['offer']['reason']}"[:500]})
        if code not in (201, 409) or (code == 409 and out.get("error") != "already_assigned"):
            return {"ok": False, "status": code, "error": f"Assignment refused ({code})"}
        result["assignment"] = out.get("assignment") or out
    code, out = data_api.send_approved(draft["to"], purpose, subject, body, approved_by,
                                       related_id=draft["related_id"], channel=draft["channel"])
    if code != 201:
        reason = data_api.reasons(out["decision"]) if "decision" in out else out["error"]
        return {**out, "ok": False, "status": code, "error": f"Held ({code}): {reason}"}
    result["outbox"] = out["outbox"]
    return result


def shell_owns_clock() -> bool:
    """True when launched by run_demo.py: the demo shell owns the clock, so never reset it or move it back."""
    return os.environ.get("SHELL_OWNS_CLOCK") == "1"


def reset(mock: Mock):
    if shell_owns_clock():
        return {"ok": False, "error": "The demo shell owns the clock (SHELL_OWNS_CLOCK=1): no reset."}
    for path in ("/clock/reset", "/outbox/reset"):
        if mock.call("POST", path, {})[0] != 200:
            raise RuntimeError("mock reset failed")


def jump(mock: Mock, target: str) -> dict:
    """Move the clock to a jump name or ISO time. Earlier than now: reset (clock and outbox), then advance."""
    clock = mock.get("/clock")
    names = {j["name"]: j["to"] for j in clock["suggested_jumps"]}
    to = names.get(target, target)
    t = parse_t(to)
    if t.tzinfo is None or not parse_t(clock["start"]) <= t <= parse_t(clock["end"]):
        raise ValueError("outside scenario clock")
    now = parse_t(clock["now"])
    if t < now:
        if shell_owns_clock():
            return {"ok": False, "error": "That moment has passed. The demo shell owns the clock and it only moves forward."}
        reset(mock)
        now = parse_t(mock.get("/clock")["now"])
    if t > now:
        code, out = mock.call("POST", "/clock/advance", {"to": to})
        if code != 200:
            return {"ok": False, "error": f"advance gave {code}: {out}"}
    return {"ok": True, "now": mock.get("/clock")["now"]}


def next_followup_time(s: dict):
    fut = [f["date"] for f in s["followups"] if f["state"] == "scheduled" and f["date"] > s["today"]]
    if not fut:
        return None
    return f"{min(fut).isoformat()}T09:00:00-06:00"


# --------------------------------------------------------------------------- optional Claude (claude-haiku-5-5)

MODEL = "claude-haiku-5-5"
PRICE_IN, PRICE_OUT = 0.10, 0.50  # USD per million tokens
USAGE = {"calls": 0, "input_tokens": 0, "output_tokens": 0}


def claude_available() -> bool:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return False
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return True


def redact(text: str) -> str:
    text = re.sub(r"[\w.+-]+@[\w.-]+\.\w+", "[EMAIL]", text)
    text = re.sub(r"\(?\b\d{3}\)?[-. ]?\d{3}[-. ]?\d{4}\b", "[PHONE]", text)
    text = re.sub(r"\b\d{5}(?:-\d{4})?\b", "[ZIP]", text)
    text = re.sub(r"\bAlex\b|\bReyes\b", "[NAME]", text)
    return text


def _claude(prompt: str, max_tokens: int = 400) -> str:
    import anthropic
    client = anthropic.Anthropic()
    r = client.messages.create(model=MODEL, max_tokens=max_tokens, messages=[{"role": "user", "content": prompt}])
    u = r.usage
    USAGE["calls"] += 1
    USAGE["input_tokens"] += u.input_tokens
    USAGE["output_tokens"] += u.output_tokens
    cost = (u.input_tokens * PRICE_IN + u.output_tokens * PRICE_OUT) / 1e6
    print(f"[claude] {MODEL} in={u.input_tokens} out={u.output_tokens} cost=${cost:.6f}", flush=True)
    return "".join(b.text for b in r.content if getattr(b, "type", "") == "text")


def usage_cost() -> float:
    return (USAGE["input_tokens"] * PRICE_IN + USAGE["output_tokens"] * PRICE_OUT) / 1e6


def claude_extract(msg: dict) -> dict:
    """Claude's reading of one redacted message; the page shows it beside the rule's reading. Rules win."""
    prompt = ("Read this message a volunteer sent to a nonprofit. Return only JSON with keys "
              "minutes_per_week (integer or null), pause_purposes (list from fundraising_appeals, program_updates, "
              "volunteer_asks, event_invites), keep_purposes (same list), task_done (true/false).\n\n" + redact(msg["body"]))
    raw = _claude(prompt, 2000)
    m = re.search(r"\{.*\}", raw, re.S)
    try:
        return json.loads(m.group(0)) if m else {"error": raw[:200]}
    except ValueError:
        return {"error": raw[:200]}


def claude_polish(draft: dict) -> dict:
    """Ask Claude to smooth a draft; keep the deterministic draft unless every check passes."""
    red = redact(draft["body"])
    prompt = ("Rewrite this email from QWELL Community Foundation in a warm, plain, direct voice: short sentences, "
              "talk to one person, say what happens next, no guilt, no fundraising ask. Keep every date and number "
              "exactly, keep [NAME] as is, keep the last paragraph word for word. Return only the email body.\n\n" + red)
    out = _claude(prompt, 3000).strip()
    nums = lambda t: set(re.findall(r"\d+", t))  # noqa: E731
    checks = {"numbers_same": nums(out) <= nums(red), "says_qwell": "QWELL" in out, "opt_out": OPT_OUT_LINE in out}
    if all(checks.values()):
        return {"ok": True, "body": out.replace("[NAME]", "Alex"), "checks": checks}
    return {"ok": False, "body": draft["body"], "checks": checks}

"""PROTOTYPE-NEXT-STEP-BOARD: one row per person in QWELL's volunteer pipeline, with the stuck reason,
the next step and, for a task offer, the open opportunity that fits and why.

Python 3.9+, standard library only. Reads the mock GREATER API (never a live QWELL system) and
data/org-ops/volunteers.csv for the 14 volunteers who joined without a web signup.

    python app.py                       # page on http://127.0.0.1:8802
    python app.py --cli                 # print the board as a table
    python app.py --clock 2026-12-13T18:00:00-06:00 --cli   # move the mock clock forward first

Nothing is sent. Approving a row records POST /org/assignments and POST /outbox/approved (volunteer_asks)
through the local data API, which records drafts only.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import re
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "_shared"))
import qwell_data as data_api
from http_json import JsonHandler, approval_error, public_data

HERE = Path(__file__).resolve().parent

def _load_style_page():  # QWELL design system (core/design.py); pages render unstyled if it is missing
    try:
        import importlib.util as _ilu
        _p = Path(__file__).resolve().parents[2] / "core" / "design.py"
        _s = _ilu.spec_from_file_location("qwell_design", _p)
        _m = _ilu.module_from_spec(_s)
        _s.loader.exec_module(_m)
        return _m.style_page
    except Exception:
        return lambda page: page


style_page = _load_style_page()
REPO = HERE.parent.parent
DATA = REPO / "data"
sys.path.insert(0, str(REPO))
from core import counts as core  # noqa: E402  shared facts and definitions
from core import presenter  # noqa: E402  presenter mode and the design-system assets
DEFAULT_MOCK = "http://127.0.0.1:8902"
MODEL = "claude-haiku-5-5"
PRICE_IN, PRICE_OUT = 0.10, 0.50  # USD per million tokens

OFFER, CHECK_IN, THANK_NEXT, HAND, QUIET = "offer task", "check in", "thank and next task", "hand to a person", "stay quiet"
DRAFT_STEPS = (OFFER, CHECK_IN, THANK_NEXT)
WAIT_DAYS = 7          # reply or check in after this many days (QWELL's 7-day target)
FIRST_TASK_MAX = 90    # a first task is short: program_notes.md suggests 15 to 45 minutes, or one meetup shift
RECENT_DAYS = 14       # someone who contributed this recently and is fully onboarded gets no ask this week

# ------------------------------------------------------------------ mock API

class Mock:
    def __init__(self, base=DEFAULT_MOCK):
        self.base = base.rstrip("/")

    def call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method=method, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def get(self, path):
        code, out = self.call("GET", path)
        if code != 200:
            raise RuntimeError(f"GET {path} -> {code} {out}")
        return out

# ------------------------------------------------------------------ redaction (runs before any model call)

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]+")
PHONE_RE = re.compile(r"(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}")
ZIP_RE = re.compile(r"\b\d{5}(?:-\d{4})?\b")


def _known_names():
    names = set()
    for r in _read_csv(DATA / "org-ops/volunteer-journey/signups.csv"):
        names.update([r["first_name"], r["last_name"]])
    for r in _read_csv(DATA / "org-ops/volunteers.csv"):
        names.add(r["first_name"])
    return sorted((n for n in names if n), key=len, reverse=True)


_NAMES = None


def redact(text, extra_names=()):
    """Remove emails, phones, ZIPs and every known person name. Local only; nothing leaves the machine."""
    global _NAMES
    if _NAMES is None:
        _NAMES = _known_names()
    t = EMAIL_RE.sub("[email]", text or "")
    t = PHONE_RE.sub("[phone]", t)
    t = ZIP_RE.sub("[zip]", t)
    names = [n for n in list(extra_names) + _NAMES if n]
    if names:
        t = re.sub(r"\b(?:" + "|".join(re.escape(n) for n in names) + r")\b", "[name]", t, flags=re.I)
    return t

# ------------------------------------------------------------------ reading what people said

SKILL_WORDS = {
    "editing": r"proofread|editing|typos|tighten",
    "writing": r"writing|grant",
    "translation": r"translat|traducir|bilingual",
    "Spanish": r"spanish|español",
    "research": r"research|fact-check",
    "data entry": r"data entry|organi[sz]|checklist|spreadsheet|excel|checking details|bookkeeping",
    "spreadsheets": r"spreadsheet|excel|bookkeeping",
    "photography": r"photo|camera",
    "driving": r"driving|\bcar\b|truck|hatchback",
    "event setup": r"event setup|\bsetup\b|set up|block part|haul tables|ayudar en eventos",
    "greeting people": r"greeting|sign-in table|tabling|front desk|welcome table|talking to strangers",
}
INTEREST_PROGRAMS = {
    "P1": r"meetup|newsletter|grant|outreach",
    "P2": r"research|data|survey",
    "P3": r"partner|business|\bapp\b|neighborhood",
    "P4": r"volunteer day|events?\b",
    "P5": r"housing|health|legal|clinic|resource|vivienda|salud|recursos",
}
ES_WORDS = {"hablo", "español", "puedo", "los", "las", "por", "para", "que", "y", "de", "en", "con", "la", "el", "sábados", "mañana"}
EN_WORDS = {"the", "and", "i", "to", "a", "of", "my", "with", "for", "can", "in"}
NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "couple of": 2, "few": 3, "a few": 3, "a couple of": 2}
CRISIS_RE = re.compile(r"suicid|kill myself|end my life|self[- ]harm|hurt myself|can't go on|no reason to live|in danger", re.I)
ACCESS_RE = re.compile(r"wheelchair|step-free|accessib|mobility|seated task|deaf|blind", re.I)
REMOTE_ONLY_RE = re.compile(r"only .{0,40}online|can only|online only|remote only|can't do in-person|cannot do in-person", re.I)
REMOTE_PREF_RE = re.compile(r"online|laptop|(?<!work )from home", re.I)
BUSINESS_RE = re.compile(r"\bI own\b", re.I)


def stated_minutes(text):
    """(most minutes one task should take, the words that said so) from the person's own text; (None, None) when no limit."""
    t = (text or "").lower()
    pats = [r"(\d+)\s*(?:to|-|–)\s*(\d+)\s*min\w*", r"(\d+)\s*min\w*(?:\s+(?:a|per)\s+(?:week|month))?",
            r"\b(\d+|an?|one|two|three|four|(?:a )?couple of|(?:a )?few)\s+hours?\b(?:\s+(?:a|per)\s+(?:week|month))?",
            r"small (?:things|one-off tasks)"]
    for i, rx in enumerate(pats):
        m = re.search(rx, t)
        if not m:
            continue
        if i == 0:
            return int(m.group(2)), m.group(0)
        if i == 1:
            return int(m.group(1)), m.group(0)
        if i == 2:
            n = m.group(1)
            return 60 * (int(n) if n.isdigit() else NUM[n]), m.group(0)
        return 30, m.group(0)
    return None, None


def email_minutes(msgs):
    """The latest 'N minutes a week' the person wrote in an email to QWELL, with its message id."""
    out = None
    for m in sorted(msgs, key=lambda m: m["received_at"]):
        hit = re.search(r"(\d+)\s*minutes?\s+(?:a|per|each)\s+week", m["body"], re.I)
        if hit:
            out = (int(hit.group(1)), m["message_id"])
    return out


def language(text):
    words = re.findall(r"[a-záéíóúñ]+", (text or "").lower())
    es, en = sum(w in ES_WORDS for w in words), sum(w in EN_WORDS for w in words)
    return "es" if es >= 3 and es > en else "en"


def skills_of(text):
    return {k for k, rx in SKILL_WORDS.items() if re.search(rx, text or "", re.I)}


def days_ok(availability, schedule):
    """For an in-person slot: does its weekday fit what the person said? Unknown days count as fitting."""
    a, s = (availability or "").lower(), (schedule or "")
    day = re.match(r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun)", s)
    if not day:
        return True
    weekend = day.group(1) in ("Sat", "Sun")
    says_weekend = bool(re.search(r"weekend|saturday|sunday|sábado", a))
    says_weekday = bool(re.search(r"weekday|monday|tuesday|wednesday|thursday|friday|after work|evening", a))
    if says_weekend or says_weekday:
        return says_weekend if weekend else says_weekday
    return True

# ------------------------------------------------------------------ helpers

def _read_csv(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _d(s):
    return dt.date.fromisoformat(str(s)[:10])


def _nice(day, es=False):
    if es:
        meses = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
        return f"{day.day} de {meses[day.month - 1]}"
    return f"{day.strftime('%B')} {day.day}"


# ------------------------------------------------------------------ the board

STUCK_LABEL = {
    "welcome_reply": "no reply yet", "agreement_never_sent": "agreement never sent", "agreement_unsigned": "agreement unsigned",
    "workspace_invite": "workspace invite not sent", "first_task_offered": "no first task offered",
    "first_task_done": "first task offered, not done", "checkin": "task done, no check-in", "paused": "paused",
}
MISMATCH_LABEL = {
    "time_over_stated": "offered time over stated time", "in_person_to_remote_only": "in-person offer to remote-only",
    "reply_language_differs": "reply language differs from signup", "access_need_no_offer": "access need with no fitting offer",
    "business_in_volunteer_queue": "business in volunteer queue", "duplicate_signup": "duplicate signup",
}
PROCESS_FIX = {
    "welcome_reply": "Send an automatic welcome reply within a day of each signup, with a matched first task in it.",
    "agreement_never_sent": "Send the volunteer agreement with the welcome reply, not as a later step.",
    "agreement_unsigned": "Send one friendly reminder 5 days after the agreement; let a lead see who is past 12 days.",
    "workspace_invite": "Trigger the workspace invite on agreement signature and list misses weekly.",
    "first_task_offered": "Offer a first task from the open remote list in the welcome reply.",
    "first_task_done": "Set a check-in date when a task is offered; check in after 7 days.",
    "checkin": "When a completion is recorded, queue the thank-you and a next task that fits.",
    "time_over_stated": "Filter offers by the minutes the person stated, and update them when they write in.",
    "in_person_to_remote_only": "Filter offers by remote need before a lead sees them.",
    "reply_language_differs": "Reply in the language the person wrote in; keep Spanish templates ready.",
    "access_need_no_offer": "Route access requests to a lead the day they arrive, with fitting remote tasks listed.",
    "business_in_volunteer_queue": "Route 'Partner my business' signups to the CRO automatically.",
    "duplicate_signup": "De-duplicate signups by lower-cased email and phone when they arrive.",
}
ES_TITLES = {
    "OPP-105": "traducir al español el folleto del encuentro de enero (unas 120 palabras)",
    "OPP-305": "traducir al español la hoja informativa para negocios aliados",
    "OPP-503": "traducir al español la introducción de nuestra guía de recursos (dos párrafos)",
}


def load(mock):
    """Everything the board reads, as of the mock's clock."""
    now = dt.datetime.fromisoformat(mock.get("/clock")["now"])
    return {
        "now": now,
        "activation": mock.get("/org/activation"),
        "signups": {r["signup_id"]: r for r in mock.get("/org/signups")},
        "onboarding": {o["person_ref"]: o for o in mock.get("/org/onboarding/status")},
        "opps": mock.get("/org/opportunities"),
        "assignments": mock.get("/org/assignments"),
        "inbox": mock.get("/test-inbox")["messages"],
        "completions": _read_csv(DATA / "org-ops/volunteer-journey/task_completions.csv"),
        "volunteers": {v["volunteer_id"]: v for v in _read_csv(DATA / "org-ops/volunteers.csv")},
    }


def consent(mock, email, signup):
    """Check a supplied form against the current decision. A local edit can only veto."""
    if not signup or "volunteer_asks" not in (signup["ok_to_contact_for"] or "").split(";"):
        return False, "no volunteer_asks consent on this form"
    try:
        ref = data_api.vol_ref_for("signup", signup["signup_id"])
    except data_api.DataApiUnavailable:
        return False, "held, data API down"
    decision = data_api.contact_check(ref, "volunteer_asks")
    return decision["decision"] == "allowed", data_api.reasons(decision)


def match_opps(person, opps, today, exclude=(), need_first=False):
    """Open opportunities that fit, best first, each as (opp, reason)."""
    out = []
    for o in opps:
        if o["status"] != "open" or o["opp_id"] in exclude or _d(o["due"]) < today:
            continue
        remote = o["remote_ok"] is True
        if person["remote_required"] and not remote:
            continue
        if not remote and not days_ok(person["availability"], o["schedule"]):
            continue
        cap = person["minutes"]
        if cap is not None and o["minutes_needed"] > cap:
            continue
        if need_first and o["minutes_needed"] > FIRST_TASK_MAX:
            continue
        opp_skills = set((o["skills"] or "").split(";"))
        spanish_task = "Spanish" in opp_skills
        if person["lang"] == "es" and not spanish_task:
            continue
        if spanish_task and not person["speaks_spanish"]:
            continue
        hits = sorted(person["skills"] & opp_skills - {"Spanish"})
        interest = o["program_id"] in person["programs"]
        score = 3 * len(hits) + (3 if spanish_task else 0) + (2 if interest else 0) \
            + (1 if remote and person["remote_pref"] else 0) + (1 if need_first and o["minutes_needed"] <= 30 else 0)
        bits = ["remote" if remote else f"in person, {o['schedule']}", f"{o['minutes_needed']} min"]
        if cap is not None:
            bits[-1] += f" (you said {person['minutes_said']})"
        if spanish_task:
            bits.append("uses your Spanish")
        if hits:
            bits.append("matches your skills: " + ", ".join(hits))
        if interest:
            bits.append("in a program you asked about")
        bits.append(f"due {_nice(_d(o['due']))}")
        out.append((score, o["minutes_needed"], o["due"], o["opp_id"], o, ", ".join(bits)))
    out.sort(key=lambda x: (-x[0], x[1], x[2], x[3]))
    return [(x[4], x[5]) for x in out]


def build(mock, data=None):
    d = data or load(mock)
    today = d["now"].date()
    opps = d["opps"]
    opp_by_id = {o["opp_id"]: o for o in opps}
    comp_by_ref = {}
    for c in d["completions"]:
        if _d(c["completed_on"]) <= today:
            comp_by_ref.setdefault(c["person_ref"], []).append(c)
    act = {a["person_ref"]: a for a in d["activation"]["items"]}

    # Use only the signup IDs visible at the scenario clock. Intake owns dedupe.
    people = data_api.people()
    groups = {}
    for sid, s in sorted(d["signups"].items(), key=lambda kv: kv[1]["submitted_at"]):
        groups.setdefault(people.get(sid, {}).get("vol_ref", sid), []).append(sid)
    primary = {}
    for g, ids in groups.items():
        for sid in ids:
            primary[sid] = ids[-1]
    members = {ids[-1]: ids for ids in groups.values()}

    rows = []
    for ref, a in act.items():
        if ref in primary and primary[ref] != ref:
            continue  # folded into the latest signup's row
        refs = members.get(ref, [ref])
        s = d["signups"].get(ref)
        v = d["volunteers"].get(ref)
        onb = d["onboarding"].get(ref)
        if s:
            first, has_phone, pref = s["first_name"], bool(s["phone"]), s["preferred_contact"]
            skills_text, avail, interests, notes = s["skills_free_text"] or "", s["availability_free_text"] or "", s["interests_free_text"] or "", s["notes"] or ""
            langs = ""
        else:
            first, has_phone, pref = v["first_name"], False, v["preferred_contact"]
            skills_text, avail, interests, notes, langs = v["skills"].replace(";", ", "), v["availability"], "", "", v["languages"]
        identity = people.get(ref, {})
        vol_ref = identity.get("vol_ref") if s else data_api.vol_ref_for("volunteer", ref)
        first = identity.get("chosen_name", first)
        all_text = " ".join([skills_text, avail, interests])
        # AX is the synthetic story's message namespace. Platform receipts
        # and the kept-out research note are never volunteer plan inputs.
        msgs = [m for m in d["inbox"] if ref == "SU-ALEX" and m["message_id"].startswith("AX-")
                and m["channel"] != "platform" and m["message_id"] != "AX-15"]
        lang = language(all_text)
        minutes, minutes_said = stated_minutes(avail)
        minutes_said = f"\"{minutes_said}\"" if minutes_said else None
        em = email_minutes(msgs)
        if em:
            minutes, minutes_said = em[0], f"about {em[0]} minutes a week in your latest email"
        access = bool(ACCESS_RE.search(all_text))
        remote_only = bool(REMOTE_ONLY_RE.search(avail))
        person = {
            "skills": skills_of(skills_text + " " + langs) | ({"translation"} if re.search(r"spanish|español", skills_text + langs, re.I) else set()),
            "speaks_spanish": lang == "es" or bool(re.search(r"spanish|español|bilingual", skills_text + " " + langs, re.I)),
            "lang": lang, "availability": avail, "minutes": minutes, "minutes_said": minutes_said,
            "remote_required": remote_only or access or bool(REMOTE_PREF_RE.search(avail)),
            "remote_pref": bool(REMOTE_PREF_RE.search(avail)) or remote_only or access,
            "programs": {p for p, rx in INTEREST_PROGRAMS.items() if re.search(rx, interests, re.I)},
        }
        comps = [c for r in refs for c in comp_by_ref.get(r, [])]
        done_opps = {c["opp_id"] for c in comps}

        # Offers on record: mock assignments, offers written in the lead's notes, and the onboarding date.
        offers = [{"opp_id": x["opp_id"], "on": _d(x["created_at"]), "src": x["assignment_id"]}
                  for x in d["assignments"] if x["person_ref"] in refs]
        for m in re.finditer(r"Offered (?:a |an )?(.+?) on (\d{4}-\d{2}-\d{2})", notes):
            said = m.group(1).lower().replace("-", " ")
            o = next((o for o in opps if " ".join(o["title"].lower().split()[:2]) in said), None)
            offers.append({"opp_id": o["opp_id"] if o else None, "on": _d(m.group(2)), "src": "lead's note"})
        if onb and onb["first_task_offered_on"] and not onb["first_task_done_on"] and not offers:
            offers.append({"opp_id": None, "on": _d(onb["first_task_offered_on"]), "src": "onboarding status"})
        open_offers = [x for x in offers if x["opp_id"] not in done_opps and not (x["opp_id"] is None and onb and onb["first_task_done_on"])]
        open_offers = sorted(open_offers, key=lambda x: x["on"])[-1:]  # a newer offer replaces an older one

        # Stuck reason: the first missing onboarding step, plus the mismatch checks.
        stuck, days = None, None
        if onb and onb["stuck_at"]:
            stuck, days = onb["stuck_at"], onb["stuck_for_days"]
            if stuck == "agreement_signed":
                stuck = "agreement_unsigned" if onb["agreement_sent_on"] else "agreement_never_sent"
        if len(refs) > 1:
            first_day = min(_d(d["signups"][r]["submitted_at"]) for r in refs)
            if stuck == "welcome_reply":
                days = (today - first_day).days
        mism = []
        for x in open_offers:
            o = opp_by_id.get(x["opp_id"])
            if not o:
                continue
            if minutes is not None and o["minutes_needed"] > minutes:
                mism.append("time_over_stated")
            if (remote_only or access) and o["remote_ok"] is not True:
                mism.append("in_person_to_remote_only")
        if lang != "en" and s and s["first_reply_on"] and not re.search(r"in spanish|en español", notes, re.I):
            mism.append("reply_language_differs")
        fitting_remote = match_opps(dict(person, remote_required=True), opps, today, exclude=done_opps)
        if access and not any(opp_by_id.get(x["opp_id"]) and opp_by_id[x["opp_id"]]["remote_ok"] is True for x in open_offers):
            mism.append("access_need_no_offer")
        is_business = bool(s and ("Partner my business" in (s["how_to_help"] or "") or BUSINESS_RE.search(skills_text)))
        if is_business:
            mism.append("business_in_volunteer_queue")
        if len(refs) > 1:
            mism.append("duplicate_signup")
        mism = list(dict.fromkeys(mism))

        row = {"ref": ref, "refs": refs, "chosen_name": first, "first_name": first, "vol_ref": vol_ref, "status": a["status"], "stuck_at": stuck, "stuck_days": days,
               "mismatches": mism, "next_step": None, "why": "", "opp": None, "reason": "", "handoff_to": None,
               "fitting_remote": [], "consent": "", "channel": None, "to": None, "subject": None, "draft": None,
               "lang": lang, "open_offers": [{"opp_id": x["opp_id"], "on": x["on"].isoformat(), "src": x["src"]} for x in open_offers],
               "minutes": minutes, "recognition": None}

        def hand(to, why, list_remote=False):
            row.update(next_step=HAND, handoff_to=to, why=why)
            if list_remote:
                row["fitting_remote"] = [{"opp_id": o["opp_id"], "title": o["title"], "reason": r} for o, r in fitting_remote[:5]]

        recent = sorted(comps, key=lambda c: c["completed_on"])
        last_contrib = a["last_contribution_on"]
        decision = (data_api.contact_check(vol_ref, "volunteer_asks") if vol_ref else
                    {"decision": "hold_for_person", "hold": ["unlinked record"]})
        row["consent"] = data_api.reasons(decision)
        if CRISIS_RE.search(all_text + " " + " ".join(m["body"] for m in msgs)):
            hand("a person on the team, now", "Words that suggest the person may be in crisis. Share 988 (call or text), "
                 "The Trevor Project 1-866-488-7386 or text START to 678-678, Trans Lifeline 877-565-8860, 911 in danger.")
        elif is_business:
            hand("CRO", "A business owner asking to partner; belongs with the CRO and revenue, not volunteer placement")
        elif access:
            hand("General Operations Lead", "Access request: needs a step-free site with a seated task, or remote work. A person replies and confirms.", True)
        elif decision["decision"] != "allowed":
            row.update(next_step=QUIET, why="Held: " + row["consent"])
        else:
            bad_offer = any(m in mism for m in ("time_over_stated", "in_person_to_remote_only"))
            oldest = open_offers[0] if open_offers else None
            if oldest and not bad_offer and (today - oldest["on"]).days < WAIT_DAYS:
                check_on = oldest["on"] + dt.timedelta(days=WAIT_DAYS)
                row.update(next_step=QUIET, why=f"Task offered {_nice(oldest['on'])}; check in on {_nice(check_on)}")
            elif oldest and not bad_offer:
                o = opp_by_id.get(oldest["opp_id"])
                row.update(next_step=CHECK_IN, why=f"Task offered {_nice(oldest['on'])}, not done", opp=o and _opp_brief(o),
                           reason="the task already offered")
                row["_offered_on"] = oldest["on"]
            elif recent and stuck is None and last_contrib and (today - _d(last_contrib)).days < RECENT_DAYS:
                row.update(next_step=QUIET, why=f"Contributed {_nice(_d(last_contrib))} and fully onboarded; no ask this week")
            else:
                step = THANK_NEXT if (recent or last_contrib) else OFFER
                taken = done_opps | {x["opp_id"] for x in open_offers}
                fits = match_opps(person, opps, today, exclude=taken, need_first=step == OFFER)
                if not fits:
                    hand("General Operations Lead", "No open task fits what this person told us; a person picks one")
                else:
                    o, reason = fits[0]
                    row.update(next_step=step, opp=_opp_brief(o), reason=reason,
                               why="replace an offer that doesn't fit" if bad_offer else ("thank, then offer a next task" if step == THANK_NEXT else "first task offer"))
            if recent:
                row["recognition"] = {"on": recent[-1]["completed_on"], "note": recent[-1]["note"], "completion_id": recent[-1]["completion_id"]}
        if row["next_step"] in DRAFT_STEPS:
            row["channel"] = "sms" if pref == "text" and has_phone else "email"
            row["to"] = vol_ref
            row["subject"], row["draft"] = draft(row, s, d, today, opp_by_id)
        row.pop("_offered_on", None)
        rows.append(row)
    rows.sort(key=lambda r: (r["ref"].startswith("V"), r["ref"]))
    shared = core.report(_source(), today)
    return public_data({"as_of": d["now"].isoformat(), "rows": rows, "recurring": recurring(rows, shared["stuck"]),
            "activation_counts": shared["activation"]["counts"],
            "definitions": {k: shared[k]["definition"] for k in ("activation", "stuck")}})


_SOURCE = None


def _source():
    global _SOURCE
    if _SOURCE is None:
        _SOURCE = core.Source(DATA)
    return _SOURCE


def _opp_brief(o):
    return {k: o[k] for k in ("opp_id", "title", "minutes_needed", "remote_ok", "schedule", "due", "voice_cue", "skills", "program_id")}

# ------------------------------------------------------------------ drafts (templates in QWELL's voice)

def draft(row, signup, d, today, opp_by_id):
    """(subject, body) from a template in QWELL's voice. English or Spanish, email or SMS."""
    es = row["lang"] == "es"
    name, o, step = row["first_name"], row["opp"], row["next_step"]
    waited = signup and not signup["first_reply_on"] and (today - _d(signup["submitted_at"])).days > WAIT_DAYS
    misfit = any(m in row["mismatches"] for m in ("time_over_stated", "in_person_to_remote_only"))
    paras = []
    opening = []
    if "duplicate_signup" in row["mismatches"]:
        opening.append("Gracias por escribirnos dos veces, y perdón por no haberte respondido antes." if es else
                       "You signed up with us twice, and we didn't answer either time. I'm sorry you had to wait. Thank you for trying again.")
    elif waited:
        opening.append("Gracias por ofrecer tu ayuda, y perdón por tardar tanto en responder." if es else
                       "Thank you for offering to help QWELL, and I'm sorry it took us this long to get back to you.")
    elif misfit:
        opening.append("La última tarea que te ofrecimos no encajaba con lo que nos dijiste. Perdón por eso." if es else
                       "The last task we offered you didn't fit what you told us. Sorry about that.")
    elif step == OFFER:
        opening.append("Gracias por ofrecer tu ayuda a QWELL." if es else "Thank you for offering to help QWELL.")
    if "reply_language_differs" in row["mismatches"]:
        opening.append("Nuestro primer mensaje te llegó en inglés. Lo sentimos; de aquí en adelante te escribimos en español." if es else
                       "Our first reply went out in English. From now on we'll write to you in your language.")
    rec = row["recognition"]
    if rec and step == THANK_NEXT:
        when = _nice(_d(rec["on"]), es)
        opening.append(f"Gracias por tu tarea del {when}: \"{rec['note']}\"" if es else
                       f"Thank you for the task you finished on {when}: \"{rec['note']}\" It helped.")
    elif step == THANK_NEXT:
        opening.append("Gracias por tu ayuda con QWELL." if es else "Thank you for helping QWELL.")
    if opening:
        paras.append(" ".join(opening))
    if step == CHECK_IN:
        on = row.get("_offered_on")
        what = f"\"{o['title']}\"" if o else ("la tarea que te mandamos" if es else "the task we sent you")
        if on:
            what += f" (del {_nice(on, True)})" if es else f" on {_nice(on)}"
        paras.append(f"Solo queríamos saber cómo va {what}." if es else f"Just checking in on {what}. How's it going?")
        paras.append("Si ya no te queda bien, no pasa nada. Respóndenos y buscamos otra cosa que te sirva." if es else
                     "If it doesn't suit you anymore, that's completely fine. Reply and tell us, and we'll find something that fits better.")
        subject = "¿Cómo va tu tarea con QWELL?" if es else "Checking in on your QWELL task"
    else:
        if es:
            title = ES_TITLES.get(o["opp_id"], o["title"])
            task = [f"Tenemos una tarea que creemos que te queda bien: {title}.",
                    f"Son unos {o['minutes_needed']} minutos" + (" y la puedes hacer desde casa." if o["remote_ok"] is True else "."),
                    f"La necesitamos antes del {_nice(_d(o['due']), True)}."]
        else:
            task = [f"Here's a task we think fits you: {o['title']}.", o["voice_cue"], f"Why we picked it: {row['reason']}."]
        paras.append(" ".join(task))
        extra = []
        if row["stuck_at"] in ("agreement_never_sent", "agreement_unsigned"):
            extra.append("También te mandaremos nuestro acuerdo de voluntariado, corto y para firmar en línea." if es else
                         "We'll also send our short volunteer agreement to sign online.")
        if row["stuck_at"] == "workspace_invite":
            extra.append("También te mandaremos la invitación a nuestro espacio de voluntariado esta semana." if es else
                         "We'll send your invite to our volunteer workspace this week too.")
        if extra:
            paras.append(" ".join(extra))
        paras.append("Si te interesa, responde \"sí\" y te mandamos todo lo que necesitas. Si no es buen momento, también está bien." if es else
                     "If you'd like it, reply yes and we'll send everything you need. If it isn't a good fit, tell us and we'll suggest something else. No pressure either way.")
        if es:
            subject = "Una tarea para ti con QWELL"
        elif "duplicate_signup" in row["mismatches"] or waited:
            subject = "Sorry for the wait, and a first task from QWELL"
        elif step == THANK_NEXT:
            subject = "Thank you, and a next task from QWELL"
        else:
            subject = "A volunteer task that fits you, from QWELL" if misfit else "A first volunteer task from QWELL"
    paras.append("Gracias,\nEl equipo de voluntariado de QWELL" if es else "Thank you,\nThe volunteer team at QWELL Community Foundation")
    if row["channel"] == "sms":
        paras.append("Mensaje de QWELL. Responde STOP para no recibir más mensajes de voluntariado." if es else
                     "From QWELL. Reply STOP to opt out of volunteer messages.")
    else:
        paras.append("Recibes este correo de QWELL porque pediste saber de oportunidades de voluntariado. Para darte de baja (opt out), responde \"unsubscribe\"." if es else
                     "You're getting this from QWELL because you asked to hear about volunteer opportunities. To opt out, reply \"unsubscribe\" and we'll stop.")
    greeting = f"Hola, {name}:" if es else f"Hi {name},"
    return subject, "\n\n".join([greeting] + paras)


def recurring(rows, stuck):
    """Stuck reasons from core (one definition, shared with the digest); the board's own mismatch checks from rows."""
    counts = {code: [p["ref"] for p in members] for code, members in stuck["members"].items()}
    for r in rows:
        for code in r["mismatches"]:
            counts.setdefault(code, []).append(r["ref"])
    out = [{"reason": c, "label": STUCK_LABEL.get(c) or MISMATCH_LABEL[c], "count": len(refs), "people": refs, "fix": PROCESS_FIX[c]}
           for c, refs in counts.items()]
    return sorted(out, key=lambda x: (-x["count"], x["reason"]))

# ------------------------------------------------------------------ optional Claude (redacted fields only)

def claude_available():
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return False
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


def claude_prompt(row):
    """The only text a model sees: redacted, with the name replaced by a placeholder."""
    body = row["draft"].replace(row["first_name"], "{first_name}")
    body = redact(body, extra_names=[row["first_name"]]).replace("[name]", "{first_name}")
    return ("You write short volunteer messages for QWELL, an Austin LGBTQIA+ nonprofit. Voice: warm, plain, direct; "
            "talk to one person; short sentences; say what happens next; never guilt; no points or rankings. "
            "Rewrite the draft below. Keep the placeholder {first_name}, the task, every number and date, the language, "
            "and the last line (who it is from and how to opt out) exactly. Reply with the message only.\n\n" + body)


_POLISHED = {}  # template draft -> Claude's version, so reloading the page doesn't pay twice


def _polish_one(client, r):
    """Claude's version of one row's draft, or the template when the reply breaks a rule. Returns (draft, in, out)."""
    msg = client.messages.create(model=MODEL, max_tokens=3000, messages=[{"role": "user", "content": claude_prompt(r)}])
    text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
    ok = "{first_name}" in text and "QWELL" in text and re.search(r"unsubscribe|opt out|\bstop\b", text, re.I)
    return (text.replace("{first_name}", r["first_name"]) if ok else r["draft"]), msg.usage.input_tokens, msg.usage.output_tokens


def claude_polish(rows, log=print, wait=True):
    """Polish every draft with Claude, 8 calls at a time; each template is polished once per server run (_POLISHED).
    wait=False (the page): apply what is already polished and finish the rest in the background, so the page never
    waits on the model; a reload shows the polished drafts."""
    import anthropic
    from concurrent.futures import ThreadPoolExecutor
    todo = {}
    for r in rows:
        if not r["draft"]:
            continue
        if r["draft"] in _POLISHED:
            r["draft"] = _POLISHED[r["draft"]]
        elif r["draft"] not in _PENDING:
            todo.setdefault(r["draft"], r.copy())

    def run():
        client = anthropic.Anthropic()
        with ThreadPoolExecutor(8) as pool:
            results = list(pool.map(lambda tr: (tr[0], _polish_one(client, tr[1])), todo.items()))
        tin = sum(x[1][1] for x in results)
        tout = sum(x[1][2] for x in results)
        for template, (draft, _, _) in results:
            _POLISHED[template] = draft
            _PENDING.discard(template)
        cost = tin / 1e6 * PRICE_IN + tout / 1e6 * PRICE_OUT
        log(f"Claude {MODEL}: {len(results)} drafts, {tin} input tokens, {tout} output tokens, ${cost:.4f} this run", flush=True)
        return tin, tout, cost

    if not todo:
        return 0, 0, 0.0
    _PENDING.update(todo)
    if not wait:
        threading.Thread(target=run, daemon=True).start()
        return None
    out = run()
    for r in rows:
        r["draft"] = _POLISHED.get(r["draft"], r["draft"])
    return out


_PENDING = set()  # templates being polished in the background right now

# ------------------------------------------------------------------ approve

def approve(mock, items):
    """items: [{ref, subject, body}]. Rebuilds the board, so only rows whose next step drafts a message pass."""
    board = {r["ref"]: r for r in build(mock)["rows"]}
    results = []
    for it in items:
        r = board.get(it.get("ref"))
        res = {"ref": it.get("ref")}
        body, subject = (it.get("body") or "").strip(), (it.get("subject") or "").strip()
        actor = it.get("approved_by", "Operations lead")
        error = approval_error(actor, body, subject)
        if not r or r["next_step"] not in DRAFT_STEPS:
            res.update(status=409, result="refused: " + (r["why"] if r else "unknown row"))
        elif error:
            res.update(status=error[0], result="refused: " + error[1])
        else:
            system = "signup" if r["ref"].startswith("SU-") else "volunteer"
            vol_ref = data_api.vol_ref_for(system, r["ref"])
            check = data_api.contact_check(vol_ref, "volunteer_asks")
            if not vol_ref or vol_ref != r["vol_ref"] or check["decision"] != "allowed":
                res.update(status=409, result="held: " + data_api.reasons(check))
                results.append(res)
                continue
            if r["next_step"] in (OFFER, THANK_NEXT):
                code, out = mock.call("POST", "/org/assignments", {"person_ref": r["ref"], "opp_id": r["opp"]["opp_id"],
                                                                     "note": f"Board: {r['reason']}"[:500]})
                res["assignment"] = out.get("assignment", {}).get("assignment_id") if code == 201 else f"{code} {out.get('error')}"
                if code != 201:
                    res.update(status=code, result="refused by /org/assignments; nothing recorded in the outbox")
                    results.append(res)
                    continue
            try:
                code, reply = data_api.send_approved(vol_ref, "volunteer_asks",
                    (subject or r["subject"]) if r["channel"] == "email" else None,
                    body, actor, related_id=r["ref"], channel=r["channel"])
            except data_api.DataApiUnavailable:
                res.update(status=503, result="held, data API down")
            else:
                if code == 201:
                    ob = reply["outbox"]
                    res.update(status=201, result="recorded, not sent", outbox=ob["id"],
                               warnings=ob["warnings"], to=ob["to"])
                else:
                    reason = data_api.reasons(reply["decision"]) if "decision" in reply else reply["error"]
                    res.update(status=code, result=f"held ({code}): {reason}")
        results.append(res)
    return results

# ------------------------------------------------------------------ CLI table

def print_table(board, out=sys.stdout):
    w = out.write
    w(f"Next-step board as of {board['as_of']}  ({len(board['rows'])} rows)\n\n")
    hdr = f"{'person':<18}{'status':<16}{'stuck reason':<44}{'next step':<21}{'task / hand-off':<36}reason\n"
    w(hdr + "-" * len(hdr) + "\n")
    for r in board["rows"]:
        st = (STUCK_LABEL.get(r["stuck_at"], "") + (f" {r['stuck_days']}d" if r["stuck_days"] is not None else "")) if r["stuck_at"] else "-"
        reasons = ", ".join([st] + [MISMATCH_LABEL[m] for m in r["mismatches"]])
        target = (r["opp"]["opp_id"] + " " + r["opp"]["title"])[:34] if r["opp"] else (f"to {r['handoff_to']}" if r["handoff_to"] else "")
        why = r["reason"] if r["opp"] and r["next_step"] != CHECK_IN else r["why"]
        if r["fitting_remote"]:
            why += "; fitting remote: " + ", ".join(x["opp_id"] for x in r["fitting_remote"])
        w(f"{'+'.join(r['refs']):<18}{r['status']:<16}{reasons[:43]:<44}{r['next_step']:<21}{target:<36}{why}\n")
    counts = {}
    for r in board["rows"]:
        counts[r["next_step"]] = counts.get(r["next_step"], 0) + 1
    w("\nRows per next step: " + ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())) + "\n")
    w(f"Activation counts: {board['activation_counts']}\n  Definition: {board['definitions']['activation']}\n\n"
      f"Recurring stuck points\n  Stuck-reason definition: {board['definitions']['stuck']}\n")
    for x in board["recurring"]:
        w(f"  {x['count']:>3}  {x['label']:<38}{x['fix']}\n")

# ------------------------------------------------------------------ web page

PAGE = (HERE / "page.html")


class Handler(JsonHandler):
    mock = None

    def do_GET(self):
        self.path = self.path.split("?", 1)[0]  # ?details=0 picks presenter mode in the browser
        if self.path in ("/", "/index.html"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            return self.wfile.write(style_page(PAGE.read_bytes()))
        got = presenter.asset(self.path)
        if got:
            self.send_response(200)
            self.send_header("Content-Type", got[1])
            self.end_headers()
            return self.wfile.write(got[0])
        if self.path == "/api/board":
            try:
                board = build(self.mock)
                if claude_available():
                    claude_polish(board["rows"], wait=False)
                for row in board["rows"]:
                    row.pop("first_name")  # template alias for the chosen name
                return self.send_json(200, board)
            except data_api.DataApiUnavailable:
                return self.send_json(503, {"error": "held, data API down"})
            except (OSError, RuntimeError, ValueError):
                return self.send_json(502, {"error": "held, mock API down"})
        self.send_json(404, {"error": "not_found"})

    def do_POST(self):
        if self.path != "/api/approve":
            return self.send_json(404, {"error": "not_found"})
        try:
            items = self.read_json(list)
            if not items or any(not isinstance(it, dict) or
                                not all(isinstance(it.get(k, ""), str) for k in ("ref", "body", "subject"))
                                for it in items):
                raise ValueError
        except ValueError:
            return self.send_json(400, {"error": "expected a nonempty JSON array of drafts"})
        try:
            results = approve(self.mock, items)
        except data_api.DataApiUnavailable:
            return self.send_json(503, {"error": "held, data API down"})
        except (OSError, RuntimeError, ValueError):
            return self.send_json(502, {"error": "held, mock API down"})
        if all(r["status"] >= 400 for r in results):
            return self.send_json(results[0]["status"], {"error": results[0]["result"], "results": results})
        self.send_json(200, {"results": results})

    def log_message(self, *a):
        pass


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--mock", default=os.environ.get("MOCK_API", DEFAULT_MOCK), help=f"mock API base URL (default {DEFAULT_MOCK})")
    ap.add_argument("--port", type=int, default=8802)
    ap.add_argument("--cli", action="store_true", help="print the board as a table and exit")
    ap.add_argument("--clock", help="move the mock clock forward to this ISO time first (it never moves back)")
    args = ap.parse_args(argv)
    mock = Mock(args.mock)
    if args.clock:
        code, out = mock.call("POST", "/clock/advance", {"to": args.clock})
        if code != 200:
            print(f"clock not moved: {out}", file=sys.stderr)
    if args.cli:
        board = build(mock)
        if claude_available():
            claude_polish(board["rows"])
        print_table(board)
        return
    Handler.mock = mock
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Next-step board on http://127.0.0.1:{args.port}  (mock API {args.mock}; drafts from "
          f"{'Claude ' + MODEL if claude_available() else 'templates'})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

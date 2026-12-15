"""Scenario clock, Alex's story, contact preferences, a fake outbox and a test inbox.

Routes: /clock, /story, /contact-preferences, /outbox, /test-inbox.

Nothing here sends anything. A message posted to /outbox is kept in memory with
status "recorded_not_sent" and disappears when the server restarts. Every answer
about Alex or about contact preferences is "as of the scenario clock", which is
shared with the other extensions through ctx["clock"]["now"].
"""
from __future__ import annotations

import datetime as dt
import re

PURPOSES = ("fundraising_appeals", "program_updates", "volunteer_asks", "event_invites")
OUTBOX_PURPOSES = PURPOSES + ("direct_reply",)  # direct_reply: a one-to-one answer to a message the person sent
CHANNELS = ("email", "sms")
SUPPRESSING = ("opted_out", "paused")
MAX_ITEMS = 200  # stored outbox items; the oldest drop off first
MAX_SUPPRESSED = 200
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]+)$")
SAFE_DOMAIN = re.compile(r"(^|\.)example(\.(com|org|net))?$", re.I)
OPT_OUT_WORDS = re.compile(r"unsubscribe|opt[ -]?out|\bstop\b|change what you get", re.I)
ALEX_IDS = ("P-ALEX", "SU-ALEX", "V-ALEX", "D-ALEX")
CST = dt.timezone(dt.timedelta(hours=-6))


def _parse(s):
    s = str(s).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    t = dt.datetime.fromisoformat(s)
    if t.tzinfo is None:
        t = t.replace(tzinfo=CST)
    return t


def _fmt(t):
    return t.astimezone(CST).replace(microsecond=0).isoformat()


def _norm_phone(s):
    d = re.sub(r"\D", "", str(s))
    if len(d) == 11 and d.startswith("1"):
        d = d[1:]
    return d if len(d) == 10 else None


def _fake_phone(d):
    return d is not None and d[:3] == "512" and d[3:6] == "555" and 100 <= int(d[6:]) <= 199


def register(route, ctx):
    LOCK = ctx["LOCK"]
    CLOCK = ctx["clock"]
    cfg = ctx["json"]("story/clock.json")
    START, END = _parse(cfg["start"]), _parse(cfg["end"])
    CLOCK.setdefault("start", cfg["start"])
    CLOCK.setdefault("event_day", cfg["event_day"])
    CLOCK.setdefault("end", cfg["end"])
    CLOCK.setdefault("now", cfg["start"])
    JUMPS = {j["name"]: j for j in cfg["suggested_jumps"]}

    import json as _json
    timeline = [_json.loads(line) for line in (ctx["DATA"] / "story" / "alex_timeline.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    for e in timeline:
        e["_t"] = _parse(e["at"])
    EVENT_BY_ID = {e["event_id"]: e for e in timeline}
    profile = ctx["json"]("story/alex_profile.json")
    PROFILE_HISTORY = [{**h, "_t": _parse(h["at"])} for h in profile["history"]]
    PERSON = profile["person"]

    # Contact preference history, as plain strings (the csv loader would turn ids like "1" into ints).
    import csv as _csv
    with (ctx["DATA"] / "shared" / "contact_preferences_history.csv").open(encoding="utf-8") as f:
        history = list(_csv.DictReader(f))
    PREF = {}      # entity_id -> list of change rows, in time order
    ENTITY = {}    # entity_id -> (entity_type, email)
    BY_EMAIL = {}  # lower-case email -> set of entity_ids
    for r in history:
        r["_t"] = _parse(r["effective_at"])
        PREF.setdefault(r["entity_id"], []).append(r)
        ENTITY[r["entity_id"]] = (r["entity_type"], r["email"])
        BY_EMAIL.setdefault(r["email"].lower(), set()).add(r["entity_id"])
    for rows in PREF.values():
        rows.sort(key=lambda r: r["_t"])
    # Entities with no change yet (every purpose no_record) still exist: every donor and volunteer.
    for rel, etype, key in (("fundraising/donors.csv", "donor", "donor_id"), ("org-ops/volunteers.csv", "volunteer", "volunteer_id")):
        with (ctx["DATA"] / rel).open(encoding="utf-8") as f:
            for row in _csv.DictReader(f):
                ENTITY.setdefault(row[key], (etype, row["email"]))
                BY_EMAIL.setdefault(row["email"].lower(), set()).add(row[key])
    ALIASES = {a: "P-ALEX" for a in ALEX_IDS}
    BY_PHONE = {_norm_phone(PERSON["phone"]): {"P-ALEX"}}
    with (ctx["DATA"] / "fundraising" / "do_not_contact.csv").open(encoding="utf-8") as f:
        DNC = {r["email"].lower(): r for r in _csv.DictReader(f)}

    STATE = {"items": [], "suppressed": [], "next_id": 1, "next_sx": 1}

    def now():
        with LOCK:
            return _parse(CLOCK["now"])

    def status_at(eid, purpose, t):
        last = None
        for r in PREF.get(eid, []):
            if r["_t"] <= t:
                if r["purpose"] == purpose:
                    last = r
            else:
                break
        if not last:
            return {"purpose": purpose, "status": "no_record", "channel": None, "updated_at": None, "source": None, "note": None}
        return {"purpose": purpose, "status": last["new_status"], "channel": last["channel"], "updated_at": last["effective_at"],
                "source": last["source"], "note": last["note"] or None}

    def entity_view(eid, t):
        etype, email = ENTITY[eid]
        return {"entity_type": etype, "entity_id": eid, "email": email, "do_not_contact": email.lower() in DNC,
                "preferences": [status_at(eid, p, t) for p in PURPOSES]}

    def story_events(t):
        return [e for e in timeline if e["_t"] <= t]

    def public(e):
        return {k: v for k, v in e.items() if not k.startswith("_")}

    # ------------------------------------------------------------------ clock

    def clock_view():
        t = now()
        return {"now": _fmt(t), "start": cfg["start"], "event_day": cfg["event_day"], "end": cfg["end"], "timezone": cfg["timezone"],
                "suggested_jumps": [{**j, "reachable": _parse(j["to"]) >= t} for j in cfg["suggested_jumps"]],
                "how": "POST /clock/advance with {\"days\": n}, {\"hours\": n} or {\"to\": \"<iso time or jump name>\"}. POST /clock/reset goes back to start."}

    @route("GET", r"/clock")
    def get_clock(q, body):
        return 200, clock_view()

    @route("POST", r"/clock/advance")
    def advance(q, body):
        body = body or {}
        keys = [k for k in ("days", "hours", "to") if k in body]
        if len(keys) != 1:
            return 400, {"error": "give exactly one of days, hours or to", "example": {"days": 7}}
        k = keys[0]
        with LOCK:
            old = _parse(CLOCK["now"])
            if k in ("days", "hours"):
                n = body[k]
                if isinstance(n, bool) or not isinstance(n, (int, float)):
                    return 400, {"error": f"{k} must be a number"}
                if n < 0:
                    return 400, {"error": "the clock never moves backwards; use POST /clock/reset to start over", "now": _fmt(old)}
                n = min(n, 400 if k == "days" else 400 * 24)
                new = old + (dt.timedelta(days=n) if k == "days" else dt.timedelta(hours=n))
            else:
                target = body["to"]
                if isinstance(target, str) and target in JUMPS:
                    target = JUMPS[target]["to"]
                try:
                    new = _parse(target)
                except (TypeError, ValueError):
                    return 400, {"error": "to must be an ISO time such as 2026-12-08T09:00:00-06:00, or a jump name", "jumps": list(JUMPS)}
                if new < old:
                    return 409, {"error": "the clock never moves backwards; use POST /clock/reset to start over", "now": _fmt(old)}
            capped = new > END
            new = min(new, END)
            CLOCK["now"] = _fmt(new)
        arrived = [{"event_id": e["event_id"], "at": e["at"], "kind": e["kind"], "subject": e["subject"]}
                   for e in timeline if old < e["_t"] <= new]
        return 200, {"now": _fmt(new), "previous": _fmt(old), "capped_at_end": capped, "story_events_now_visible": arrived}

    @route("POST", r"/clock/reset")
    def reset_clock(q, body):
        with LOCK:
            CLOCK["now"] = cfg["start"]
        return 200, {"now": cfg["start"], "note": "The outbox is separate; POST /outbox/reset clears it."}

    # ------------------------------------------------------------------ story

    @route("GET", r"/story/alex")
    def get_story(q, body):
        t = now()
        items = story_events(t)
        if q.get("kind"):
            items = [e for e in items if e["kind"] == q["kind"]]
        if q.get("track"):
            items = [e for e in items if q["track"] in e["tracks"]]
        if q.get("since"):
            try:
                s = _parse(q["since"])
            except ValueError:
                return 400, {"error": "since must be an ISO time"}
            items = [e for e in items if e["_t"] > s]
        return 200, {"as_of": _fmt(t), "count": len(items), "events": [public(e) for e in items]}

    @route("GET", r"/story/alex/events/(?P<event_id>[A-Za-z0-9-]+)")
    def get_story_event(q, body, event_id):
        e = EVENT_BY_ID.get(event_id.upper())
        if not e or e["_t"] > now():  # events after the clock haven't happened yet
            return 404, {"error": "not_found"}
        return 200, public(e)

    @route("GET", r"/story/alex/profile")
    def get_profile(q, body):
        t = now()
        state = {}
        for h in PROFILE_HISTORY:
            if h["_t"] > t:
                continue
            node = state
            *parents, leaf = h["path"].split(".")
            for p in parents:
                node = node.setdefault(p, {})
            node[leaf] = h["value"]
        prefs = state.setdefault("contact", {}).setdefault("preferences", {})
        state["contact"]["preferences"] = {p: prefs.get(p, {"status": "no_record", "channel": None, "since": None, "change_id": None}) for p in PURPOSES}
        return 200, {"as_of": _fmt(t), "person": PERSON, "state": state, "privacy": profile["privacy"]}

    # ------------------------------------------------------------------ contact preferences

    @route("GET", r"/contact-preferences")
    def get_prefs(q, body):
        t = now()
        if q.get("entity_id"):
            eid = ALIASES.get(q["entity_id"].upper(), q["entity_id"].upper())
            ids = [eid] if eid in ENTITY else []
        elif q.get("email"):
            ids = sorted(BY_EMAIL.get(q["email"].strip().lower(), ()))
        else:
            return 400, {"error": "give ?email= or ?entity_id="}
        if not ids:
            return 404, {"error": "not_found", "note": "No donor, volunteer or person with that email or id."}
        out = [entity_view(i, t) for i in ids]
        if q.get("purpose"):
            for o in out:
                o["preferences"] = [p for p in o["preferences"] if p["purpose"] == q["purpose"]]
        return 200, {"as_of": _fmt(t), "entities": out}

    # ------------------------------------------------------------------ outbox

    def match(to, channel):
        if channel == "email":
            return sorted(BY_EMAIL.get(to.lower(), ()))
        return sorted(BY_PHONE.get(_norm_phone(to), ()))

    @route("POST", r"/outbox")
    def post_outbox(q, body):
        body = body or {}
        channel = body.get("channel")
        need = ["to", "channel", "purpose", "body"] + (["subject"] if channel != "sms" else [])
        if body.get("purpose") == "direct_reply":
            need.append("related_id")
        missing = [k for k in need if not isinstance(body.get(k), str) or not body.get(k).strip()]
        if missing:
            return 400, {"error": "missing_fields", "fields": missing}
        if channel not in CHANNELS:
            return 400, {"error": "unknown_channel", "allowed": list(CHANNELS)}
        purpose = body["purpose"]
        if purpose not in OUTBOX_PURPOSES:
            return 400, {"error": "unknown_purpose", "allowed": list(OUTBOX_PURPOSES)}
        to = body["to"].strip()
        if channel == "email":
            m = EMAIL_RE.match(to)
            if not m or not SAFE_DOMAIN.search(m.group(1)):
                return 400, {"error": "fake_addresses_only", "detail": "Use an address on example.org, example.com, example.net or a .example site."}
        elif not _fake_phone(_norm_phone(to)):
            return 400, {"error": "fake_addresses_only", "detail": "Use a phone number from 512-555-0100 to 512-555-0199."}
        t = now()
        ids = match(to, channel)
        reason = detail = None
        if channel == "email" and to.lower() in DNC:
            reason, detail = "do_not_contact", f"{to} is on data/fundraising/do_not_contact.csv ({DNC[to.lower()]['reason']})."
        elif purpose != "direct_reply":
            for eid in ids:
                s = status_at(eid, purpose, t)
                if s["status"] in SUPPRESSING:
                    reason = f"preference_{s['status']}"
                    detail = f"{eid} has {purpose} {s['status']} since {s['updated_at']} ({s['source']})."
                    break
        with LOCK:
            if reason:
                sx = {"id": f"SX-{STATE['next_sx']:04d}", "at": _fmt(t), "to": to, "channel": channel, "purpose": purpose,
                      "subject": body.get("subject"), "related_id": body.get("related_id"), "reason": reason}
                STATE["next_sx"] += 1
                STATE["suppressed"] = (STATE["suppressed"] + [sx])[-MAX_SUPPRESSED:]
                return 409, {"suppressed": True, "reason": reason, "detail": detail, "id": sx["id"], "as_of": _fmt(t)}
            warnings = []
            if purpose != "direct_reply":
                if not ids or all(status_at(i, purpose, t)["status"] == "no_record" for i in ids):
                    warnings.append(f"no_consent_on_record: nothing says this person agreed to {purpose}; a person should decide")
                if not OPT_OUT_WORDS.search(body["body"]):
                    warnings.append("no_opt_out_line: every message should say how to opt out")
            dup = next((i for i in STATE["items"] if i["to"].lower() == to.lower() and i["purpose"] == purpose
                        and (i.get("subject") or "") == (body.get("subject") or "")), None)
            if dup:
                warnings.append(f"possible_duplicate: {dup['id']} has the same recipient, purpose and subject")
            item = {"id": f"OB-{STATE['next_id']:04d}", "at": _fmt(t), "status": "recorded_not_sent", "to": to, "channel": channel,
                    "purpose": purpose, "subject": body.get("subject"), "body": body["body"], "related_id": body.get("related_id"),
                    "matched": [{"entity_type": ENTITY[i][0], "entity_id": i} for i in ids], "warnings": warnings}
            STATE["next_id"] += 1
            STATE["items"] = (STATE["items"] + [item])[-MAX_ITEMS:]
        return 201, item

    @route("GET", r"/outbox")
    def get_outbox(q, body):
        with LOCK:
            items, sup = list(STATE["items"]), list(STATE["suppressed"])
        return 200, {"as_of": _fmt(now()), "note": "Recorded only. Nothing here was sent to anyone.", "count": len(items),
                     "items": items, "suppressed": sup}

    @route("GET", r"/outbox/(?P<item_id>[A-Za-z0-9-]+)")
    def get_outbox_item(q, body, item_id):
        with LOCK:
            item = next((i for i in STATE["items"] + STATE["suppressed"] if i["id"] == item_id.upper()), None)
        return (200, item) if item else (404, {"error": "not_found"})

    @route("POST", r"/outbox/reset")
    def reset_outbox(q, body):
        with LOCK:
            STATE.update(items=[], suppressed=[], next_id=1, next_sx=1)
        return 200, {"ok": True, "count": 0}

    # ------------------------------------------------------------------ test inbox

    @route("GET", r"/test-inbox")
    def test_inbox(q, body):
        t = now()
        msgs = [e for e in story_events(t) if e["to"] == "qwell"]
        if q.get("since"):
            try:
                s = _parse(q["since"])
            except ValueError:
                return 400, {"error": "since must be an ISO time"}
            msgs = [e for e in msgs if e["_t"] > s]
        out = [{"message_id": e["event_id"], "received_at": e["at"], "from_name": e["from_name"], "from_email": e["from_address"],
                "to": e["to_address"], "channel": e["channel"], "subject": e["subject"], "body": e["body"], "in_reply_to": e["in_reply_to"]}
               for e in msgs]
        return 200, {"as_of": _fmt(t), "count": len(out), "messages": out,
                     "note": "Messages to QWELL that have arrived by the scenario clock. Outbox items never arrive here."}

"""Track 4 (Privacy-First by Design): two mock phones, account recovery and research separation.

Two devices, "phone-a" and "phone-b". An anonymous account holds a salted hash of a recovery
code and a few harmless preferences. Survey answers go to a separate research store under a
random submission id, with no account id, no device and no exact time. The /inspect routes show
exactly what each component received, and POST /privacy/check applies
data/privacy/recovery/field_policy.json to any record.

    POST /devices/{device}/account        create an anonymous account; the recovery code is shown once
    POST /devices/{device}/preferences    {"preferences": {...}}  checked against the account-store policy
    POST /devices/{device}/survey         {"answers": {...}}      stored with no account link
    GET  /devices/{device}                what the phone itself holds
    POST /recovery/start                  {"device", "anonymous_id"}
    POST /recovery/complete               {"recovery_id", "recovery_code"}  401 with attempts_left; 429 when locked
    GET  /recovery/limits                 what can and can't be recovered without the code
    POST /recovery/reset                  clear all in-memory state
    GET  /research/lookup?anonymous_id=   always 0 matches: the research store keeps no account id
    GET  /research/aggregates             the release snapshot, with the small cell withheld
    GET  /inspect/account-store | research-store[?all=1] | logs | agent-context | crm
    GET  /privacy/policy                  field_policy.json
    POST /privacy/check                   {"component", "record"} -> pass or hold with reasons

State lives in memory under ctx["LOCK"] and resets when the server restarts. The wall clock
(ctx["now"]) is used only for attempt windows, the lockout and recovery expiry. Logs never hold a
recovery code, a survey answer or an anonymous id. No client IP is read or stored.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import re
import secrets

DEVICES = ("phone-a", "phone-b")
ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"  # no 0/O/1/I
BLOCKED = ("FAG", "FGT", "DYK", "TRNY", "TRAP", "SHEM", "KKK", "NAZ", "NGR", "NGA", "KYK", "SPAZ", "CUNT", "CNT",
           "FUK", "FCK", "FUC", "FKN", "STFU", "WTF", "DTF", "CUM", "SEX", "XXX", "TWAT", "SLUT", "WHR", "RAPE",
           "ANAL", "PUSS", "WANK", "JEW", "GAY", "HATE", "H8", "KYS", "DEAD", "GUN", "666", "69", "420")
MAX_FAILED = 5                       # failed proofs per anonymous id before a lockout
FAIL_WINDOW = dt.timedelta(minutes=15)   # failures older than this are forgotten
LOCKOUT = dt.timedelta(minutes=15)
RECOVERY_TTL = dt.timedelta(minutes=10)  # a started recovery must be completed within this
PBKDF2_ROUNDS = 20000
SURVEY_ID = "wellbeing-short"
SURVEY_VERSION = "2026-11"
SAFE_NAME = re.compile(r"^[a-z][a-z0-9_]{0,39}$")

LIMITS = {
    "with_the_code": [
        "Your anonymous account, its points and history, and your saved preferences come back on the new phone.",
        "The old phone is signed out, the code you used stops working, and a new code is shown once.",
    ],
    "never_moves": [
        "Survey answers. They were saved without your account, so there is nothing to move and nothing that "
        "could show them on the new phone.",
        "The 'survey done' marker on the old phone. It stays on that phone.",
    ],
    "without_the_code": [
        "QWELL can't restore the account. It holds no email or identity to check you against, so nobody, "
        "including QWELL staff or a support agent, can let you back in another way.",
        "Your survey answers stay in the research store. QWELL can't find, move or delete them for you, because "
        "nothing says which answers are yours.",
    ],
    "next_step_without_the_code": ("Start a new account on the new phone, set your preferences again, and keep the "
                                   "new recovery code somewhere safe, such as a password manager."),
    "attempt_limit": f"{MAX_FAILED} wrong codes lock recovery for that account for {int(LOCKOUT.total_seconds() // 60)} minutes.",
}


# --------------------------------------------------------------------------- the policy check (pure)
def _shown(name, markers) -> str | None:
    """A field name is repeated in a message only if it's a plain identifier and carries no marker."""
    name = str(name)
    if SAFE_NAME.match(name) and not any(m.lower() in name.lower() for m in markers):
        return name
    return None


def _value_problem(spec: dict, value) -> bool:
    t = spec.get("type")
    if t == "string":
        if not isinstance(value, str):
            return True
        if "max_length" in spec and len(value) > spec["max_length"]:
            return True
        if "pattern" in spec and not re.search(spec["pattern"], value):
            return True
    elif t == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            return True
        if "min" in spec and value < spec["min"] or "max" in spec and value > spec["max"]:
            return True
    elif t == "boolean":
        if not isinstance(value, bool):
            return True
    elif t == "list":
        if not isinstance(value, list):
            return True
        return any(_value_problem(spec.get("items", {}), v) for v in value)
    elif t == "object":
        if not isinstance(value, dict):
            return True
    if "enum" in spec and t != "list" and value not in spec["enum"]:
        return True
    return False


def _strings(obj, path=()):
    """Yield (path, text) for every string value, with the path as a tuple of keys."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _strings(v, path + (str(k),))
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v, path)
    elif isinstance(obj, str):
        yield path, obj


def check_record(policy: dict, component: str, record, markers=()) -> dict:
    """Apply field_policy.json to one record. Returns the decision, the reasons, the flagged field
    names and the general rules involved. Messages name fields and never repeat a value."""
    comp = policy["components"][component]
    reasons, fields, rules = [], [], []
    unexpected = set()  # raw key paths already held as unexpected

    def flag(msg, path):
        if msg not in reasons:
            reasons.append(msg)
        if path and path not in fields:
            fields.append(path)

    def walk(spec_fields, required, obj, prefix, raw=()):
        for key, val in obj.items():
            shown = _shown(key, markers)
            path = prefix + shown if shown else None
            if key not in spec_fields:
                unexpected.add(raw + (str(key),))
                flag(f"Unexpected field: {path}" if path else
                     "Unexpected field (name not shown, because it isn't a plain field name)", path)
                hits = [r["id"] for r in policy["general_rules"] if str(key).lower() in r["field_names"]
                        and (r["applies_to"] == "all" or component in r["applies_to"])]
                rules.append({"field": path or "(name not shown)", "rules": hits or ["allowlist-only"]})
                continue
            spec = spec_fields[key]
            if _value_problem(spec, val):
                flag(f"Value not allowed for field: {path}", path)
            elif spec.get("type") == "object":
                walk(spec.get("fields", {}), spec.get("required", []), val, f"{path}.", raw + (str(key),))
        for name in required:
            if name not in obj:
                flag(f"Missing field: {prefix}{name}", prefix + name)

    if not isinstance(record, dict):
        return {"decision": "hold", "reasons": ["Record must be a JSON object"], "fields": [], "rules": []}
    walk(comp["fields"], comp.get("required", []), record, "")
    if not comp.get("survey_markers_allowed"):
        for keys, text in _strings(record):
            if any(keys[:i] in unexpected for i in range(1, len(keys) + 1)):
                continue  # already held as an unexpected field
            if any(m in text for m in markers):
                path = ".".join(keys) if keys and all(_shown(k, markers) for k in keys) else None
                flag(f"Survey marker in field: {path}" if path else "Survey marker in a field", path)
                rules.append({"field": path or "(name not shown)", "rules": ["no-survey-answers-outside-research"]})
    return {"decision": "hold" if reasons else "pass", "reasons": reasons, "fields": fields, "rules": rules}


# --------------------------------------------------------------------------- helpers
def _code(groups: int, size: int = 4) -> str:
    while True:
        raw = "".join(secrets.choice(ALPHABET) for _ in range(groups * size))
        if not any(w in raw for w in BLOCKED):
            return "-".join(raw[i:i + size] for i in range(0, len(raw), size))


def _norm(code) -> str:
    raw = re.sub(r"[^A-Z0-9]", "", str(code or "").upper())
    return raw[2:] if len(raw) == 18 and raw.startswith("RC") else raw  # "RC-" is optional when typing


def _hash(code: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", _norm(code).encode(), salt, PBKDF2_ROUNDS)
    return f"pbkdf2_sha256${PBKDF2_ROUNDS}${salt.hex()}${dk.hex()}"


def _verify(code: str, verifier: str) -> bool:
    _, rounds, salt, want = verifier.split("$")
    dk = hashlib.pbkdf2_hmac("sha256", _norm(code).encode(), bytes.fromhex(salt), int(rounds))
    return hmac.compare_digest(dk.hex(), want)


_DUMMY = _hash("RC-NOTA-REAL-CODE-0000")  # so an unknown id costs the same time as a wrong code


def _week(ts: str) -> str:
    y, w, _ = dt.date.fromisoformat(ts[:10]).isocalendar()
    return f"{y}-W{w:02d}"


def register(route, ctx):
    LOCK = ctx["LOCK"]
    policy = ctx["json"]("privacy/recovery/field_policy.json")
    marker_file = ctx["json"]("privacy/recovery/survey_marker.json")
    markers = tuple(marker_file["all_markers"])
    aggregate = ctx["json"]("privacy/recovery/withheld_aggregate.json")
    sample = []
    for line in (ctx["DATA"] / "privacy/recovery/research_store_sample.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            import json as _json
            sample.append(_json.loads(line))

    S = {}

    def reset_state():
        S.clear()
        S.update({
            "accounts": {},        # anonymous_id -> account store record
            "devices": {d: {"session": None, "preferences_cache": None, "surveys_done_here": []} for d in DEVICES},
            "research": [],        # rows received this session
            "logs": [],
            "agent": [],
            "crm": [],             # nothing in this mock writes here
            "fails": {},           # claimed anonymous_id -> [wall-clock datetimes]
            "locked_until": {},    # claimed anonymous_id -> wall-clock datetime
            "recoveries": {},      # recovery_id -> {anonymous_id, device, started}
        })

    reset_state()

    def log(**fields):
        line = {"seq": len(S["logs"]) + 1, "scenario_day": ctx["clock"]["now"][:10], **fields}
        S["logs"].append(line)

    def agent(**fields):
        S["agent"].append(fields)

    def bad_device(device):
        return (404, {"error": "unknown_device", "devices": list(DEVICES)}) if device not in DEVICES else None

    def lock_state(aid, now):
        until = S["locked_until"].get(aid)
        if until and now < until:
            return int((until - now).total_seconds()) + 1
        if until:
            S["locked_until"].pop(aid, None)
        S["fails"][aid] = [t for t in S["fails"].get(aid, []) if now - t < FAIL_WINDOW]
        return 0

    # ----------------------------------------------------------------------- devices
    @route("POST", r"/devices/(?P<device>[A-Za-z0-9-]+)/account")
    def create_account(q, body, device):
        if (e := bad_device(device)):
            return e
        with LOCK:
            dev = S["devices"][device]
            if dev["session"]:
                log(component="account", event="account_exists", device=device, status=409)
                return 409, {"error": "device_already_signed_in",
                             "message": "This phone is already signed in. Use POST /recovery/reset to start over."}
            while True:
                aid = "anon-" + _code(2).replace("-", "")
                if aid not in S["accounts"]:
                    break
            code = "RC-" + _code(4)
            S["accounts"][aid] = {"anonymous_id": aid, "recovery_verifier": _hash(code),
                                  "created_week": _week(ctx["clock"]["now"]), "preferences": {}}
            dev.update({"session": aid, "preferences_cache": {}})
            log(component="account", event="account_created", device=device, status=201)
        return 201, {"anonymous_id": aid, "recovery_code": code, "shown_once": True, "device": device,
                     "message": ("Write down your anonymous id and this recovery code, or keep them in a password "
                                 "manager. QWELL keeps only a scrambled form of the code and can't show it again.")}

    @route("POST", r"/devices/(?P<device>[A-Za-z0-9-]+)/preferences")
    def save_preferences(q, body, device):
        if (e := bad_device(device)):
            return e
        prefs = (body or {}).get("preferences")
        if not isinstance(prefs, dict):
            return 400, {"error": "preferences_required", "example": {"preferences": {"language": "es", "topics": ["housing"]}}}
        with LOCK:
            dev = S["devices"][device]
            aid = dev["session"]
            if not aid:
                return 401, {"error": "not_signed_in", "message": "Create an account or recover one on this phone first."}
            acct = S["accounts"][aid]
            merged = {**acct["preferences"], **prefs}
            res = check_record(policy, "account_store", {**acct, "preferences": merged}, markers)
            if res["decision"] == "hold":
                log(component="account", event="preferences_held", device=device, status=422, fields=res["fields"])
                agent(task="preference_help", outcome="held", next_step="remove_held_fields")
                return 422, {"error": "held_by_privacy_check", "stored": False, **res}
            acct["preferences"] = merged
            dev["preferences_cache"] = dict(merged)
            log(component="account", event="preferences_saved", device=device, status=200)
            agent(task="preference_help", outcome="saved", preference_keys=sorted(merged), next_step="none")
        return 200, {"saved": True, "preferences": merged}

    @route("POST", r"/devices/(?P<device>[A-Za-z0-9-]+)/survey")
    def submit_survey(q, body, device):
        if (e := bad_device(device)):
            return e
        answers = (body or {}).get("answers")
        if not isinstance(answers, dict):
            return 400, {"error": "answers_required", "example": {"answers": {
                "lack_companionship": 2, "feel_left_out": 2, "feel_isolated": 3, "part_of_a_community": "unsure",
                "feel_valued_member": 3, "anything_else": "optional free text"}}}
        with LOCK:
            dev = S["devices"][device]
            if not dev["session"]:
                return 401, {"error": "not_signed_in", "message": "The survey is inside the app; sign in first."}
            answers = dict(answers)
            if all(isinstance(answers.get(k), int) and not isinstance(answers.get(k), bool)
                   for k in ("lack_companionship", "feel_left_out", "feel_isolated")):
                answers.setdefault("loneliness_score",
                                   answers["lack_companionship"] + answers["feel_left_out"] + answers["feel_isolated"])
            taken = {r["submission_id"] for r in S["research"]} | {r["submission_id"] for r in sample}
            while True:
                sid = "sub_" + secrets.token_hex(6)
                if sid not in taken:
                    break
            row = {"submission_id": sid, "survey_id": SURVEY_ID, "survey_version": SURVEY_VERSION,
                   "submitted_week": _week(ctx["clock"]["now"]), "answers": answers}
            res = check_record(policy, "research_store", row, markers)
            if res["decision"] == "hold":
                log(component="research", event="survey_held", status=422)
                return 422, {"error": "held_by_privacy_check", "stored": False, **res}
            S["research"].append(row)
            if SURVEY_ID not in dev["surveys_done_here"]:
                dev["surveys_done_here"].append(SURVEY_ID)
            log(component="research", event="survey_stored", status=200)  # no device, no account, no answers
        return 200, {"stored": True, "survey_id": SURVEY_ID, "submitted_week": row["submitted_week"],
                     "receipt": ("Thanks. Your answers were saved without your account. This receipt can't be used "
                                 "to look them up, and neither can your account.")}

    @route("GET", r"/devices/(?P<device>[A-Za-z0-9-]+)")
    def device_state(q, body, device):
        if (e := bad_device(device)):
            return e
        with LOCK:
            dev = S["devices"][device]
            return 200, {"device": device, "signed_in": bool(dev["session"]), "anonymous_id": dev["session"],
                         "preferences_cache": dev["preferences_cache"], "surveys_done_here": list(dev["surveys_done_here"]),
                         "note": "The phone keeps a 'survey done' marker so it doesn't ask again. It keeps no answers and no submission id."}

    # ----------------------------------------------------------------------- recovery
    @route("POST", r"/recovery/start")
    def recovery_start(q, body):
        body = body or {}
        device, aid = body.get("device"), str(body.get("anonymous_id") or "").strip()
        if (e := bad_device(device)):
            return e
        if not aid:
            return 400, {"error": "anonymous_id_required"}
        now = ctx["now"]()
        with LOCK:
            wait = lock_state(aid, now)
            if wait:
                log(component="recovery", event="recovery_locked", device=device, status=429, attempts_left=0)
                agent(task="account_recovery_help", outcome="locked", attempts_left=0, next_step="wait_then_try_again")
                return 429, {"error": "locked", "attempts_left": 0, "retry_after_seconds": wait,
                             "next_step": "Wait, then try again with your recovery code."}
            rid = secrets.token_hex(8)
            S["recoveries"][rid] = {"anonymous_id": aid, "device": device, "started": now}
            left = MAX_FAILED - len(S["fails"][aid])
            log(component="recovery", event="recovery_started", device=device, status=200, attempts_left=left)
            agent(task="account_recovery_help", outcome="started", attempts_left=left, next_step="none")
        # The same answer whether or not the account exists, so ids can't be tested here.
        return 200, {"recovery_id": rid, "device": device, "attempts_left": left,
                     "expires_in_seconds": int(RECOVERY_TTL.total_seconds()),
                     "next": "POST /recovery/complete {\"recovery_id\": ..., \"recovery_code\": ...}"}

    @route("POST", r"/recovery/complete")
    def recovery_complete(q, body):
        body = body or {}
        rid, code = body.get("recovery_id"), body.get("recovery_code")
        if not rid or not code:
            return 400, {"error": "recovery_id_and_recovery_code_required"}
        now = ctx["now"]()
        with LOCK:
            rec = S["recoveries"].get(str(rid))
            if not rec:
                return 404, {"error": "unknown_recovery_id"}
            aid, device = rec["anonymous_id"], rec["device"]
            if now - rec["started"] > RECOVERY_TTL:
                S["recoveries"].pop(str(rid), None)
                log(component="recovery", event="recovery_expired", device=device, status=410)
                agent(task="account_recovery_help", outcome="expired", next_step="try_again")
                return 410, {"error": "recovery_expired", "next_step": "Start recovery again."}
            wait = lock_state(aid, now)
            if wait:
                log(component="recovery", event="recovery_locked", device=device, status=429, attempts_left=0)
                agent(task="account_recovery_help", outcome="locked", attempts_left=0, next_step="wait_then_try_again")
                return 429, {"error": "locked", "attempts_left": 0, "retry_after_seconds": wait,
                             "next_step": "Wait, then try again with your recovery code."}
            acct = S["accounts"].get(aid)
            ok = _verify(str(code), acct["recovery_verifier"] if acct else _DUMMY) and acct is not None
            if not ok:
                S["fails"][aid].append(now)
                left = MAX_FAILED - len(S["fails"][aid])
                if left <= 0:
                    S["locked_until"][aid] = now + LOCKOUT
                    S["fails"][aid] = []
                    S["recoveries"].pop(str(rid), None)
                    log(component="recovery", event="recovery_locked", device=device, status=429, attempts_left=0)
                    agent(task="account_recovery_help", outcome="locked", attempts_left=0, next_step="wait_then_try_again")
                    return 429, {"error": "locked", "attempts_left": 0, "retry_after_seconds": int(LOCKOUT.total_seconds()),
                                 "next_step": ("Too many wrong codes. Wait 15 minutes. If the code is lost, see "
                                               "GET /recovery/limits for what you can do.")}
                log(component="recovery", event="recovery_failed", device=device, status=401, attempts_left=left)
                agent(task="account_recovery_help", outcome="wrong_proof", attempts_left=left, next_step="try_again")
                return 401, {"error": "wrong_recovery_code", "attempts_left": left,
                             "next_step": "Check the code and try again. If it's lost, see GET /recovery/limits."}
            # Success: move the session, sign out other phones, rotate the code.
            S["recoveries"].pop(str(rid), None)
            S["fails"][aid] = []
            signed_out = []
            for name, dev in S["devices"].items():
                if dev["session"] == aid and name != device:
                    dev["session"] = None
                    signed_out.append(name)
            new_code = "RC-" + _code(4)
            acct["recovery_verifier"] = _hash(new_code)
            S["devices"][device].update({"session": aid, "preferences_cache": dict(acct["preferences"])})
            log(component="recovery", event="recovery_completed", device=device, status=200)
            agent(task="account_recovery_help", outcome="recovered", preference_keys=sorted(acct["preferences"]),
                  next_step="none")
            prefs = dict(acct["preferences"])
        return 200, {"recovered": True, "anonymous_id": aid, "device": device, "preferences": prefs,
                     "signed_out_devices": signed_out, "new_recovery_code": new_code, "shown_once": True,
                     "not_moved": LIMITS["never_moves"],
                     "message": "The code you used no longer works. Keep the new one somewhere safe."}

    @route("GET", r"/recovery/limits")
    def recovery_limits(q, body):
        return 200, LIMITS

    @route("POST", r"/recovery/reset")
    def recovery_reset(q, body):
        with LOCK:
            reset_state()
        return 200, {"reset": True, "devices": list(DEVICES)}

    # ----------------------------------------------------------------------- research
    @route("GET", r"/research/lookup")
    def research_lookup(q, body):
        return 200, {"matches": [], "count": 0, "searchable_by": ["submission_id", "survey_id", "submitted_week"],
                     "explanation": ("The research store keeps no anonymous id, device or contact, so there is no way "
                                     "to find answers from an account. This holds for the member, for anyone holding "
                                     "their phone, for QWELL staff and for agents.")}

    @route("GET", r"/research/aggregates")
    def research_aggregates(q, body):
        return 200, {"measure": aggregate["measure"], "group_by": aggregate["group_by"],
                     "denominator": aggregate["denominator"], "floor": aggregate["floor"],
                     "cells": [{k: c[k] for k in ("submitted_week", "submissions", "often", "display", "withheld")}
                               for c in aggregate["cells"]],
                     "total_often_all_weeks": "withheld",
                     "snapshot": "Release snapshot. Submissions made in this session appear after the next daily release."}

    # ----------------------------------------------------------------------- inspect
    @route("GET", r"/inspect/account-store")
    def inspect_accounts(q, body):
        with LOCK:
            return 200, {"component": "account_store", "records": [dict(a, preferences=dict(a["preferences"]))
                                                                   for a in S["accounts"].values()]}

    @route("GET", r"/inspect/research-store")
    def inspect_research(q, body):
        with LOCK:
            rows = sorted(S["research"], key=lambda r: r["submission_id"])
            out = {"component": "research_store", "preloaded_sample_rows": len(sample),
                   "received_this_session": rows,
                   "note": "Rows are sorted by submission id, so their order says nothing about when they arrived."}
            if str(q.get("all", "")).lower() in ("1", "true", "yes"):
                out["all_rows"] = sorted(sample + rows, key=lambda r: r["submission_id"])
            return 200, out

    @route("GET", r"/inspect/logs")
    def inspect_logs(q, body):
        with LOCK:
            return 200, {"component": "logs", "lines": [dict(x) for x in S["logs"]]}

    @route("GET", r"/inspect/agent-context")
    def inspect_agent(q, body):
        with LOCK:
            return 200, {"component": "agent_context", "items": [dict(x) for x in S["agent"]]}

    @route("GET", r"/inspect/crm")
    def inspect_crm(q, body):
        with LOCK:
            return 200, {"component": "crm", "records": list(S["crm"]),
                         "note": "Nothing in this mock writes to a CRM. If your prototype has one, it should stay this way for GREATER data."}

    # ----------------------------------------------------------------------- privacy check
    @route("GET", r"/privacy/policy")
    def privacy_policy(q, body):
        return 200, policy

    @route("POST", r"/privacy/check")
    def privacy_check(q, body):
        body = body or {}
        comp, record = body.get("component"), body.get("record")
        if not comp:
            return 400, {"error": "component_required", "components": sorted(policy["components"])}
        if comp not in policy["components"]:
            return 404, {"error": "unknown_component", "components": sorted(policy["components"])}
        if not isinstance(record, dict):
            return 400, {"error": "record_must_be_an_object"}
        res = check_record(policy, comp, record, markers)
        with LOCK:
            log(component="privacy_check", event="privacy_check", checked_component=comp, decision=res["decision"],
                fields=res["fields"])
            if res["decision"] == "hold":
                agent(task="privacy_review", outcome="held", next_step="remove_held_fields")
        return 200, {"component": comp, **res, "stored": False,
                     "logged": "the decision and the held field names only, never values"}

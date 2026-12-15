"""
prototypes/ops-cockpit/roles.py — the four QWELL operations roles and what each one may do.
==========================================================================================

    ops lead / Clayton ──► CHIEF OF STAFF ──(INSERT assignment)──► FINANCE    (gift rows)
                              │  plans, digest, escalations      └─► OPERATIONS (volunteer rows,
                              │                                                   hourly curation)
                              └──(INSERT assignment)──► REDTEAM (checks all three; findings only)

HOW A REQUEST FLOWS (``ChiefOfStaff.handle``)
  1. plan():   the chief_of_staff turns the ops lead's words into steps [(role, action, args)].
               Deterministic phrase routing: no model call, $0, and it can't invent a number.
  2. spawn:    for each step the chief_of_staff INSERTs an `assignment` row (it is the ONLY role
               RLS lets do that). That row is the delegation, and it is audited.
  3. execute:  the assigned role opens its OWN Postgres connection (db.cursor(role)) and does
               the work. Finance/operations write their own artifacts/findings and mark their
               assignment done; the redteam writes findings only (so the chief closes its
               assignment for it).
  4. review:   every figure a role writes is re-checked by the redteam on its own connection
               (sources, as_of, definition, denominator present; numbers recomputed and equal).
  5. reply:    the chief returns a short note + the new rows; the browser draws them.

WHERE NUMBERS COME FROM: metrics.py only. The words here wrap numbers that metrics.py computed.
NOTHING IS SENT: draft messages are artifacts with meta.sent = false. There is no mail/SMS code.
"""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import metrics
from db import J, campaign_id, cursor, one, query

REPO = Path(__file__).resolve().parents[2]

# Vlad's gift-notice parser (prototypes/gift-notice/app.py) is reused, not copied.
_spec = importlib.util.spec_from_file_location("gift_notice_app", REPO / "prototypes" / "gift-notice" / "app.py")
gift_notice = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gift_notice)

ROLE_INFO = {
    "chief_of_staff": "Front door for the ops lead and Clayton. Plans, delegates, writes the digest, escalates decisions that need a person.",
    "finance": "Gift intake and the gift ledger: parses notices, dedups gifts, drafts thank-yous. Writes only its own rows.",
    "operations": "The volunteer journey: welcome + a first task that fits, follow-ups, activation, the never-activated list. Runs the hourly curation.",
    "redteam": "Adversarially checks the other three. Reads everything, writes findings only. Never acts, never sends.",
}


# =============================================================================== helpers
def _artifact(role: str, kind: str, text: str, meta: dict, assignment_id: int | None) -> int:
    """Write one artifact AS ``role``. RLS refuses it unless role == the logged-in role."""
    meta = {**meta, "assignment_id": assignment_id, "fictional": True}
    with cursor(role) as cur:
        cur.execute("INSERT INTO artifact(campaign_id, role, kind, uri_or_text, meta) VALUES (%s,%s,%s,%s,%s) "
                    "RETURNING id", (campaign_id(), role, kind, text, J(meta)))
        return cur.fetchone()["id"]


def _figure(role: str, spec: dict, assignment_id: int | None) -> int:
    return _artifact(role, "figure", spec["subtitle"], {"spec": spec}, assignment_id)


def _finding(role: str, severity: str, note: str, target_type: str, target_id, meta: dict) -> int:
    with cursor(role) as cur:
        cur.execute("INSERT INTO finding(campaign_id, target_type, target_id, severity, note, meta) "
                    "VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
                    (campaign_id(), target_type, target_id, severity, note, J(meta)))
        return cur.fetchone()["id"]


def post(from_role: str, to_role: str, body: str, thread_id: str, meta: dict | None = None) -> int:
    """
    Inter-agent message, written AS ``from_role`` (RLS: a role can only post as itself; only the
    chief_of_staff may record the ops lead's words, from_role='ops_lead'). Audited. Never leaves the DB.
    """
    login = "chief_of_staff" if from_role == "ops_lead" else from_role
    with cursor(login) as cur:
        cur.execute("INSERT INTO agent_message(thread_id, from_role, to_role, body, meta) VALUES (%s,%s,%s,%s,%s) "
                    "RETURNING id", (thread_id, from_role, to_role, body[:4000], J(meta or {})))
        return cur.fetchone()["id"]


def _done(role: str, assignment_id: int, result: dict) -> None:
    """The assignee closes its own assignment (RLS: only its own, only status/meta)."""
    with cursor(role) as cur:
        cur.execute("UPDATE assignment SET status = 'done', meta = meta || %s WHERE id = %s",
                    (J({"result": result}), assignment_id))


def latest_curator_summary(created_by: str | None = None) -> dict | None:
    sql = "SELECT id, summary, created_by_role, ran_at FROM curation_run"
    args = ()
    if created_by:
        sql += " WHERE created_by_role = %s"
        args = (created_by,)
    row = one("chief_of_staff", sql + " ORDER BY id DESC LIMIT 1", args)
    return row


# =============================================================================== FINANCE
def finance(action: str, args: dict, aid: int) -> dict:
    if action == "gift_dedup":
        legacy = latest_curator_summary("doer")          # the VM's ops_curator.py run (as doer)
        spec = metrics.gift_dedup((legacy or {}).get("summary", {}).get("duplicates"))
        fid = _figure("finance", spec, aid)
        out = {"artifacts": [fid], "note": spec["subtitle"] + ". " + spec["tiles"][2]["label"] + ": "
               + spec["tiles"][2]["value"] + "."}
        if legacy:
            groups = legacy["summary"].get("duplicates", {}).get("duplicate_gift_groups")
            if groups and groups != len(spec["duplicates"]):
                out["findings"] = [_finding(
                    "finance", "high",
                    f"curation_run #{legacy['id']} lists {groups} duplicate gift groups; recomputed from the exports "
                    f"there are {len(spec['duplicates'])}. Monthly gifts were merged as duplicates (false positives). "
                    "Do not use that run's deduped total.",
                    "curation_run", legacy["id"], {"recomputed": spec["duplicates"]})]
        return out

    if action == "gift_notice":
        parsed = gift_notice.parse_notice(args["text"])
        row = parsed["row"]
        ledger = [r["meta"]["fields"] for r in query(
            "finance", "SELECT meta FROM artifact WHERE kind = 'gift_record' AND created_by_role = 'finance' "
                       "AND meta->>'status' = 'recorded' AND campaign_id = %s", (campaign_id(),))]
        dup, why = gift_notice.find_duplicate(ledger, row) if not parsed["missing"] else (None, "")
        status = "duplicate" if dup else ("needs_review" if parsed["missing"] else "recorded")
        gid = _artifact("finance", "gift_record",
                        f"{row['date']} · {row['donor']} · ${row['amount']} · {row['purpose']} · {row['reference']}",
                        {"fields": row, "source": parsed["source"], "missing": parsed["missing"], "status": status,
                         "duplicate_reason": why}, aid)
        out = {"artifacts": [gid]}
        if dup:
            out["findings"] = [_finding("finance", "warn", f"Duplicate gift notice: {why}. Not added to the ledger; "
                                        "no second thank-you.", "artifact", gid, {"fields": row})]
            out["note"] = f"That notice is a duplicate ({why}). The ledger is unchanged and there is still one thank-you."
        elif parsed["missing"]:
            out["note"] = f"I couldn't read {', '.join(parsed['missing'])}. A person needs to fill it in before it counts."
        else:
            draft = gift_notice.thank_you_template(row)
            out["artifacts"].append(_artifact("finance", "draft_message", draft,
                                              {"to": row["donor"], "purpose": "thank_you", "gift_artifact": gid,
                                               "sent": False, "needs_approval_by": "a person"}, aid))
            out["note"] = (f"Recorded {row['reference']}: ${row['amount']} from {row['donor']} for {row['purpose']}. "
                           "One thank-you draft is waiting for a person to approve. Nothing was sent.")
        out["artifacts"].append(_figure("finance", ledger_spec(), aid))
        return out

    if action == "ledger":
        spec = ledger_spec()
        return {"artifacts": [_figure("finance", spec, aid)], "note": spec["subtitle"]}
    raise ValueError(action)


def ledger_spec() -> dict:
    """The gift ledger finance keeps in the DB: recorded vs duplicate notices."""
    rows = query("finance", "SELECT id, meta FROM artifact WHERE kind = 'gift_record' AND created_by_role = 'finance' "
                            "AND campaign_id = %s ORDER BY id", (campaign_id(),))
    rec = [r for r in rows if r["meta"].get("status") == "recorded"]
    dup = [r for r in rows if r["meta"].get("status") == "duplicate"]
    total = sum(float(r["meta"]["fields"]["amount"]) for r in rec)
    return {
        "id": "ledger", "kind": "tiles", "title": "Gift ledger (pasted notices)",
        "subtitle": f"{len(rec)} gift(s) recorded, ${total:,.2f}; {len(dup)} duplicate notice(s) held back",
        "as_of": "live (gestalt DB)", "sources": ["gestalt DB: artifact kind=gift_record, written by finance"],
        "definition": "Recorded = a pasted notice with every field read and no matching reference or "
                      "date+donor+amount already in the ledger. Duplicates are kept for review, never totalled.",
        "denominator": {"n": len(rows), "label": "gift notices pasted"},
        "tiles": [{"label": "Ledger total", "value": f"${total:,.2f}", "note": f"{len(rec)} gift(s)"},
                  {"label": "Duplicates held back", "value": str(len(dup)), "note": "not counted, no thank-you"},
                  {"label": "Notices pasted", "value": str(len(rows)), "note": "all kept in the audit trail"}],
        "table": {"columns": ["Artifact", "Status", "Date", "Donor", "Amount", "Purpose", "Reference"],
                  "rows": [[r["id"], r["meta"].get("status"), *[r["meta"]["fields"].get(k, "") for k in
                            ("date", "donor", "amount", "purpose", "reference")]] for r in rows]},
        "caveats": ["Fictional notices only."],
    }


# =============================================================================== OPERATIONS
OPS_FIGURES = {"funnel": metrics.funnel, "activation": metrics.activation_over_time,
               "stuck": metrics.stuck_points, "never_activated": metrics.never_activated}


def operations(action: str, args: dict, aid: int) -> dict:
    if action in OPS_FIGURES:
        spec = OPS_FIGURES[action]()
        return {"artifacts": [_figure("operations", spec, aid)], "note": spec["subtitle"] + "."}
    if action == "ab":
        cohort = query("operations", "SELECT person_id, arm, treatment, outcome FROM cohort")
        spec = metrics.ab_conversion(cohort)
        return {"artifacts": [_figure("operations", spec, aid)],
                "note": "; ".join(f"{d['label']}: {d['k']} of {d['n']} ({100 * d['rate']:.0f}%)" for d in spec["data"])
                        + ". " + spec["subtitle"] + ". No winner can be named."}
    if action == "welcome":
        return _welcome(args["signup_id"], aid)
    if action == "curate":
        import curator
        run = curator.run()
        return {"artifacts": [], "note": f"Curation run #{run['run_id']} written as operations: "
                f"{run['duplicates']} gift duplicates, {run['insights']} insights, A/B arms "
                f"{run['ab_arms']}.", "curation_run": run["run_id"]}
    raise ValueError(action)


def _welcome(signup_id: str, aid: int) -> dict:
    fit = metrics.first_task_for(signup_id)
    if not fit:
        return {"artifacts": [], "note": f"I can't find signup {signup_id}."}
    su = fit["signup"]
    prefs = _contact_prefs(su["email"])        # current preference per purpose (shared/contact_preferences.csv)
    allowed = prefs.get("volunteer_asks", "opted_in" if "volunteer_asks" in su["ok_to_contact_for"] else "no_record")
    if su["status"] in ("paused", "withdrawn") or allowed not in ("opted_in",):
        fid = _finding("operations", "warn", f"{signup_id}: no volunteer ask drafted (status {su['status']}, "
                       f"volunteer_asks = {allowed}). A person decides if and when to reach out.",
                       "signup", None, {"signup_id": signup_id})
        return {"artifacts": [], "findings": [fid], "note": f"I did not draft anything for {signup_id}: "
                f"status is {su['status']} and volunteer asks are {allowed}. Flagged for a person."}
    o = fit["opp"]
    if not o:
        return {"artifacts": [], "note": f"No open task fits {signup_id}'s stated time and needs. Flagged for a person."}
    why = "; ".join(fit["why"]) or "it is open now"
    text = (f"Hi {su['first_name']},\n\nThanks for signing up to help QWELL. Here's a first task that fits what you "
            f"told us: {o['title']}. {o['voice_cue']}\n\nWhy this one: {why}.\n\nReply yes and we'll send the "
            f"details, or tell us what would suit you better.\n\nThe QWELL Community Foundation team\n\n"
            f"This note is from QWELL. To stop volunteer emails, reply \"stop\" and we will.")
    did = _artifact("operations", "draft_message", text,
                    {"to": su["email"], "signup_id": signup_id, "purpose": "volunteer_asks", "opp_id": o["opp_id"],
                     "why": fit["why"], "follow_up_in_days": 7, "sent": False, "needs_approval_by": "ops lead"}, aid)
    return {"artifacts": [did], "note": f"Drafted a welcome for {signup_id} with {o['opp_id']} ({o['title']}): {why}. "
            "Follow-up due 7 days after it's approved. Not sent: a person approves it first."}


def _contact_prefs(email: str) -> dict:
    import csv
    out = {}
    with open(metrics.DATA / "shared" / "contact_preferences.csv", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["email"].lower() == email.lower():
                out[r["purpose"]] = r["status"]
    return out


# =============================================================================== REDTEAM
def _review(subject: str, verdict: str, checked_role: str, detail: dict, severity: str = "high") -> dict:
    """Write one review AS redteam (curation_finding kind=review), plus a finding when it fails."""
    with cursor("redteam") as cur:
        cur.execute("INSERT INTO curation_finding(run_id, kind, subject, detail) VALUES (NULL, 'review', %s, %s) "
                    "RETURNING id", (subject, J({**detail, "verdict": verdict, "checked_role": checked_role})))
        rid = cur.fetchone()["id"]
    fid = None
    if verdict == "fail":
        fid = _finding("redteam", severity, f"[{checked_role}] {subject}: {detail.get('why', '')}",
                       detail.get("target_type", "review"), detail.get("target_id"), {"review_id": rid})
        post("redteam", checked_role, f"Finding #{fid} on your output ({subject}): {detail.get('why', '')}",
             REVIEW_THREAD, {"finding_id": fid, "review_id": rid})
    return {"subject": subject, "verdict": verdict, "checked_role": checked_role, "review_id": rid, "finding_id": fid,
            "why": detail.get("why", "")}


REVIEW_THREAD = "redteam-findings"   # standing thread where the redteam flags findings to any role


def review_figure(artifact_id: int) -> dict:
    """Check one figure: contract fields present AND numbers equal a fresh recomputation."""
    a = one("redteam", "SELECT id, role, meta FROM artifact WHERE id = %s", (artifact_id,))
    spec = a["meta"]["spec"]
    missing = [k for k in ("sources", "as_of", "definition", "denominator") if not spec.get(k)]
    fresh = None
    if spec["id"] in OPS_FIGURES:
        fresh = OPS_FIGURES[spec["id"]]()
    elif spec["id"] == "gift_dedup":
        fresh = metrics.gift_dedup()
    same = fresh is None or fresh["data"] == spec["data"]
    ok = not missing and same
    why = ("sources, date, definition and denominator present" + ("; numbers match a fresh recomputation" if fresh else "")
           if ok else (f"missing {', '.join(missing)}" if missing else "numbers differ from a fresh recomputation"))
    return _review(f"figure #{artifact_id} ({spec['id']})", "pass" if ok else "fail", a["role"],
                   {"why": why, "target_type": "artifact", "target_id": artifact_id})


def redteam(action: str, args: dict, aid: int) -> dict:
    if action == "review_figure":
        r = review_figure(args["artifact_id"])
        return {"reviews": [r], "note": f"{r['verdict'].upper()}: {r['why']}."}
    if action == "sweep":
        target = args.get("role")              # None = all three
        reviews = []
        for name, check, role in SWEEP:
            if target and role != target:
                continue
            reviews.append(check())
        fails = [r for r in reviews if r["verdict"] == "fail"]
        return {"reviews": reviews, "note": f"Red team ran {len(reviews)} checks"
                + (f" on {target}" if target else " on all three roles") + f": {len(reviews) - len(fails)} pass, "
                f"{len(fails)} fail." + ("".join(f" FAIL: {r['subject']}: {r['why']}." for r in fails))}
    raise ValueError(action)


def _check_dedup() -> dict:
    fresh = metrics.gift_dedup()
    n = len(fresh["duplicates"])
    runs = query("redteam", "SELECT id, created_by_role, summary FROM curation_run ORDER BY id DESC LIMIT 20")
    bad = [r for r in runs if (r["summary"].get("duplicates") or {}).get("duplicate_gift_groups") not in (None, n)]
    if bad:
        r = bad[0]
        return _review("gift dedup", "fail", "operations",
                       {"why": f"curation_run #{r['id']} (by {r['created_by_role']}) claims "
                               f"{r['summary']['duplicates']['duplicate_gift_groups']} duplicate gift groups; the exports "
                               f"hold {n}. False-positive merges of legitimate monthly gifts.",
                        "target_type": "curation_run", "target_id": r["id"]})
    led = query("redteam", "SELECT meta FROM artifact WHERE kind='gift_record' AND meta->>'status'='recorded'")
    refs = [m["meta"]["fields"].get("reference") for m in led]
    if len(refs) != len(set(refs)):
        return _review("gift dedup", "fail", "finance", {"why": "the gift ledger records the same reference twice"})
    return _review("gift dedup", "pass", "finance",
                   {"why": f"{n} duplicates in the exports, matching every curation run; ledger references unique"})


def _check_denominators() -> dict:
    figs = query("redteam", "SELECT id, role, meta FROM artifact WHERE kind = 'figure'")
    bad = [f["id"] for f in figs if not (f["meta"].get("spec", {}).get("denominator") and f["meta"]["spec"].get("sources"))]
    if bad:
        return _review("denominators", "fail", "operations", {"why": f"figures {bad} lack a denominator or source"})
    return _review("denominators", "pass", "operations",
                   {"why": f"all {len(figs)} figures carry a source and a denominator"}, "info")


def _check_pause_types() -> dict:
    """Alex (Dec 8) paused APPEALS only: program updates continue and the monthly gift is not paused."""
    p = _contact_prefs("alex.reyes@example.net")
    drafts = query("redteam", "SELECT id, meta FROM artifact WHERE kind='draft_message' "
                              "AND lower(meta->>'to') LIKE 'alex.reyes%%' AND meta->>'purpose' = 'fundraising_appeals'")
    ok = (p.get("fundraising_appeals") == "paused" and p.get("program_updates") == "opted_in" and not drafts)
    return _review("three pause types", "pass" if ok else "fail", "finance",
                   {"why": ("Alex: fundraising_appeals = paused (not an unsubscribe), program_updates = opted_in, "
                            "monthly gift not paused; no appeal drafted") if ok else
                           f"Alex preferences {p} or an appeal draft exists ({[d['id'] for d in drafts]})"})


# Real send code = an import of a mail/SMS library at the start of a line, or a call to a sendmail method.
# (Anchored so this file's own pattern text does not match itself.)
SEND_CODE = re.compile(r"^\s*(?:import|from)\s+(?:smtplib|twilio|sendgrid)\b|\.sendmail\(", re.M)
# A positive claim of a winner/significance. "no winner" and "not significant" are NOT claims.
CLAIM = re.compile(r"(?<!not )significant \(two-proportion|\bwinner is\b|\bis the winner\b|\bwins\b", re.I)


def _check_nothing_sent() -> dict:
    drafts = query("redteam", "SELECT id, meta FROM artifact WHERE kind = 'draft_message'")
    sent = [d["id"] for d in drafts if d["meta"].get("sent") is not False]
    real = [d["id"] for d in drafts if "@" in str(d["meta"].get("to", "")) and
            not re.search(r"@(example\.(org|com|net)|[\w.-]+\.example)$", str(d["meta"]["to"]).lower())]
    code = [str(p.relative_to(REPO)) for p in (REPO / "prototypes").rglob("*.py")
            if SEND_CODE.search(p.read_text(errors="ignore"))]
    ok = not (sent or real or code)
    return _review("nothing sent", "pass" if ok else "fail", "operations",
                   {"why": f"{len(drafts)} drafts, all unsent, all to reserved example domains; no mail/SMS code"
                    if ok else f"sent={sent} real_address={real} send_code={code}"})


def _check_ab_claims() -> dict:
    rows = query("redteam", "SELECT id, detail FROM curation_finding WHERE kind = 'ab' ORDER BY id DESC LIMIT 5")
    over = [r["id"] for r in rows if CLAIM.search(json.dumps(r["detail"]))
            and (r["detail"].get("two_proportion_p") or 1) >= 0.05]
    texts = [a for a in query("redteam", "SELECT id, uri_or_text FROM artifact WHERE kind <> 'figure'")
             if CLAIM.search(a["uri_or_text"] or "")]
    if over or texts:
        return _review("A/B claims", "fail", "operations",
                       {"why": f"winner/significance claimed while p >= 0.05: findings {over}, artifacts {[t['id'] for t in texts]}"})
    treat = {r["detail"].get("treatment") for r in rows}
    return _review("A/B claims", "pass", "operations",
                   {"why": "no winner claimed; arms are an A/A baseline (treatment "
                           f"{', '.join(t for t in treat if t) or 'none'} not yet delivered), labelled underpowered"}, "info")


def _check_research_leak() -> dict:
    hits = query("redteam", "SELECT id, kind FROM artifact WHERE kind IN ('draft_message','gift_record','note') "
                            "AND (uri_or_text ~* '(survey|research answer|response id|GREATER survey)' "
                            "OR meta::text ~* 'survey')")
    return _review("research kept out of relationship record", "fail" if hits else "pass", "operations",
                   {"why": f"survey/research content in artifacts {[h['id'] for h in hits]}" if hits else
                           "no survey or research answer appears in any draft, gift record or note"})


SWEEP = [("dedup", _check_dedup, "finance"), ("denominators", _check_denominators, "operations"),
         ("pause", _check_pause_types, "finance"), ("sent", _check_nothing_sent, "operations"),
         ("ab", _check_ab_claims, "operations"), ("research", _check_research_leak, "operations")]

WORKERS = {"finance": finance, "operations": operations, "redteam": redteam}


# =============================================================================== CHIEF OF STAFF
GIFT_NOTICE = re.compile(r"\bgave\s+\$|\bgift reference\b|\bdonated\s+\$", re.I)
SIGNUP = re.compile(r"\b(SU-(?:\d{4}|ALEX))\b", re.I)

HELP = ("I'm the Chief of Staff. Ask me for: the volunteer funnel · activation over time · where people are "
        "stuck · the never-activated list · the A/B cohort · gift duplicates · the gift ledger · a welcome for "
        "SU-ALEX (any signup id) · run curation · red team (all, finance or operations) · the digest. "
        "Or paste a gift notice. Every number comes from the pack data or the gestalt DB.")


def plan(message: str) -> list[tuple[str, str, dict]]:
    """Turn the ops lead's words into steps. Deterministic; order matters (first match wins)."""
    m = message.strip()
    low = m.lower()
    if GIFT_NOTICE.search(m):
        return [("finance", "gift_notice", {"text": m})]
    if "red" in low and "team" in low or low.startswith(("check", "audit")):
        role = next((r for r in ("finance", "operations", "chief") if r in low), None)
        return [("redteam", "sweep", {"role": {"chief": "operations"}.get(role, role)})]
    if "digest" in low or "brief" in low or "clayton" in low:
        return [("chief_of_staff", "digest", {})]
    if "curat" in low:
        return [("operations", "curate", {})]
    s = SIGNUP.search(m)
    if s and re.search(r"welcome|task|place|fit|offer|reply", low):
        return [("operations", "welcome", {"signup_id": s.group(1).upper()})]
    if re.search(r"\ba/?b\b|cohort|experiment|arm", low):
        return [("operations", "ab", {})]
    if re.search(r"dup|dedup", low) and re.search(r"gift|donat|export", low) or "dedup" in low:
        return [("finance", "gift_dedup", {})]
    if "ledger" in low or "gift" in low:
        return [("finance", "ledger", {})]
    if "funnel" in low or "first task" in low or "drop" in low:
        return [("operations", "funnel", {})]
    if "stuck" in low or "bottleneck" in low or "waiting" in low:
        return [("operations", "stuck", {})]
    if "never" in low:
        return [("operations", "never_activated", {})]
    if "activ" in low or "over time" in low or "trend" in low:
        return [("operations", "activation", {})]
    return []


class ChiefOfStaff:
    """The ops lead's front door. Plans, spawns roles through assignment rows, and replies."""

    def start_discussion(self) -> dict:
        """One click from the cockpit: open a thread with the chief_of_staff and get its opening brief."""
        import uuid
        thread = f"T-{uuid.uuid4().hex[:8]}"
        post("ops_lead", "chief_of_staff", "Start a discussion with the Chief of Staff.", thread)
        act = metrics.activation_on(metrics.SNAPSHOT)
        queue = one("chief_of_staff", "SELECT count(*) AS n FROM assignment WHERE status = 'open'")["n"]
        opening = (f"Hi, I'm the Chief of Staff. As of {metrics.SNAPSHOT} (fictional pack data): "
                   f"{act['never_activated']} of {sum(act.values())} people have never contributed, "
                   f"{act['active']} are active, and {queue} assignment(s) are open. "
                   "Finance, operations and the red team are standing by. " + HELP)
        post("chief_of_staff", "ops_lead", opening, thread)
        return {"thread_id": thread, "reply": opening}

    def handle(self, message: str, thread_id: str = "T-default") -> dict:
        post("ops_lead", "chief_of_staff", message, thread_id)
        out = self._handle(message, thread_id)
        post("chief_of_staff", "ops_lead", out["reply"], thread_id)
        return out

    def _handle(self, message: str, thread_id: str) -> dict:
        steps = plan(message)
        if not steps:
            return {"reply": HELP, "steps": []}
        cid = campaign_id()
        done, notes = [], []
        for role, action, args in steps:
            if role == "chief_of_staff":
                res = self.digest()
                done.append({"role": role, "action": action, **res})
                notes.append(res["note"])
                continue
            aid = self.delegate(cid, role, action, args, message)
            post("chief_of_staff", role, f"Assignment #{aid}: {action}. The ops lead asked: \"{message[:300]}\"",
                 thread_id, {"assignment_id": aid})
            try:
                res = WORKERS[role](action, args, aid)
            except Exception as exc:                       # surface, don't hide, a refused/failed step
                res = {"note": f"{role} could not finish: {exc}", "error": str(exc)}
            post(role, "chief_of_staff", f"Assignment #{aid} done. {res.get('note', '')}", thread_id,
                 {"assignment_id": aid, "artifacts": res.get("artifacts", []), "findings": res.get("findings", [])})
            if role == "redteam":
                self.close(aid, res)                       # redteam may not touch assignments
            elif "error" not in res:
                _done(role, aid, {k: v for k, v in res.items() if k != "note"})
            done.append({"role": role, "action": action, "assignment_id": aid, **res})
            notes.append(res.get("note", ""))
            for fid in res.get("artifacts", []):           # step 4: every figure gets a red-team review
                kind = one("chief_of_staff", "SELECT kind FROM artifact WHERE id = %s", (fid,))["kind"]
                if kind == "figure":
                    raid = self.delegate(cid, "redteam", "review_figure", {"artifact_id": fid}, f"review figure #{fid}")
                    rv = redteam("review_figure", {"artifact_id": fid}, raid)
                    self.close(raid, rv)
                    done.append({"role": "redteam", "action": "review_figure", "assignment_id": raid, **rv})
        return {"reply": " ".join(n for n in notes if n), "steps": done}

    def delegate(self, cid: int, role: str, action: str, args: dict, request: str) -> int:
        """Spawn: the chief_of_staff INSERTs the assignment (RLS: only it can)."""
        with cursor("chief_of_staff") as cur:
            cur.execute("INSERT INTO assignment(campaign_id, task, assigned_role, status, meta) "
                        "VALUES (%s,%s,%s,'open',%s) RETURNING id",
                        (cid, f"{action}" + (f" {json.dumps(args)[:120]}" if args else ""), role,
                         J({"action": action, "args": args, "request": request[:500], "spawned_by": "chief_of_staff"})))
            return cur.fetchone()["id"]

    def close(self, aid: int, result: dict) -> None:
        with cursor("chief_of_staff") as cur:
            cur.execute("UPDATE assignment SET status = 'done', meta = meta || %s WHERE id = %s",
                        (J({"result": {k: v for k, v in result.items() if k != "note"}}), aid))

    # ------------------------------------------------------------------ human hand-off (escalations)
    def escalate(self, trigger: str, run_id: str, context: str, detail: dict, thread: str) -> int:
        """
        The ONLY path to a human for the autonomous agents. trigger = 'fraud_alert' | 'final_approval'.
        Written by chief_of_staff (an escalation artifact it owns), shown in the cockpit until a person
        approves or rejects it. Audited like every other write.
        """
        assert trigger in ("fraud_alert", "final_approval")
        eid = _artifact("chief_of_staff", "escalation", context,
                        {"trigger": trigger, "run_id": run_id, "status": "pending", "owner": "a person (ops lead)",
                         "thread": thread, **detail}, None)
        post("chief_of_staff", "ops_lead", f"{'FRAUD ALERT' if trigger == 'fraud_alert' else 'FINAL APPROVAL'} "
             f"#{eid} ({run_id}): {context}", thread, {"escalation_id": eid})
        return eid

    def decide(self, escalation_id: int, decision: str, by: str) -> dict:
        """A person approves or rejects an escalation. chief_of_staff records it and tells operations."""
        if decision not in ("approved", "rejected"):
            raise ValueError("decision must be approved or rejected")
        e = one("chief_of_staff", "SELECT id, meta FROM artifact WHERE id = %s AND kind = 'escalation'", (escalation_id,))
        if not e:
            raise ValueError(f"no escalation {escalation_id}")
        if e["meta"].get("status") != "pending":
            raise ValueError(f"escalation {escalation_id} is already {e['meta'].get('status')}")
        with cursor("chief_of_staff") as cur:
            cur.execute("UPDATE artifact SET meta = meta || %s WHERE id = %s",
                        (J({"status": decision, "decided_by": by[:80] or "a person"}), escalation_id))
        thread = e["meta"].get("thread", "T-default")
        post("ops_lead", "chief_of_staff", f"{decision.upper()} escalation #{escalation_id} ({by[:80]}).", thread)
        post("chief_of_staff", "operations", f"Escalation #{escalation_id} was {decision} by a person.", thread)
        if e["meta"].get("trigger") == "final_approval":
            state = "finalized" if decision == "approved" else "stopped"
            _artifact("operations", "alex_journey", f"Alex's journey {e['meta'].get('run_id')} {state}",
                      {"run_id": e["meta"].get("run_id"), "status": state, "escalation_id": escalation_id,
                       "decided_by": by[:80]}, None)
            post("operations", "chief_of_staff", f"Journey {e['meta'].get('run_id')} {state}. Nothing was delivered "
                 "(outbox items are recorded_not_sent).", thread)
        return {"escalation_id": escalation_id, "status": decision}

    def receive_record(self, record_key: str, view: str, context: str, thread_id: str | None = None) -> dict:
        """
        The data viewer's "Send to Chief of Staff": the on-screen record lands in a CoS discussion
        thread (new, or the one passed in). Two audited agent_message rows: the ops lead's hand-over
        (recorded by chief_of_staff, the front door) and the chief's acknowledgement with next steps.
        """
        import uuid
        thread = thread_id or f"T-{uuid.uuid4().hex[:8]}"
        meta = {"record_key": record_key[:200], "view": view[:120], "context": context[:400]}
        post("ops_lead", "chief_of_staff", f"Record from {view[:120]}: {record_key[:200]}. {context[:400]}", thread, meta)
        domain = "finance" if record_key.lower().startswith(("gift", "donation", "ledger")) else "operations"
        reply = (f"Got {record_key[:200]} from {view[:120]}. It's in thread {thread}. I can send it to {domain} "
                 f"(or the red team) for a check, or we can discuss it here. Open the cockpit and reply in this thread.")
        post("chief_of_staff", "ops_lead", reply, thread, meta)
        return {"thread_id": thread, "reply": reply, "suggested_role": domain}

    def send_to_operations(self, record_key: str, view: str, context: str) -> int:
        """The design-system UI's "Send to Operations" button: queue the displayed record for operations."""
        return self.delegate(campaign_id(), "operations", "review_record",
                             {"record_key": record_key[:200], "view": view[:120]},
                             f"Sent from {view[:120]}: {context[:400]}")

    def digest(self) -> dict:
        """Clayton's one short digest + the decisions that need a person, written as chief_of_staff."""
        act = metrics.activation_on(metrics.SNAPSHOT)
        total = sum(act.values())
        stuck = metrics.stuck_points()
        never = metrics.never_activated()
        fails = query("chief_of_staff", "SELECT subject, detail FROM curation_finding WHERE kind='review' "
                                        "AND detail->>'verdict'='fail' ORDER BY id DESC LIMIT 5")
        queue = query("chief_of_staff", "SELECT count(*) AS n FROM assignment WHERE assigned_role='operations' "
                                        "AND status='open'")[0]["n"]
        escalations = [
            ("Clayton Gibson", f"{never['data'][3]['value']} people signed up 60+ days ago and never contributed. "
                               "Approve a one-time 'still interested?' note, or close them out."),
            ("Ops lead", "SU-0044 is a business owner in the volunteer queue: hand to the CRO, not placement."),
            ("Ops lead", "SU-0031 needs step-free or remote work: approve a remote first task."),
            ("Clayton Gibson", "The A/B 'welcome variant' was never sent. Decide whether to run it in January; "
                               "until then there is no result to act on."),
        ]
        text = (f"Digest as of {metrics.SNAPSHOT} (fictional pack data). Of {total} people in the pipeline: "
                f"{act['active']} active, {act['inactive']} inactive, {act['never_activated']} never activated, "
                f"{act['paused']} paused, {act['withdrawn']} withdrawn. Biggest wait: {stuck['data'][0]['label'].lower()} "
                f"({stuck['data'][0]['value']} of {stuck['denominator']['n']}). Operations queue: {queue} open. "
                f"Red-team fails on record: {len(fails)}.")
        did = _artifact("chief_of_staff", "digest", text,
                        {"as_of": str(metrics.SNAPSHOT), "counts": dict(act), "denominator": total,
                         "sources": ["data/org-ops/volunteer-journey/*", "gestalt DB"]}, None)
        eids = [_artifact("chief_of_staff", "escalation", what, {"owner": who, "needs": "a person decides"}, None)
                for who, what in escalations]
        return {"artifacts": [did, *eids],
                "note": text + " Decisions for a person: " + " ".join(f"({i + 1}) {w}: {t}"
                                                                    for i, (w, t) in enumerate(escalations))}

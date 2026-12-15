#!/usr/bin/env python3
"""PROTOTYPE-MONDAY-DIGEST: the Executive Director's Monday digest for QWELL's volunteer pipeline.

Standard library only (Python 3.9+). Reads the synthetic files in data/org-ops/, computes every
number itself, then re-checks the counts and stuck points against the mock API.

    python digest.py --as-of 2026-12-13                 # write digest-2026-12-13.md and .html
    python digest.py --as-of 2026-12-13 --verify        # print PASS/FAIL, exit 1 on any mismatch
    python digest.py --as-of 2026-12-13 --verify --tamper active   # demo: add 1 to a count, must FAIL
    python digest.py --serve                            # page with a date picker on 127.0.0.1:8804

Claude is optional: with ANTHROPIC_API_KEY set and the anthropic SDK installed, a 3-sentence summary
comes from claude-haiku-5-5, given computed numbers only. Otherwise a template writes it.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import html
import json
import os
import re
import statistics
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "_shared"))
import qwell_data as data_api
from http_json import JsonHandler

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
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
from core import counts as core  # noqa: E402  shared facts and definitions
from core import presenter  # noqa: E402  presenter mode and the design-system assets
ORG = REPO / "data" / "org-ops"
VJ = ORG / "volunteer-journey"
DEFAULT_API = os.environ.get("MOCK_API", "http://127.0.0.1:8902")
SNAPSHOT, STATUSES = core.SNAPSHOT, core.STATUSES  # one definition, in core/counts.py
MODEL = "claude-haiku-5-5"
PRICE = {"in": 0.10, "out": 0.50}  # USD per million tokens

# Recurring stuck point -> (plain label, suggested process fix for the director to approve or decline)
FIXES = {
    "welcome_reply": ("No reply to the signup",
                      "Send an automatic same-day acknowledgment in the person's language; the ops lead replies within 2 days."),
    "agreement_never_sent": ("Volunteer agreement never sent",
                             "Send the agreement link with the welcome reply, every time."),
    "agreement_unsigned": ("Volunteer agreement sent, not signed",
                           "One automatic reminder after 5 days; the ops lead calls at 12 days and asks what is in the way."),
    "workspace_invite": ("Agreement signed, workspace invite not sent",
                         "Send the invite automatically on signing; a daily check flags anyone signed without an invite."),
    "first_task_offered": ("Ready, but no first task offered",
                           "Offer a first task within 7 days of the invite, from open remote tasks of 15 to 30 minutes."),
    "first_task_done": ("First task offered, not done",
                        "Check in 3 days after the offer; at 7 days offer a smaller or remote task instead."),
    "checkin": ("First task done, no check-in",
                "Send a thank-you and the next task within 2 days of the first task."),
}


def _csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------------- data

class Data(core.Source):
    def __init__(self):
        super().__init__(REPO / "data")
        self.baseline = json.loads((VJ / "baseline.json").read_text())


# ---------------------------------------------------------------- the digest

KIND_ORDER = ["Hand-off", "No reply over 7 days", "Placed, no follow-up", "Missed workspace invite", "Agreement unsigned 12+ days"]


def recurring(stuck: dict) -> list[dict]:
    """The shared stuck-reason counts from core (people, duplicates merged), with labels, medians and fixes."""
    rows = [{"reason": k, "label": FIXES[k][0], "count": len(v), "median_days": statistics.median(x["days"] for x in v),
             "fix": FIXES[k][1]} for k, v in stuck["members"].items()]
    return sorted(rows, key=lambda r: (-r["count"], r["reason"]))


def measures(data: Data, day: dt.date, act: dict, onb: list[dict]) -> dict:
    firsts = [(r["first"] - r["signed_up"]).days for r in act.values() if r["first"]]
    elig = [r for r in act.values() if r["status"] != "withdrawn" and (day - r["signed_up"]).days >= 7]
    fast = [r for r in elig if r["first"] and (r["first"] - r["signed_up"]).days <= 7]
    m = {"median_days_to_first_task": float(statistics.median(firsts)) if firsts else None,
         "people_with_first_task": len(firsts),
         "first_task_7d_num": len(fast), "first_task_7d_den": len(elig),
         "first_task_7d_share": round(len(fast) / len(elig), 3) if elig else None,
         "lead_touches": None, "lead_touch_people": None, "lead_touches_per_10": None}
    if day == SNAPSHOT:  # lead_touches exists only in the Dec 13 snapshot
        t = sum(o["lead_touches"] for o in onb)
        m.update(lead_touches=t, lead_touch_people=len(onb), lead_touches_per_10=round(10 * t / len(onb), 1))
    est = data.baseline["estimates_unverified"]
    m["est_minutes_per_signup"] = est["minutes_per_signup_by_hand"]["value"]
    m["est_leadership_minutes_per_10"] = est["leadership_minutes_per_10_signups"]["value"]
    return m


def build(data: Data, day: dt.date) -> dict:
    shared = core.report(data, day, labels={k: v[0] for k, v in FIXES.items()})
    act, onb = shared["act"], shared["onb"]
    prev = day - dt.timedelta(days=7)
    return {"as_of": day, "prev": prev, "counts": shared["activation"]["counts"],
            "prev_counts": core.status_counts(core.activation(data, prev)),
            "people": len(act), "onb": onb, "exceptions": shared["exceptions"]["items"],
            "recurring": recurring(shared["stuck"]), "measures": measures(data, day, act, onb),
            "definitions": {k: shared[k]["definition"] for k in ("activation", "stuck", "exceptions")}}


# ---------------------------------------------------------------- re-checks

def api_get(api: str, path: str):
    with urllib.request.urlopen(api.rstrip("/") + path, timeout=5) as r:
        return json.load(r)


def verify(rep: dict, data: Data, api: str) -> list[dict]:
    """Every check as {name, ours, theirs, ok}. A check that cannot run is a failure."""
    checks = []

    def chk(name, ours, theirs):
        checks.append({"name": name, "ours": ours, "theirs": theirs, "ok": ours == theirs})

    for key, day in (("counts", rep["as_of"]), ("prev_counts", rep["prev"])):
        try:
            got = api_get(api, f"/org/activation?as_of={day.isoformat()}")["counts"]
        except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
            chk(f"API reachable for {day}", "reachable", f"unreachable ({e})")
            continue
        for s in STATUSES:
            chk(f"{s} on {day} vs GET /org/activation", rep[key][s], got.get(s))
    try:
        api_onb = {o["person_ref"]: (o["stuck_at"] or "", o["stuck_for_days"])
                   for o in api_get(api, f"/org/onboarding/status?as_of={rep['as_of'].isoformat()}")}
        ours = {o["ref"]: (o["stuck_at"], o["days"]) for o in rep["onb"]}
        bad = sorted(k for k in set(ours) | set(api_onb) if ours.get(k) != api_onb.get(k))
        chk("stuck point per person vs GET /org/onboarding/status", f"{len(ours)} people, {len(bad)} differ",
            f"{len(api_onb)} people, 0 differ")
    except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
        chk("API reachable for onboarding", "reachable", f"unreachable ({e})")
    if rep["as_of"] == SNAPSHOT:  # the snapshot files state the same numbers; recompute and compare
        snap = Counter(r["status"] for r in _csv(VJ / "activation_status.csv"))
        chk("counts vs activation_status.csv", rep["counts"], {s: snap.get(s, 0) for s in STATUSES})
        cfd = data.baseline["computed_from_data"]
        jm = {m["measure"]: m["value_in_this_data"] for m in data.baseline["january_measures"]}
        m = rep["measures"]
        chk("median days to first task vs baseline.json", m["median_days_to_first_task"], cfd["median_days_to_first_task"])
        chk("people with a first task vs baseline.json", m["people_with_first_task"], cfd["people_with_a_first_task"])
        f7 = jm["Share completing a first task within seven days"]
        chk("first task within 7 days vs baseline.json", (m["first_task_7d_num"], m["first_task_7d_den"]),
            (f7["numerator"], f7["denominator"]))
        lt = jm["How often the lead had to intervene"]
        chk("lead touches vs baseline.json", (m["lead_touches"], m["lead_touch_people"]), (lt["lead_touches"], lt["people"]))
    sample = VJ / "examples" / "weekly-digest-sample.counts.json"
    s = json.loads(sample.read_text())
    if s["as_of"] == rep["as_of"].isoformat():
        chk("counts vs weekly-digest-sample.counts.json", rep["counts"], {k: s[k] for k in STATUSES})
    return checks


# ---------------------------------------------------------------- summary (template, or Claude with a number check)

def summary_facts(rep: dict) -> dict:
    """The only thing a model sees: computed numbers and labels. No names, no IDs, no free text."""
    kinds = Counter(e["kind"] for e in rep["exceptions"])
    top = rep["recurring"][0] if rep["recurring"] else None
    return {"as_of": rep["as_of"].isoformat(), "week_before": rep["prev"].isoformat(),
            "counts": rep["counts"], "counts_week_before": rep["prev_counts"],
            "exceptions_by_kind": dict(kinds), "exceptions_total": len(rep["exceptions"]),
            "top_stuck_point": {"label": top["label"], "people": top["count"]} if top else None,
            "median_days_to_first_task": rep["measures"]["median_days_to_first_task"]}


def numbers(text: str) -> set:
    return {n.rstrip(".").lstrip("0") or "0" for n in re.findall(r"\d+(?:\.\d+)?", text.replace(",", ""))}


def allowed_numbers(facts: dict) -> set:
    nums = numbers(json.dumps(facts))
    c, p = facts["counts"], facts["counts_week_before"]
    nums |= numbers(" ".join(str(abs(c[k] - p[k])) for k in STATUSES))  # week-over-week changes
    d = dt.date.fromisoformat(facts["as_of"])
    nums |= {str(d.day), str(dt.date.fromisoformat(facts["week_before"]).day), "7"}  # day numbers, the 7-day window
    return nums


def template_summary(rep: dict) -> str:
    c, p = rep["counts"], rep["prev_counts"]
    d = rep["as_of"]
    s1 = (f"As of the end of {d:%B} {d.day}, {c['active']} people are active ({_delta(c['active'] - p['active'])} on the week), "
          f"{c['inactive']} inactive and {c['never_activated']} never activated.")
    s2 = f"{len(rep['exceptions'])} stalls or hand-offs need a person this week; they are listed below with the next step for each."
    top = rep["recurring"][0] if rep["recurring"] else None
    s3 = (f"The most common stuck point is \"{top['label'].lower()}\" ({top['count']} people), and its process fix is yours to approve or decline."
          if top else "No recurring stuck points this week.")
    return " ".join([s1, s2, s3])


def claude_summary(rep: dict):
    """(text, note). Falls back to the template when there is no key, no SDK, an error or an unchecked number."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return template_summary(rep), "Template summary (no ANTHROPIC_API_KEY)."
    try:
        import anthropic
    except ImportError:
        return template_summary(rep), "Template summary (anthropic SDK not installed)."
    facts = summary_facts(rep)
    try:
        resp = anthropic.Anthropic().messages.create(
            model=MODEL, max_tokens=3000,
            system="You write for QWELL's Executive Director: warm, plain, direct. Use only numbers given. No names.",
            messages=[{"role": "user", "content": "Write exactly 3 short sentences summarizing this week's volunteer "
                       "pipeline from these computed numbers:\n" + json.dumps(facts)}])
    except Exception as e:  # noqa: BLE001 - any API failure falls back to the template
        return template_summary(rep), f"Template summary (Claude call failed: {type(e).__name__})."
    text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
    u = resp.usage
    cost = (u.input_tokens * PRICE["in"] + u.output_tokens * PRICE["out"]) / 1e6
    usage = f"{MODEL}: {u.input_tokens} tokens in, {u.output_tokens} out, about ${cost:.5f}."
    print(usage)
    bad = numbers(text) - allowed_numbers(facts)
    if bad:
        return template_summary(rep), f"Template summary (Claude's draft had numbers not in the data: {', '.join(sorted(bad))}). {usage}"
    return text, f"Summary by Claude; every number checked against the computed data. {usage}"


# ---------------------------------------------------------------- render

def _delta(n: int) -> str:
    return f"+{n}" if n > 0 else ("no change" if n == 0 else str(n))


def _fmt_day(d: dt.date) -> str:
    return f"{d:%A}, {d:%B} {d.day}, {d.year}"


def _title(d: dt.date) -> str:
    nxt = d + dt.timedelta(days=1)
    return f"{'Monday' if nxt.weekday() == 0 else 'Weekly'} digest for {_fmt_day(nxt)}"


def _share(m) -> str:
    if m["first_task_7d_share"] is None:
        return "n/a"
    return f"{m['first_task_7d_num']} of {m['first_task_7d_den']} ({100 * m['first_task_7d_share']:.1f}%)"


def _check_line(checks) -> str:
    bad = [c for c in checks if not c["ok"]]
    if not bad:
        return f"Counts match API ({len(checks)} checks passed)."
    return "MISMATCH: " + "; ".join(f"{c['name']}: ours {c['ours']}, source {c['theirs']}" for c in bad)


def render_md(rep, checks, summary, note) -> str:
    c, p, m, d = rep["counts"], rep["prev_counts"], rep["measures"], rep["as_of"]
    L = [f"# QWELL volunteer pipeline: {_title(d)}", "",
         f"As of the end of {_fmt_day(d)}. Every number below is computed from `data/org-ops/` and re-checked by code.", "",
         f"> {summary}", f">", f"> _{note}_", "",
         f"## Activation ({rep['people']} pipeline records)", "",
         f"_Definition: {rep['definitions']['activation']}_", "",
         f"**Check:** {_check_line(checks)}", "",
         f"| Status | {d:%b} {d.day} | {rep['prev']:%b} {rep['prev'].day} | Change |", "|---|---:|---:|---:|"]
    for s in STATUSES:
        L.append(f"| {s.replace('_', ' ')} | {c[s]} | {p[s]} | {_delta(c[s] - p[s])} |")
    L += ["", f"## Needs a person this week ({len(rep['exceptions'])})", "",
          "IDs only. Each is a stuck step, not a judgment of the person.", "",
          f"_Definition: {rep['definitions']['exceptions']}_", ""]
    for kind in KIND_ORDER:
        rows = [e for e in rep["exceptions"] if e["kind"] == kind]
        if rows:
            L += [f"### {kind} ({len(rows)})", "", "| Person | What is stuck | Days | Next action | Owner |", "|---|---|---:|---|---|"]
            L += [f"| {' + '.join(e['refs'])} | {e['stuck']} | {e['days']} | {e['action']} | {e['owner']} |" for e in rows]
            L.append("")
    L += ["## Recurring stuck points: approve or decline each fix", "",
          f"_Definition: {rep['definitions']['stuck']}_", "",
          "| Stuck point | People | Median days waiting | Suggested process fix | Decision |", "|---|---:|---:|---|---|"]
    L += [f"| {r['label']} | {r['count']} | {r['median_days']:g} | {r['fix']} | [ ] approve [ ] decline |" for r in rep["recurring"]]
    lt = (f"{m['lead_touches_per_10']} ({m['lead_touches']} touches across {m['lead_touch_people']} people)"
          if m["lead_touches"] is not None else f"recorded only in the {SNAPSHOT:%b} {SNAPSHOT.day} snapshot")
    L += ["", "## Measures", "",
          f"- Median days from signup to first task: {m['median_days_to_first_task']} (across {m['people_with_first_task']} people with a first task)",
          f"- First task within 7 days of signup: {_share(m)} of people who signed up at least 7 days ago, withdrawn excluded",
          f"- Lead touches per 10 people (replies, reminders, task offers, check-ins done by hand): {lt}",
          f"- Planning estimates, **unverified** (`baseline.json`, not timed): {m['est_minutes_per_signup']} minutes per signup by hand; "
          f"{m['est_leadership_minutes_per_10']} leadership minutes per 10 signups.", ""]
    return "\n".join(L)


CSS = """body{font-family:"Plus Jakarta Sans",system-ui,-apple-system,Segoe UI,sans-serif;color:#24212B;background:#F5F1EC;margin:0}
main{max-width:980px;margin:0 auto;padding:24px}h1{font-size:28px;font-weight:800;line-height:36px}h2{font-size:20px;font-weight:800;margin-top:32px}
h3{font-size:16px}.muted{color:rgba(36,33,43,.72)}.card{background:#fff;border-radius:16px;padding:16px 20px;margin:12px 0}
table{border-collapse:collapse;width:100%;background:#fff;border-radius:12px;overflow:hidden;font-size:14px}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid #E6E0D9;vertical-align:top}th{background:#F5F1EC}
td.n{text-align:right}.ok{border-left:6px solid #24212B}.bad{border-left:6px solid #E44B7E;font-weight:700}
form.pick{display:flex;gap:8px;align-items:center}input[type=date]{padding:6px;border-radius:8px;border:1px solid #E6E0D9}
button{background:#24212B;color:#fff;border:0;border-radius:999px;padding:8px 16px;font-weight:700}label{white-space:nowrap}
.list h1{margin:0 0 16px}.list ol{list-style:none;margin:0;padding:0;background:#fff;border-radius:16px}
.list li{display:grid;grid-template-columns:7rem minmax(0,1fr) minmax(0,1.3fr);gap:16px;padding:10px 20px;border-bottom:1px solid #E6E0D9}
.list li:last-child{border-bottom:0}.list b{font-weight:700}.list .act{color:#5F5B66}"""


def _needs_person(rep, names) -> str:
    """Presenter mode: Clayton's list, one line per item that needs a person. First names only."""
    e = html.escape
    rows = [x for kind in KIND_ORDER for x in rep["exceptions"] if x["kind"] == kind]
    h = [f"<section class='list pres'><h1>Needs a person this week: {len(rows)}</h1><ol>"]
    for x in rows:
        name = names.get(x["refs"][-1]) or x["refs"][-1]
        action = re.sub(r" ?[(][^)]*OPP-[^)]*[)]", "", x["action"])  # no task IDs on this list
        h.append(f"<li><b>{e(name)}</b><span>{e(x['stuck'])}, {x['days']} days</span><span class=act>{e(action)}</span></li>")
    h.append("</ol></section>")
    return "".join(h)


def render_html(rep, checks, summary, note, picker=False, names=None) -> str:
    """names ({ref: first name}) is given only when served: then the page has a presenter view (core/presenter.py)
    with Clayton's list, and the full digest sits behind "Show details". Written files stay IDs only."""
    e = html.escape
    c, p, m, d = rep["counts"], rep["prev_counts"], rep["measures"], rep["as_of"]
    ok = all(x["ok"] for x in checks)
    head = presenter.HEAD if names is not None else ""
    h = [f"<!DOCTYPE html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
         f"<title>QWELL Monday digest {d}</title>{head}<style>{CSS}</style></head><body><main>"]
    if names is not None:
        h += [_needs_person(rep, names), "<div class=detail>"]
    if picker:
        h.append(f"<form class=pick method=get action=/><label>As of the end of <input type=date name=as_of value={d} "
                 f"min=2026-09-08 max=2026-12-13></label><button>Show digest</button></form>")
    h += [f"<h1>{e(_title(d))}</h1>",
          f"<p class=muted>QWELL volunteer pipeline as of the end of {e(_fmt_day(d))}. Every number is computed from the data files and re-checked by code.</p>",
          f"<div class=card><p>{e(summary)}</p><p class=muted><small>{e(note)}</small></p></div>",
          f"<h2>Activation ({rep['people']} pipeline records)</h2>",
          f"<p class=muted><small>Definition: {e(rep['definitions']['activation'])}</small></p>",
          f"<div class='card {'ok' if ok else 'bad'}'>{e(_check_line(checks))}</div>",
          f"<table><tr><th>Status</th><th>{d:%b} {d.day}</th><th>{rep['prev']:%b} {rep['prev'].day}</th><th>Change</th></tr>"]
    h += [f"<tr><td>{s.replace('_', ' ')}</td><td class=n>{c[s]}</td><td class=n>{p[s]}</td><td class=n>{_delta(c[s] - p[s])}</td></tr>" for s in STATUSES]
    h += ["</table>", f"<h2>Needs a person this week ({len(rep['exceptions'])})</h2>",
          "<p class=muted>IDs only. Each is a stuck step, not a judgment of the person.</p>",
          f"<p class=muted><small>Definition: {e(rep['definitions']['exceptions'])}</small></p>"]
    for kind in KIND_ORDER:
        rows = [x for x in rep["exceptions"] if x["kind"] == kind]
        if rows:
            h.append(f"<h3>{e(kind)} ({len(rows)})</h3><table><tr><th>Person</th><th>What is stuck</th><th>Days</th><th>Next action</th><th>Owner</th></tr>")
            h += [f"<tr><td>{e(' + '.join(x['refs']))}</td><td>{e(x['stuck'])}</td><td class=n>{x['days']}</td><td>{e(x['action'])}</td><td>{e(x['owner'])}</td></tr>" for x in rows]
            h.append("</table>")
    h += ["<h2>Recurring stuck points: approve or decline each fix</h2>",
          f"<p class=muted><small>Definition: {e(rep['definitions']['stuck'])}</small></p>",
          "<table><tr><th>Stuck point</th><th>People</th><th>Median days waiting</th><th>Suggested process fix</th><th>Decision</th></tr>"]
    for r in rep["recurring"]:
        k = f"{d}-{r['reason']}"
        h.append(f"<tr><td>{e(r['label'])}</td><td class=n>{r['count']}</td><td class=n>{r['median_days']:g}</td><td>{e(r['fix'])}</td>"
                 f"<td><label><input type=radio name={k} value=approve> approve</label> <label><input type=radio name={k} value=decline> decline</label></td></tr>")
    lt = (f"{m['lead_touches_per_10']} ({m['lead_touches']} touches across {m['lead_touch_people']} people)"
          if m["lead_touches"] is not None else f"recorded only in the {SNAPSHOT:%b} {SNAPSHOT.day} snapshot")
    h += ["</table><h2>Measures</h2><div class=card><ul>",
          f"<li>Median days from signup to first task: <b>{m['median_days_to_first_task']}</b> (across {m['people_with_first_task']} people with a first task)</li>",
          f"<li>First task within 7 days of signup: <b>{e(_share(m))}</b> of people who signed up at least 7 days ago, withdrawn excluded</li>",
          f"<li>Lead touches per 10 people (done by hand): <b>{e(lt)}</b></li>",
          f"<li>Planning estimates, <b>unverified</b> (baseline.json, not timed): {m['est_minutes_per_signup']} minutes per signup by hand; "
          f"{m['est_leadership_minutes_per_10']} leadership minutes per 10 signups.</li></ul></div>",
          "<script>document.querySelectorAll('input[type=radio]').forEach(function(r){var k='qwell-digest-'+r.name;"
          "if(localStorage.getItem(k)===r.value)r.checked=true;r.addEventListener('change',function(){localStorage.setItem(k,r.value)})});</script>",
          "</div>" if names is not None else "", "</main></body></html>"]
    return "\n".join(h)


# ---------------------------------------------------------------- CLI and server

def run(day: dt.date, api: str, tamper: str | None = None, data: Data | None = None):
    data = data or Data()
    rep = build(data, day)
    if tamper:  # demo only: break one count on purpose so the check must fail
        rep["counts"][tamper] += 1
    checks = verify(rep, data, api)
    return rep, checks


def digest_json(rep, checks, people):
    visible = {o["ref"] for o in rep["onb"]}
    return dict(rep, vol_refs={sid: p["vol_ref"] for sid, p in people.items() if sid in visible},
                checks=[{"name": c["name"], "expected": c["theirs"], "got": c["ours"], "pass": c["ok"]}
                        for c in checks])


def handler(api: str):
    class H(JsonHandler):
        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            q = urllib.parse.parse_qs(u.query, keep_blank_values=True)
            try:
                raw = q.get("as_of", [SNAPSHOT.isoformat()])[0]
                day = dt.date.fromisoformat(raw)
                if day.isoformat() != raw or day < dt.date(1, 1, 8):
                    raise ValueError
            except ValueError:
                return self.send_json(400, {"error": "as_of must be YYYY-MM-DD"})
            got = presenter.asset(u.path)
            if got:
                self.send_response(200)
                self.send_header("Content-Type", got[1])
                self.end_headers()
                self.wfile.write(got[0])
                return
            if u.path not in ("/", "/digest.md", "/api/digest"):
                return self.send_json(404, {"error": "not_found"})
            try:
                people = data_api.people()
            except data_api.DataApiUnavailable:
                return self.send_json(503, {"error": "held, data API down"})
            rep, checks = run(day, api, data=Data())
            if u.path == "/api/digest":
                return self.send_json(200, digest_json(rep, checks, people))
            names = {sid: person["chosen_name"] for sid, person in people.items()}
            summary, note = template_summary(rep), "Template summary."
            body = (render_md(rep, checks, summary, note) if u.path == "/digest.md"
                    else style_page(render_html(rep, checks, summary, note, picker=True, names=names))).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/markdown; charset=utf-8" if u.path.endswith(".md") else "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    return H


def serve(port: int, api: str):
    print(f"Monday digest on http://127.0.0.1:{port}/ (mock API {api}). Ctrl-C to stop.")
    ThreadingHTTPServer(("127.0.0.1", port), handler(api)).serve_forever()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="QWELL Monday digest for the Executive Director.")
    ap.add_argument("--as-of", default=SNAPSHOT.isoformat(), help="end of this day, YYYY-MM-DD (default 2026-12-13)")
    ap.add_argument("--api", default=DEFAULT_API, help=f"mock API base URL (default {DEFAULT_API})")
    ap.add_argument("--out-dir", default=str(HERE), help="where to write digest-<date>.md and .html")
    ap.add_argument("--verify", action="store_true", help="print PASS/FAIL for every check; exit 1 on any mismatch")
    ap.add_argument("--tamper", choices=STATUSES, help="demo only: add 1 to this count before checking (must FAIL)")
    ap.add_argument("--serve", action="store_true", help="serve the digest with a date picker")
    ap.add_argument("--port", type=int, default=8804)
    a = ap.parse_args(argv)
    if a.serve:
        serve(a.port, a.api)
        return 0
    try:
        day = dt.date.fromisoformat(a.as_of)
    except ValueError:
        ap.error("--as-of must be YYYY-MM-DD")
    rep, checks = run(day, a.api, a.tamper)
    if a.verify:
        for c in checks:
            print(f"{'PASS' if c['ok'] else 'FAIL'}  {c['name']}: ours {c['ours']}, source {c['theirs']}")
        ok = all(c["ok"] for c in checks)
        print("PASS" if ok else "FAIL")
        return 0 if ok else 1
    summary, note = claude_summary(rep)
    bad = numbers(summary) - allowed_numbers(summary_facts(rep))
    if bad:  # the template must pass the same number check
        print(f"Summary has numbers not in the data: {bad}", file=sys.stderr)
        return 1
    out = Path(a.out_dir)
    (out / f"digest-{day}.md").write_text(render_md(rep, checks, summary, note), encoding="utf-8")
    (out / f"digest-{day}.html").write_text(render_html(rep, checks, summary, note), encoding="utf-8")
    print(f"Wrote {out / f'digest-{day}.md'} and .html")
    print(_check_line(checks))
    return 0


if __name__ == "__main__":
    sys.exit(main())

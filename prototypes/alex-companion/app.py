"""Alex companion: plays Alex's weeks on the scenario clock and proposes one draft per moment.

    python mock-api/server.py                                   # mock GREATER API on :8902
    python prototypes/alex-companion/app.py                     # page on http://127.0.0.1:8803
    python prototypes/alex-companion/app.py --api http://127.0.0.1:8903 --port 8803

Python 3.9+ standard library only. Nothing is sent: approved drafts go to POST /outbox/approved.
"""
from __future__ import annotations

import argparse
import html
import os
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import companion as C  # noqa: E402
from core import presenter  # noqa: E402  presenter mode and the design-system assets

from http_json import JsonHandler, OPT_OUT as OPT_OUT_RE, public_text
from qwell_data import DataApiUnavailable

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

e = html.escape

CSS = """
body{margin:0;font:500 16px/24px 'Plus Jakarta Sans',system-ui,sans-serif;color:#24212B;
 background:linear-gradient(90deg,#FAC1AC,#FFDC94,#FAC1AC,#D5AFE2) top/100% 6px no-repeat,#F5F1EC}
main{max-width:1180px;margin:0 auto;padding:24px}
h1{font-size:32px;line-height:40px;font-weight:800;margin:0 0 4px}
h2{font-size:20px;line-height:28px;font-weight:800;margin:0 0 12px}
.muted{color:rgba(36,33,43,.72)} .small{font-size:14px;line-height:20px;font-weight:600}
.card{background:#fff;border-radius:16px;padding:20px;margin:0 0 16px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px} @media(max-width:900px){.grid{grid-template-columns:1fr}}
button,.btn{font:700 16px/20px inherit;font-family:inherit;border:0;border-radius:999px;padding:10px 16px;cursor:pointer;
 background:#24212B;color:#fff;margin:4px 4px 4px 0}
button.ghost{background:#F5F1EC;color:#24212B} button.pink{background:#E44B7E;color:#fff;font-size:18px;font-weight:800}
button:disabled{opacity:.35;cursor:default}
.chip{display:inline-block;background:#F5F1EC;border-radius:999px;padding:2px 10px;margin:2px;font-size:14px;font-weight:600}
.ok{background:#D1C4EB}.no{background:#FABFC5}.due{background:#FFD6B6}
table{border-collapse:collapse;width:100%} td,th{text-align:left;padding:6px 8px;border-bottom:1px solid #E6E0D9;vertical-align:top}
th{font-size:14px;font-weight:700}
textarea,input[type=text]{width:100%;box-sizing:border-box;font:500 15px/22px inherit;font-family:inherit;background:#F5F1EC;
 border:1px solid #E6E0D9;border-radius:8px;padding:8px}
textarea{min-height:300px}
.quote{border-left:3px solid #E6E0D9;padding-left:8px;margin:4px 0;font-size:14px;line-height:20px}
.flash{background:#24212B;color:#fff;border-radius:12px;padding:12px 16px;margin-bottom:16px}
.alert{background:#FABFC5;border-radius:12px;padding:12px 16px;margin-bottom:16px;font-weight:700}
.plan{max-width:44rem}.plan .mins{font:800 clamp(2.5rem,2rem + 2vw,3.5rem)/1.1 var(--q-font,inherit);margin:0;font-variant-numeric:tabular-nums}
.plan .mins span{font-size:.45em;font-weight:700;color:#5F5B66}.plan blockquote{margin:16px 0;padding-left:12px;border-left:3px solid #E44B7E}
.plan .next{font-weight:700;font-size:18px;margin:0}.plan h2{margin-top:20px;font-size:16px;color:#5F5B66}
.done{background:#E3F2EA;color:#1E6B45;border-radius:12px;padding:12px 16px;margin-bottom:16px;font-weight:700}
"""

KIND_LABEL = {"signup": "Signup", "accepted": "Accepted a task", "task_done": "Task done", "availability": "Time changed",
              "plan_confirmed": "Time confirmed", "giving_interest": "About giving", "preference_change": "Contact wishes",
              "kept_out": "Kept out", "records_request": "Hand to a person", "crisis": "Hand to a person now",
              "note": "Note"}


def plan_card(s: dict, flash: str) -> str:
    """Presenter mode: Alex's time per week (first to now), one quote, the next task and one Approve button."""
    plan, d = s["plan"], s["draft"]
    hist = plan["history"]
    mins = " &rarr; ".join(str(m) for m in dict.fromkeys([hist[0]["to"], plan["minutes_per_week"]])) if hist else "?"
    quote = ""
    if hist:
        last = hist[-1]
        x = next((x for x in s["extracted"] if x["id"] == last["id"]), None)
        q = next((f["quote"] for f in (x["facts"] if x else []) if f["key"] == "minutes_per_week" and f.get("quote")), None)
        if q:
            quote = f"<blockquote>Alex, {e(C.short_date(last['at']))}: &ldquo;{e(q)}&rdquo;</blockquote>"
    opp = d["offer"]["opp"] if d and d.get("offer") else None
    if not opp:
        open_offers = [o for o in C.recorded_offers(s) if o["state"] == "open"]
        opp = open_offers[-1]["opp"] if open_offers else None
    nxt = f"<p class='next'>{e(opp['title'])}, {opp['minutes_needed']} minutes</p>" if opp else "<p class='next'>Nothing new to offer now.</p>"
    btn = ("<button class='pink' form='approve-form'>Approve and record</button>" if d else "")
    note = ("<div class='done' role='status'>Recorded in the outbox (not sent)</div>" if flash.startswith("Approved.")
            else f"<div class='flash'>{e(flash)}</div>" if flash else "")
    # A message that needs a person stays on screen in presenter mode too.
    note += "".join(f"<div class='alert' role='alert'>Handed to a person: {e(x['handoff'])}</div>"
                    for x in s["extracted"] if x["handoff"])
    return (f"<section class='pres'>{note}<div class='card plan'><h1>Alex's plan ({e(s['vol_ref'])})</h1>"
            f"<p class='mins'>{mins} <span>minutes a week</span></p>{quote}"
            f"<h2>Next task</h2>{nxt}{btn}</div></section>")


def render(s: dict, flash: str = "", polished: dict = None, claude_reads: list = None) -> str:
    now = s["clock"]["now"]
    plan = s["plan"]
    out = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>Alex companion · QWELL</title>"
           f"<meta name='viewport' content='width=device-width,initial-scale=1'>{presenter.HEAD}<style>{CSS}</style></head><body><main>",
           plan_card(s, flash), "<div class='detail'>"]
    out.append(f"<h1>Alex ({e(s['vol_ref'])})</h1><p class='muted'>QWELL volunteer and donor follow-through for one person, "
               "played on the mock GREATER API's scenario clock. Everything is synthetic. Nothing is sent: a person "
               "approves each draft, and it is recorded in the mock outbox as <b>recorded_not_sent</b>.</p>")
    if flash:
        if flash == "a_person_must_approve":
            flash = "A person must approve this draft (403). Enter the reviewer’s name and try again."
        out.append(f"<div class='flash'>{e(public_text(flash))}</div>")
    # clock and jumps
    t_now = C.parse_t(now)
    names = {j["name"]: j["to"] for j in s["clock"]["suggested_jumps"]}
    btns = []
    owned = C.shell_owns_clock()
    for label, target in C.JUMPS:
        t = C.parse_t(names.get(target, target))
        if owned and t < t_now:
            continue  # the demo shell owns the clock: no backward jumps
        cls = "" if t >= t_now else "ghost"
        title = "earlier than now: resets the clock and outbox, then advances" if t < t_now else ""
        btns.append(f"<button class='{cls}' name='to' value='{e(target)}' title='{title}'>{e(label)}</button>")
    nxt = C.next_followup_time(s)
    nxt_btn = (f"<button class='ghost' name='to' value='{e(nxt)}'>Next follow-up ({e(C.short_date(nxt))})</button>"
               if nxt else "")
    out.append(f"<div class='card'><h2>Scenario clock: {e(now)}</h2><form method='post' action='/jump'>{''.join(btns)}{nxt_btn}</form>"
               + ("<p class='small muted'>The demo console owns the clock: it only moves forward, and passed moments are hidden.</p></div>"
                  if owned else
                  "<form method='post' action='/reset'><button class='ghost'>Reset (clock and outbox to Nov 2)</button></form>"
                  "<p class='small muted'>The clock only moves forward. A button earlier than now resets, then advances.</p></div>"))
    handoffs = [x for x in s["extracted"] if x["handoff"]]
    for x in handoffs:
        out.append(f"<div class='alert'>{e(x['id'])}: {e(x['handoff'])} No draft is made for this message.</div>")
    out.append("<div class='grid'><div>")
    # what Alex said
    rows = []
    for x, m in zip(s["extracted"], s["messages"]):
        if x["kept_out"]:
            rows.append(f"<tr><td>{e(C.short_date(x['at']))}<br><span class='small muted'>{e(x['id'])}</span></td>"
                        f"<td><span class='chip'>Kept out</span></td></tr>")
            continue
        facts = "".join(f"<span class='chip'>{e(f['key'])}: {e(str(f['value']))}</span>" for f in x["facts"])
        qs = list(dict.fromkeys(f["quote"] for f in x["facts"] if f.get("quote")))[:3]
        quotes = "".join(f"<div class='quote'>“{e(q)}”</div>" for q in qs)
        rows.append(f"<tr><td>{e(C.short_date(x['at']))}<br><span class='small muted'>{e(x['id'])}</span></td>"
                    f"<td><b>{e(KIND_LABEL.get(x['kind'], x['kind']))}</b> <span class='small muted'>{e(m['subject'])}</span>"
                    f"<div>{facts}</div>{quotes}</td></tr>")
    out.append("<div class='card'><h2>What Alex has said</h2><p class='small muted'>From GET /test-inbox, read with "
               "deterministic rules. Platform gift notices are under Donor.</p>"
               f"<table>{''.join(rows) or '<tr><td>Nothing yet.</td></tr>'}</table></div>")
    # plan
    hist = "".join(f"<li>{e(C.short_date(h['at']))} ({e(h['id'])}): {h['from'] if h['from'] is not None else 'none'} to {h['to']} minutes a week</li>"
                   for h in plan["history"])
    check = ("<span class='chip ok'>matches Alex's record</span>" if plan["record_matches"]
             else f"<span class='chip no'>record says {plan['record_minutes']}</span>")
    gifts = s["gifts"]
    total = sum(g["amount_usd"] for g in gifts)
    rec_total = s["profile"]["state"].get("giving", {}).get("total_given_usd")
    gift_line = (f"{len(gifts)} gift(s), ${total:,.0f} by now ({', '.join(g['ref'] for g in gifts)}); "
                 + ("<span class='chip ok'>matches record</span>" if rec_total == total else f"<span class='chip no'>record says {rec_total}</span>")
                 if gifts else "No gifts yet.")
    out.append(f"<div class='card'><h2>Alex's current plan</h2>"
               f"<p><b>About {plan['minutes_per_week']} minutes a week</b>, {e(plan['when'] or '')} {check}<br>"
               f"<span class='small muted'>Source: {e(plan['minutes_source'] or '')}"
               f"{', reason: ' + e(plan['reason']) if plan['reason'] else ''}</span></p><ul class='small'>{hist}</ul>"
               f"<p>Skills: {''.join(f'<span class=chip>{e(k)}</span>' for k in plan['skills'])} "
               f"Interests: {''.join(f'<span class=chip>{e(k)}</span>' for k in plan['interests'])}</p>"
               f"<p>Roles: {''.join(f'<span class=chip>{e(r)}</span>' for r in plan['roles'])}<br>"
               f"<span class='small'>Donor: {gift_line}</span></p>")
    crow = []
    for p in C.PURPOSES:
        c = plan["contact"][p]
        said = f"{c['said'][0]} ({c['said'][1]})" if c["said"] else ""
        use = ("Held · " + e(c["reason"]) if not c["allowed"] else
               "not used: no consent on record (a person decides)" if c["status"] == "no_record" else "allowed")
        crow.append(f"<tr><td>{e(p)}</td><td><span class='chip {'ok' if c['allowed'] else 'no'}'>{e(c['status'])}</span></td>"
                    f"<td class='small'>{e(said)}</td><td class='small'>{use}</td></tr>")
    out.append("<h2>Contact wishes per purpose</h2><table><tr><th>Purpose</th><th>Record (GET /contact-preferences)</th>"
               f"<th>Alex said</th><th>Companion</th></tr>{''.join(crow)}</table></div>")
    # follow-ups
    frows = "".join(f"<tr><td>{e(C.short_date(f['date']))}</td><td>{e(f['what'])}</td><td><span class='chip "
                    f"{'due' if f['state'].startswith('due') else ''}'>{e(f['state'])}</span></td></tr>" for f in s["followups"])
    out.append(f"<div class='card'><h2>Follow-ups</h2><p class='small muted'>Set when a task is offered: the task's due date "
               f"or {C.FOLLOW_UP_DAYS} days after the offer, whichever comes first.</p>"
               f"<table>{frows or '<tr><td>None set yet.</td></tr>'}</table></div>")
    out.append("</div><div>")
    # draft
    d = s["draft"]
    if d:
        body = polished["body"] if polished and polished.get("ok") else d["body"]
        offer = ""
        if d["offer"]:
            o = d["offer"]["opp"]
            alts = "".join(f"<li>{e(a['opp']['opp_id'])}: {e(a['opp']['title'])} ({a['opp']['minutes_needed']} min)</li>"
                           for a in d["offer"]["alternatives"])
            offer = (f"<p><b>Offer {e(o['opp_id'])}</b>: {e(o['title'])}, {o['minutes_needed']} minutes, due {e(o['due'])}. "
                     f"Check-in {e(d['offer']['check_in'])}.<br><span class='small'>{e(d['offer']['reason'])}</span></p>"
                     + (f"<p class='small muted'>Other openings that fit:</p><ul class='small'>{alts}</ul>" if alts else ""))
        parts = "".join(f"<li><b>{e(r)}</b>: {e(w)}</li>" for r, w in d["parts"])
        pol = ""
        if polished:
            pol = (f"<p class='small'>Claude polish: {'used' if polished['ok'] else 'rejected, deterministic draft kept'} "
                   f"(checks {e(str(polished['checks']))}).</p>")
        claude_btn = ("<form method='post' action='/claude'><button class='ghost'>Ask Claude to polish and re-read "
                      f"(claude-haiku-5-5, redacted)</button></form>" if C.claude_available() else
                      "<p class='small muted'>Deterministic path (no ANTHROPIC_API_KEY or anthropic package): "
                      "no model is called.</p>")
        out.append(f"<div class='card'><h2>Proposed draft for this moment</h2>"
                   f"<p class='small'>One message for every role ({e(', '.join(d['roles']))}), never one per role:</p><ul class='small'>{parts}</ul>"
                   f"{offer}<form method='post' action='/approve' id='approve-form'><input type='hidden' name='clock' value='{e(d['clock'])}'>"
                   f"<label>Approved by <input type='text' name='approved_by' value='Operations lead' required></label>"
                   f"<p class='small'>To Alex ({e(d['to'])}) · {e(d['channel'])} · purpose <b>{e(d['purpose'])}</b> · "
                   f"related {e(d['related_id'])}</p>"
                   f"<input type='text' name='subject' value='{e(d['subject'])}'><textarea name='body'>{e(body)}</textarea>"
                   f"{pol}<button class='pink'>Approve and record (nothing is sent)</button></form>{claude_btn}</div>")
    else:
        nf = C.next_followup_time(s)
        out.append(f"<div class='card'><h2>Proposed draft for this moment</h2><p>Nothing to write now. "
                   f"{'Next follow-up: ' + e(C.short_date(nf)) + '.' if nf else ''}</p>"
                   f"<p class='small muted'>The companion writes only when Alex said something that needs an answer, "
                   f"a check-in is due, or a follow-up date has come.</p></div>")
    if claude_reads:
        rows = "".join(f"<tr><td>{e(r['id'])}</td><td class='small'>{e(str(r['claude']))}</td><td class='small'>{e(r['verdict'])}</td></tr>"
                       for r in claude_reads)
        out.append(f"<div class='card'><h2>Claude's reading (rules win)</h2><table>{rows}</table>"
                   f"<p class='small'>Session: {C.USAGE['calls']} calls, {C.USAGE['input_tokens']} in / "
                   f"{C.USAGE['output_tokens']} out tokens, ${C.usage_cost():.5f}.</p></div>")
    # outbox
    orows = "".join(f"<tr><td>{e(i['id'])}<br><span class='small muted'>{e(C.short_date(i['at']))}</span></td>"
                    f"<td>{e(i['purpose'])}</td><td>{e(i['subject'] or '')}<div class='small muted'>{e(i['status'])}"
                    f"{' · warnings: ' + e('; '.join(i['warnings'])) if i['warnings'] else ''}</div></td></tr>"
                    for i in reversed(s["outbox"]))
    srows = "".join(f"<tr><td>{e(i['id'])}</td><td>{e(i['purpose'])}</td><td>{e(i['reason'])}</td></tr>" for i in s["suppressed"])
    out.append(f"<div class='card'><h2>Recorded in the mock outbox</h2><table>{orows or '<tr><td>Nothing recorded yet.</td></tr>'}</table>"
               + (f"<h2>Refused by the outbox</h2><table>{srows}</table>" if srows else "") + "</div>")
    out.append("</div></div><p class='small muted'>QWELL · prototype for the Impact Lab, synthetic data only.</p></div></main></body></html>")
    return "".join(out)


class Handler(JsonHandler):
    mock: C.Mock = None

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, text, ctype="text/html; charset=utf-8", location=None):
        data = (style_page(text) if ctype.startswith("text/html") else text).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        if location:
            self.send_header("Location", location)
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, msg=""):
        self._send(303, "", location="/" + (f"?msg={quote(msg)}" if msg else ""))

    def _form(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 <= n <= 65536:
            raise ValueError
        q = parse_qs(self.rfile.read(n).decode(), keep_blank_values=True)
        return {k: v[0] for k, v in q.items()}

    def do_GET(self):
        u = urlparse(self.path)
        got = presenter.asset(u.path)
        if got:
            return self._send(200, got[0].decode(), got[1])
        if u.path not in ("/", "/api/state"):
            return self.send_json(404, {"error": "not_found"})
        msg = parse_qs(u.query).get("msg", [""])[0]
        try:
            s = C.snapshot(self.mock)
        except (DataApiUnavailable, OSError, RuntimeError, ValueError) as exc:
            message = str(exc) if isinstance(exc, DataApiUnavailable) else "held, mock API down"
            if u.path == "/api/state":
                return self.send_json(503, {"error": message})
            return self._send(503, f"<p>{e(message)}</p>")
        if u.path == "/api/state":
            return self.send_json(200, C.public_state(s))
        self._send(200, render(s, msg))

    def do_POST(self):
        path = urlparse(self.path).path
        api = path.startswith("/api/")
        action = path[4:] if api else path
        if action not in ("/jump", "/reset", "/approve") and (api or action != "/claude"):
            return self.send_json(404, {"error": "not_found"})
        try:
            f = self.read_json() if api else self._form()
            if not all(isinstance(f[k], str) for k in ("to", "clock", "purpose", "subject", "body", "approved_by") if k in f):
                raise ValueError
            if action == "/claude":
                return self._claude()
            if action == "/jump":
                result = C.jump(self.mock, f.get("to", ""))
                message = f"Clock now {result['now']}" if result["ok"] else result["error"]
            elif action == "/reset":
                result = C.reset(self.mock) or {"ok": True, "now": self.mock.get("/clock")["now"]}
                message = "Reset to Nov 2, 9:00 am. Outbox cleared."
            else:
                result = self._approve(f, api)
                if result["ok"]:
                    ob = result["outbox"]
                    message = f"Approved. Recorded {ob['id']} as {ob['status']} (nothing sent)."
                    if result.get("assignment"):
                        message += " Assignment " + result["assignment"].get("assignment_id", "already recorded")
                else:
                    message = result["error"]
        except ValueError:
            result = {"ok": False, "status": 400, "error": "Invalid input or scenario time."}
        except (OSError, RuntimeError) as exc:
            message = str(exc) if isinstance(exc, DataApiUnavailable) else "held, mock API down"
            result = {"ok": False, "status": 503, "error": message}
        if api:
            code = 201 if action == "/approve" else 200
            return self.send_json(code if result["ok"] else result.get("status", 400), result)
        return self._redirect(result["error"] if not result["ok"] else message)

    def _approve(self, f, api):
        s = C.snapshot(self.mock)
        d = s["draft"]
        if f.get("clock") != s["clock"]["now"]:
            return {"ok": False, "status": 409, "error": "The clock moved. Nothing recorded."}
        # A person can also write a separate program update or appeal. Never
        # relabel the generated volunteer offer or mark its tokens handled.
        if f.get("purpose") in ("program_updates", "fundraising_appeals"):
            d = {"clock": f["clock"], "to": s["vol_ref"], "purpose": f["purpose"],
                 "related_id": C.ALEX_SIGNUP, "channel": "email", "subject": "", "body": ""}
        if not d:
            return {"ok": False, "status": 409, "error": "No draft to approve at this moment."}
        if f.get("purpose", d["purpose"]) != d["purpose"]:
            return {"ok": False, "status": 400, "error": "Invalid purpose for this draft."}
        subject = f.get("subject", d["subject"])
        if not subject.strip():
            return {"ok": False, "status": 400, "error": "A subject is required."}
        return C.approve(self.mock, d, subject, f.get("body", "").replace("\r\n", "\n"),
                         f.get("approved_by", "" if api else "Operations lead"))

    def _claude(self):
        s = C.snapshot(self.mock)
        if not C.claude_available() or not s["draft"]:
            return self._redirect("Claude is not available, or there is no draft.")
        reads = []
        for x, m in zip(s["extracted"], s["messages"]):
            if x["id"] in C.parse_tokens(s["draft"]["related_id"]) and not x["kept_out"] and not x["handoff"]:
                got = C.claude_extract(m)
                rule = next((ff["value"] for ff in x["facts"] if ff["key"] == "minutes_per_week"), None)
                verdict = ("agrees on minutes" if got.get("minutes_per_week") == rule else
                           f"differs on minutes (rule: {rule}); rule kept, a person should look")
                reads.append({"id": x["id"], "claude": got, "verdict": verdict})
        pol = C.claude_polish(s["draft"])
        return self._send(200, render(s, "Claude ran on redacted text. Review before approving.", pol, reads))


def make_server(api: str, host: str = "127.0.0.1", port: int = 8803) -> ThreadingHTTPServer:
    Handler.mock = C.Mock(api)
    return ThreadingHTTPServer((host, port), Handler)


def main():
    ap = argparse.ArgumentParser(description="Alex companion page")
    ap.add_argument("--api", default=os.environ.get("MOCK_API", "http://127.0.0.1:8902"), help="mock GREATER API base URL")
    ap.add_argument("--port", type=int, default=8803)
    a = ap.parse_args()
    srv = make_server(a.api, port=a.port)
    print(f"Alex companion on http://127.0.0.1:{a.port}  (mock API {a.api}; Claude {'on' if C.claude_available() else 'off'})")
    srv.serve_forever()


if __name__ == "__main__":
    main()

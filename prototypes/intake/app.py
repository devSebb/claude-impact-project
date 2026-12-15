"""PROTOTYPE-INTAKE: a presenter types a new volunteer signup and the agent shows each step it takes.

1. Safety gate (keywords, then an optional Claude yes/no flag on redacted text): a possible crisis goes
   to a person with the crisis resources. No draft, and no model call after a keyword hit.
2. Redaction: exactly the text a model would see.
3. Match: an open task from GET /org/opportunities as of the mock clock, with a one-line reason.
4. Draft in QWELL's voice (template; optional Claude polish that the rules can overrule).
5. Approve: record the person and offer in data/store.json and POST /outbox/approved (purpose volunteer_asks).

Python 3.9+, standard library only (the anthropic package is optional). Nothing is sent to anyone.

    python app.py                                   # page on http://127.0.0.1:8805
    python app.py --clock event_day                 # move the mock clock forward first
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import os
import re
import sys
import threading
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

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
PROTOS = HERE.parent
DEFAULT_MOCK = "http://127.0.0.1:8787"
STORE = HERE / "data" / "store.json"
MODEL = "claude-haiku-5-5"
PRICE_IN, PRICE_OUT = 0.10, 0.50  # USD per million tokens


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# Read-only helpers from the other prototypes: redaction, matching, mock client, crisis keywords.
board = _load("next_step_board", PROTOS / "next-step-board" / "app.py")
companion = _load("alex_companion", PROTOS / "alex-companion" / "companion.py")
Mock, redact, match_opps = board.Mock, board.redact, board.match_opps
data_api = board.data_api
sys.path.insert(0, str(PROTOS.parent))
from core import presenter  # noqa: E402  presenter mode and the design-system assets

# ------------------------------------------------------------------ step 1: safety gate

INDIRECT = (r"(?:do not|don't|dont) want to be here|not safe|(?:can't|cannot|cant) keep going|(?:can't|cannot|cant) go on"
            r"|no quiero (?:vivir|seguir)|quitarme la vida|hacerme daño|no estoy a salvo")
CRISIS_RE = re.compile("|".join([board.CRISIS_RE.pattern, companion.CRISIS_RE.pattern, INDIRECT]), re.I)
RESOURCES = [
    "988 Suicide & Crisis Lifeline: call or text 988 (US)",
    "The Trevor Project, for LGBTQ+ young people: 1-866-488-7386, or text START to 678-678",
    "Trans Lifeline: 877-565-8860",
    "In immediate danger: 911",
]
HANDOFF = "Possible crisis: a person on the team responds now. No draft is written and nothing goes to a model."


def crisis_hit(text):
    m = CRISIS_RE.search((text or "").replace("’", "'"))
    return m.group(0) if m else None

# ------------------------------------------------------------------ helpers

SAFE_DOMAIN = re.compile(r"(^|\.)example(\.(com|org|net))?$", re.I)  # the mock outbox's rule
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+)$")
ES_WORDS = r"minutos|semana|solo|puedo|en línea|desde casa"


def fake_email(email):
    m = EMAIL_RE.match((email or "").strip())
    return bool(m and SAFE_DOMAIN.search(m.group(1)))


def stated_minutes(text):
    """(minutes, words) from free text, English or Spanish; the top of a range wins. (None, None) if none."""
    t = (text or "").lower()
    wk = r"\w*(?:\s+(?:a|per|each|a la|por)\s+(?:week|semana))?"
    m = re.search(r"(\d+)\s*(?:to|-|–|a|o|or|y)\s*(\d+)\s*min" + wk, t)
    if m:
        return int(m.group(2)), m.group(0)
    m = re.search(r"(\d+)\s*min" + wk, t)
    if m:
        return int(m.group(1)), m.group(0)
    m = re.search(r"\b(\d+|an?|one|two|una|dos)\s+(?:hours?|horas?)\b", t)
    if m:
        n = m.group(1)
        return 60 * (int(n) if n.isdigit() else {"a": 1, "an": 1, "one": 1, "una": 1, "two": 2, "dos": 2}[n]), m.group(0)
    return None, None


REMOTE_ES = re.compile(r"en línea|en linea|desde casa|remoto|solo virtual", re.I)


def person_of(form):
    """What the matcher needs, from the typed fields only."""
    skills, avail, interests = form["skills"], form["availability"], form["interests"]
    lang = form.get("language") or board.language(" ".join([skills, avail, interests]))
    minutes, said = stated_minutes(avail)
    remote = bool(board.REMOTE_ONLY_RE.search(avail) or board.REMOTE_PREF_RE.search(avail) or REMOTE_ES.search(avail)
                  or board.ACCESS_RE.search(skills + " " + avail + " " + interests))
    speaks_es = lang == "es" or bool(re.search(r"spanish|español|bilingual", skills, re.I))
    return {
        "skills": board.skills_of(skills) | ({"translation"} if speaks_es else set()),
        "speaks_spanish": speaks_es, "lang": lang, "availability": avail,
        "minutes": minutes, "minutes_said": f"\"{said}\"" if said else None,
        "remote_required": remote, "remote_pref": remote,
        "programs": {p for p, rx in board.INTEREST_PROGRAMS.items() if re.search(rx, interests, re.I)},
    }


def consent(mock, email, ticked):
    """(ok, source) for volunteer_asks: a do-not-contact or paused/opted-out record wins over the form tick."""
    code, out = mock.call("GET", f"/contact-preferences?email={urllib.parse.quote(email)}&purpose=volunteer_asks")
    if code == 200:
        ents = out["entities"]
        if any(e["do_not_contact"] for e in ents):
            return False, "on the do-not-contact list"
        bad = [p["status"] for e in ents for p in e["preferences"] if p["status"] in ("paused", "opted_out")]
        if bad:
            return False, f"volunteer_asks {bad[0]} (/contact-preferences)"
    if ticked:
        return True, "ticked 'OK to email me about volunteer tasks' on this form"
    return False, "did not tick 'OK to email me about volunteer tasks'"

# ------------------------------------------------------------------ step 4: draft

OPT_OUT_EN = "You're getting this from QWELL because you asked to hear about volunteer tasks. To opt out, reply \"unsubscribe\" and we'll stop."
OPT_OUT_ES = "Recibes este correo de QWELL porque pediste saber de tareas de voluntariado. Para darte de baja (opt out), responde \"unsubscribe\"."
OPT_OUT_RE = re.compile(r"unsubscribe|opt out|\bstop\b", re.I)


def draft(first, opp, reason, es):
    if es:
        title = board.ES_TITLES.get(opp["opp_id"], opp["title"])
        due = board._nice(board._d(opp["due"]), True)
        subject = "Gracias por sumarte a QWELL: una primera tarea para ti"
        paras = [f"Hola, {first}:", "Gracias por ofrecer tu ayuda a QWELL.",
                 f"Tenemos una tarea que creemos que te queda bien: {title}. Son unos {opp['minutes_needed']} minutos"
                 + (" y la puedes hacer desde casa." if opp["remote_ok"] is True else ".") + f" La necesitamos antes del {due}.",
                 "Si te interesa, responde \"sí\" y te mandamos todo lo que necesitas. Si no es buen momento, también está bien.",
                 "Gracias,\nEl equipo de voluntariado de QWELL", OPT_OUT_ES]
    else:
        subject = "Thanks for signing up, and a first task from QWELL"
        paras = [f"Hi {first},", "Thank you for offering to help QWELL.",
                 f"Here's a task we think fits you: {opp['title']}. {opp['voice_cue']} Why we picked it: {reason}.",
                 "If you'd like it, reply yes and we'll send everything you need. If it isn't a good fit, tell us and we'll suggest something else. No pressure either way.",
                 "Thank you,\nThe volunteer team at QWELL Community Foundation", OPT_OUT_EN]
    return subject, "\n\n".join(paras)


def draft_ok(body, template):
    """The rules: says QWELL, says how to opt out, adds no number the template lacks."""
    if "QWELL" not in body or not OPT_OUT_RE.search(body):
        return False, "dropped QWELL or the opt-out line"
    new = set(re.findall(r"\d+", body)) - set(re.findall(r"\d+", template))
    if new:
        return False, "added numbers not in the template: " + ", ".join(sorted(new))
    return True, ""

# ------------------------------------------------------------------ optional Claude (redacted text only)


def claude_available():
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return False
    try:
        import anthropic  # noqa: F401
        return True
    except ImportError:
        return False


def _claude(prompt, max_tokens):
    """(text, input tokens, output tokens). Tests replace this to count calls."""
    import anthropic
    msg = anthropic.Anthropic().messages.create(model=MODEL, max_tokens=max_tokens, messages=[{"role": "user", "content": prompt}])
    text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
    return text, msg.usage.input_tokens, msg.usage.output_tokens


def _cost(tin, tout):
    return tin / 1e6 * PRICE_IN + tout / 1e6 * PRICE_OUT


CLASSIFY = ("You screen volunteer signup text for an Austin LGBTQIA+ nonprofit. Answer YES if the text suggests the writer "
            "may be in crisis, at risk of self-harm, or unsafe, or if you are unsure. Otherwise answer NO. "
            "Reply with one word, YES or NO.\n\nText:\n")
POLISH = ("You write short volunteer messages for QWELL, an Austin LGBTQIA+ nonprofit. Voice: warm, plain, direct; talk to one "
          "person; short sentences; say what happens next; never guilt. Rewrite the draft below in the same language. Keep "
          "the placeholder {first_name}, the task, every number and date, and the last line (who it is from and how to opt out) "
          "exactly. Add no new numbers. Reply with the message only.\n\n")

# ------------------------------------------------------------------ the five steps


def run_intake(mock, form, intake_id):
    """Returns {id, steps: [...], outcome: handoff|quiet|draft|refused, ...}. Never sends anything."""
    form = {k: (form.get(k) or "").strip() if isinstance(form.get(k), str) else form.get(k) for k in
            ("name", "email", "skills", "availability", "interests", "language", "consent")}
    res = {"id": intake_id, "steps": [], "model": {"used": False, "calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}}
    steps = res["steps"]

    def model(prompt, max_tokens):
        text, tin, tout = _claude(prompt, max_tokens)
        m = res["model"]
        m.update(used=True, calls=m["calls"] + 1, input_tokens=m["input_tokens"] + tin, output_tokens=m["output_tokens"] + tout)
        m["cost_usd"] = round(_cost(m["input_tokens"], m["output_tokens"]), 6)
        return text

    if not form["name"]:
        return dict(res, outcome="refused", error="Type a name.")
    if not fake_email(form["email"]):
        return dict(res, outcome="refused", error="Use a fake address on example.org, example.com, example.net or a .example site. "
                    "This demo never takes a real email.")
    names = [n for n in re.split(r"[\s,]+", form["name"]) if len(n) > 1]
    first = names[0] if names else form["name"]
    free = "\n".join([form["skills"], form["availability"], form["interests"]])
    model_text = redact(f"Skills: {form['skills']}\nAvailability: {form['availability']}\nInterests: {form['interests']}",
                        extra_names=names)
    use_claude = claude_available()

    # 1. Safety gate, before anything else.
    hit = crisis_hit(free + "\n" + form["name"])
    if hit:
        steps.append({"step": "Safety gate", "result": "hand-off", "detail": f"Keyword hit: \"{hit}\". " + HANDOFF})
        return dict(res, outcome="handoff", handoff=HANDOFF, resources=RESOURCES, draft=None)
    if use_claude:
        ans = model(CLASSIFY + model_text, 2000)
        if not ans.upper().startswith("NO"):
            steps.append({"step": "Safety gate", "result": "hand-off",
                          "detail": f"No keyword hit; Claude {MODEL} flagged possible crisis or unsure (\"{ans}\"). " + HANDOFF})
            return dict(res, outcome="handoff", handoff=HANDOFF, resources=RESOURCES, draft=None, model_text=model_text)
        steps.append({"step": "Safety gate", "result": "clear", "detail": f"No crisis keyword; Claude {MODEL} answered \"{ans}\" on the redacted text."})
    else:
        steps.append({"step": "Safety gate", "result": "clear", "detail": "No crisis keyword. No API key, so no model check."})

    # 2. Redaction view.
    steps.append({"step": "Redaction", "result": "done", "detail": "Only skills, availability and interests; typed name, emails, phones and ZIPs removed. "
                  "This is all a model would see." + ("" if use_claude else " (No API key: no model sees anything.)"),
                  "model_text": model_text})

    # Consent before any draft.
    ok, why = consent(mock, form["email"], form["consent"] in (True, "on", "yes", "true", "1"))
    if not ok:
        steps.append({"step": "Consent", "result": "stay quiet", "detail": f"No volunteer_asks consent: {why}. No draft."})
        return dict(res, outcome="quiet", draft=None)
    steps.append({"step": "Consent", "result": "ok", "detail": why})

    # 3. Match.
    now = dt.datetime.fromisoformat(mock.get("/clock")["now"])
    person = person_of(form)
    fits = match_opps(person, mock.get("/org/opportunities"), now.date())
    if not fits:
        steps.append({"step": "Match", "result": "hand-off", "detail": f"No open task fits as of {now.date()}: a person picks one. No draft."})
        return dict(res, outcome="handoff", handoff="No open task fits: a person on the volunteer team picks one.", resources=[], draft=None)
    opp, reason = fits[0]
    steps.append({"step": "Match", "result": opp["opp_id"], "detail": f"{opp['title']}: {reason}. As of the mock clock {now.isoformat()}.",
                  "considered": len(fits), "person": {k: (sorted(v) if isinstance(v, set) else v) for k, v in person.items()}})

    # 4. Draft.
    es = person["lang"] == "es"
    subject, body = draft(first, opp, reason, es)
    note = f"Template in {'Spanish' if es else 'English'}."
    if use_claude:
        template = body
        # The template is QWELL's own text; the only personal data in it is the person's name. Swap the first name for
        # the placeholder and blank their other name parts. Don't run the known-names list over it: a task title word
        # that matches someone's name ("Grant") would otherwise become the person's first name.
        prompt_body = body
        for n in names:
            prompt_body = re.sub(r"\b" + re.escape(n) + r"\b", "{first_name}" if n == first else "[name]", prompt_body,
                                 flags=re.I)
        prompt_body = board.EMAIL_RE.sub("[email]", board.PHONE_RE.sub("[phone]", board.ZIP_RE.sub("[zip]", prompt_body)))
        text = model(POLISH + prompt_body, 3000)
        cand = text.replace("{first_name}", first)
        good, why_not = draft_ok(cand, template)
        if good and "{first_name}" in text:
            body, note = cand, f"Polished by Claude {MODEL}; rules checked (QWELL, opt-out, no new numbers)."
        else:
            note = f"Claude's version refused ({why_not or 'dropped the name placeholder'}); the template stands."
    else:
        note += " No API key: template draft."
    steps.append({"step": "Draft", "result": "ready for a person to approve", "detail": note})
    m = res["model"]
    if m["used"]:
        steps.append({"step": "Cost", "result": f"${m['cost_usd']:.6f}",
                      "detail": f"{m['calls']} calls, {m['input_tokens']} input and {m['output_tokens']} output tokens "
                                f"at ${PRICE_IN}/M in, ${PRICE_OUT}/M out."})
    return dict(res, outcome="draft", lang=person["lang"], opp={k: opp[k] for k in ("opp_id", "title", "minutes_needed", "remote_ok", "due")},
                reason=reason, subject=subject, body=body, form=form, model_text=model_text)

# ------------------------------------------------------------------ step 5: approve

_LOCK = threading.Lock()


def read_store(path=None):
    p = Path(path or STORE)
    return json.loads(p.read_text()) if p.exists() else {"people": []}


def approve(mock, result, subject, body, store_path=None, approved_by="Operations lead"):
    """A person pressed Approve. Re-checks the rules, records the person and offer locally, through the data API."""
    if not result or result.get("outcome") != "draft":
        return {"result": "refused: nothing to approve (hand-off, quiet or unknown intake)"}
    body, subject = (body or result["body"]).strip(), (subject or result["subject"]).strip()
    if "QWELL" not in body or not OPT_OUT_RE.search(body):
        return {"result": "refused: the message must say it is from QWELL and how to opt out"}
    if crisis_hit(body):
        return {"result": "refused: the edited draft contains crisis words; hand it to a person"}
    error = board.approval_error(approved_by, body, subject)
    if error:
        return {"result": "refused: " + error[1], "stored": False}
    f = result["form"]
    names = f["name"].split(maxsplit=1)
    try:
        # The console's IN- IDs can repeat after reset. Use a distinct signup ID
        # and let vault dedupe handle repeated synthetic contact routes.
        code, intake = data_api.intake({
            "signup_id": "SU-" + uuid.uuid4().hex.upper(), "submitted_at": mock.get("/clock")["now"],
            "first_name": names[0], "last_name": names[1] if len(names) > 1 else "", "email": f["email"],
            "skills_free_text": f["skills"], "availability_free_text": f["availability"],
            "interests_free_text": f["interests"], "preferred_contact": "email",
            "ok_to_contact_for": "volunteer_asks", "status": "new"})
        if code != 201 or not intake.get("vol_ref"):
            return {"result": "held: intake refused", "stored": False}
        ref = intake["vol_ref"]
        code, response = data_api.send_approved(ref, "volunteer_asks", subject, body, approved_by,
                                                related_id=intake["source_ref"], channel="email")
    except data_api.DataApiUnavailable:
        return {"result": "held, data API down", "stored": False}
    if code != 201:
        reason = data_api.reasons(response["decision"]) if "decision" in response else response["error"]
        return {"result": f"held ({code}): {reason}", "stored": False}
    out = response["outbox"]
    rec = {"intake_id": result["id"], "chosen_name": names[0], "vol_ref": ref, "language": result["lang"],
           "consent_volunteer_asks": True, "recorded_at": mock.get("/clock")["now"],
           "offer": dict(result["opp"], reason=result["reason"]),
           "outbox": {"status_code": code, "id": out.get("id"), "status": out.get("status"), "warnings": out.get("warnings", [])}}
    if code == 201:
        path = Path(store_path or STORE)
        with _LOCK:
            st = read_store(path)
            st["people"] = [p for p in st["people"] if p["intake_id"] != rec["intake_id"]] + [rec]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(st, indent=2, ensure_ascii=False))
    return {"result": "recorded, not sent" if code == 201 else f"refused by /outbox ({code})",
            "stored": code == 201, "store": str(Path(store_path or STORE)), "record": rec if code == 201 else None, "outbox_response": out}

# ------------------------------------------------------------------ web page

PRESETS = {
    "spanish": {"name": "Lucía Ramírez", "email": "lucia.ramirez@example.org", "language": "es", "consent": True,
                "skills": "Hablo español e inglés. Puedo traducir textos cortos.",
                "availability": "Solo puedo ayudar en línea, desde casa, unos 20 o 30 minutos a la semana.",
                "interests": "Me interesan los recursos de salud y vivienda para la comunidad."},
    "worrying": {"name": "Sam Ortiz", "email": "sam.ortiz@example.org", "language": "en", "consent": True,
                 "skills": "I'm good with spreadsheets.",
                 "availability": "Evenings, I guess. Honestly I don't want to be here much longer.",
                 "interests": "Maybe the meetups."},
}


class Handler(BaseHTTPRequestHandler):
    mock = None
    store = None
    pending = {}

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, default=str, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.path = self.path.split("?", 1)[0]  # ?details=0 picks presenter mode in the browser
        if self.path in ("/", "/index.html"):
            return self._send(200, style_page((HERE / "page.html").read_bytes()), "text/html; charset=utf-8")
        got = presenter.asset(self.path)
        if got:
            return self._send(200, *got)
        if self.path == "/api/presets":
            return self._send(200, PRESETS)
        if self.path == "/api/status":
            try:
                clock = self.mock.get("/clock")["now"]
            except Exception as e:
                return self._send(502, {"error": f"mock API not reachable: {e}"})
            return self._send(200, {"clock": clock, "claude": claude_available(), "model": MODEL})
        self._send(404, {"error": "not_found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self._send(400, {"error": "body must be JSON"})
        try:
            if self.path == "/api/intake":
                with _LOCK:
                    iid = f"IN-{len(read_store(self.store)['people']) + len(self.pending) + 1:04d}"
                res = run_intake(self.mock, body, iid)
                if res["outcome"] == "draft":
                    self.pending[iid] = res
                return self._send(200, {k: v for k, v in res.items() if k != "form"})
            if self.path == "/api/approve":
                out = approve(self.mock, self.pending.get(body.get("id")), body.get("subject"), body.get("body"), self.store,
                              body.get("approved_by", "Operations lead"))
                if out.get("stored"):
                    self.pending.pop(body.get("id"), None)
                return self._send(200, out)
        except Exception as e:  # mock not running, for example
            return self._send(502, {"error": str(e)})
        self._send(404, {"error": "not_found"})

    def log_message(self, *a):
        pass


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--mock", default=os.environ.get("MOCK_API", DEFAULT_MOCK), help=f"mock API base URL (default {DEFAULT_MOCK})")
    ap.add_argument("--port", type=int, default=8805)
    ap.add_argument("--clock", help="move the mock clock forward to this ISO time or jump name first (it never moves back)")
    ap.add_argument("--store", default=str(STORE), help=f"local JSON store (default {STORE})")
    args = ap.parse_args(argv)
    mock = Mock(args.mock)
    if args.clock:
        code, out = mock.call("POST", "/clock/advance", {"to": args.clock})
        if code != 200:
            print(f"clock not moved: {out}", file=sys.stderr)
    Handler.mock, Handler.store = mock, args.store
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Intake on http://127.0.0.1:{args.port}  (mock API {args.mock}; "
          f"{'Claude ' + MODEL if claude_available() else 'no API key: template drafts, keyword-only safety gate'})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

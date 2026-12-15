"""PROTOTYPE-GIFT-NOTICE: turn a pasted gift notice into a checked gift record and one thank-you draft.

Run:  python prototypes/gift-notice/app.py            (serves http://127.0.0.1:8801)
      python prototypes/gift-notice/app.py --port 8802 --data /tmp/gifts.json

Python 3.9+ standard library only. Claude is optional: with ANTHROPIC_API_KEY set and the
`anthropic` package importable, "Polish with Claude" rewrites the draft with claude-haiku-5-5.
Without them, the template draft is used and everything else works the same.
"""
import argparse
import csv
import io
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from http.server import HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "_shared"))
import qwell_data as data_api
from http_json import JsonHandler, public_data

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
STATIC = HERE / "static"
DEFAULT_DATA = HERE / "data" / "gifts.json"
PACK_EXPORT = HERE.parent.parent / "data" / "fundraising" / "track2" / "platform-exports" / "actblue_charities_export.csv"
OPT_OUT_LINE = ("You're getting this note because you gave to QWELL. "
                "To stop getting messages from us, reply \"unsubscribe\" and we'll take you off our list.")
MODEL = "claude-haiku-5-5"
PRICE_PER_MILLION = {"input": 0.10, "output": 0.50}
FIELDS = ["date", "donor", "amount", "purpose", "reference"]

# ---------------------------------------------------------------- parsing

_DATE_PATTERNS = [
    (re.compile(r"\b(\d{4}-\d{2}-\d{2})\b"), ["%Y-%m-%d"]),
    (re.compile(r"\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.? \d{1,2}, \d{4})\b"),
     ["%b %d, %Y", "%B %d, %Y", "%b. %d, %Y"]),
]


def _parse_date(text):
    for rx, fmts in _DATE_PATTERNS:
        for m in rx.finditer(text):
            raw = m.group(1).replace("Sept", "Sep")
            for fmt in fmts:
                try:
                    return datetime.strptime(raw, fmt).date().isoformat()
                except ValueError:
                    continue
    return ""


def _label(text, *names):
    """Value of a 'Name: value' line, for platform-style notices."""
    for name in names:
        m = re.search(r"^\s*" + name + r"\s*:\s*(.+?)\s*$", text, re.I | re.M)
        if m:
            return m.group(1)
    return ""


def money(value):
    """'$1,250' or '25.00' -> '1250.00'; '' when unreadable."""
    try:
        return str(Decimal(str(value).replace("$", "").replace(",", "").strip()).quantize(Decimal("0.01")))
    except (InvalidOperation, ValueError):
        return ""


def parse_notice(text):
    """Pull date, donor, amount, purpose and reference out of a gift notice. Deterministic, no model."""
    text = (text or "").strip()
    flat = " ".join(text.split())
    row = {k: "" for k in FIELDS}
    row["date"] = _parse_date(_label(text, "Date") or flat)

    amt = _label(text, "Amount") or flat
    m = re.search(r"\$\s?([\d,]+(?:\.\d{1,2})?)", amt)
    row["amount"] = money(m.group(1)) if m else ""

    m = re.search(r"\b(?:gift\s+)?(?:reference|ref)\b\.?\s*(?:#|:|no\.?|number)?\s*([A-Z0-9][A-Z0-9-]{2,})", flat, re.I)
    row["reference"] = m.group(1).upper() if m else ""

    donor = _label(text, "Donor", "From", "Name")
    if not donor:
        # "<date>. Juniper Circle gave $250 ..." -> the words before the giving verb, after the last sentence break.
        m = re.search(r"(?:^|[.!?]\s+)([^.!?]+?)\s+(?:gave|donated|contributed|sent|pledged)\s+\$", flat, re.I)
        donor = m.group(1).strip() if m else ""
    row["donor"] = donor

    purpose = _label(text, "Purpose", "Designation", "Fund", "For")
    if not purpose:
        m = re.search(r"\$\s?[\d,]+(?:\.\d{1,2})?\s+(?:for|to support|toward|towards|to fund)\s+([^.]+)", flat, re.I)
        purpose = m.group(1).strip() if m else ""
    row["purpose"] = purpose

    missing = [k for k in FIELDS if not row[k] and k != "purpose"]
    return {"row": row, "missing": missing, "source": text}


# ---------------------------------------------------------------- thank-you

def show_amount(amount):
    d = Decimal(amount or "0")
    return "${:,.0f}".format(d) if d == d.to_integral() else "${:,.2f}".format(d)


def thank_you_template(row):
    donor = row.get("donor") or "friend"
    gift = "your {} gift".format(show_amount(row.get("amount"))) if row.get("amount") else "your gift"
    purpose = (row.get("purpose") or "").strip()
    if purpose:
        body = ("Thank you for {g} for {p}. It will go to {p}, just as you asked.".format(g=gift, p=purpose))
    else:
        body = "Thank you for {g} to QWELL. It helps LGBTQIA+ Austinites find where they're welcome.".format(g=gift)
    return ("Hi {d},\n\n{b}\n\n"
            "With thanks,\nQWELL Community Foundation\n\n{o}").format(d=donor, b=body, o=OPT_OUT_LINE)


def claude_available():
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return False
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return True


def polish_thank_you(row, draft):
    """Return (text, info). Falls back to the draft unchanged when Claude is unavailable or the result fails a check."""
    if not claude_available():
        return draft, {"used": "template", "reason": "no ANTHROPIC_API_KEY or anthropic not installed"}
    import anthropic
    # Least data needed: amount, purpose and the draft. No email address, no notice text.
    prompt = ("Polish this short donor thank-you in QWELL's voice: warm, plain, direct, short sentences, talk to one "
              "person, no guilt, no new promises, no new numbers. Keep the stated purpose word for word, keep the "
              "sign-off and keep the last paragraph (the opt-out line) exactly. Return only the message.\n\n" + draft)
    try:
        resp = anthropic.Anthropic().messages.create(model=MODEL, max_tokens=3000,
                                                     messages=[{"role": "user", "content": prompt}])
    except Exception as e:  # any API problem: keep the template
        return draft, {"used": "template", "reason": "Claude call failed: {}".format(type(e).__name__)}
    text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
    u = resp.usage
    cost = (u.input_tokens * PRICE_PER_MILLION["input"] + u.output_tokens * PRICE_PER_MILLION["output"]) / 1e6
    info = {"used": MODEL, "input_tokens": u.input_tokens, "output_tokens": u.output_tokens, "cost_usd": round(cost, 6)}
    print("Claude polish: {} in, {} out tokens, about ${:.6f}".format(u.input_tokens, u.output_tokens, cost), flush=True)
    # Checks before a person sees it: purpose kept, QWELL named, opt-out kept, no number that isn't in the draft.
    nums = lambda s: set(re.findall(r"\d[\d,.]*", s))
    problems = []
    if row.get("purpose") and row["purpose"].lower() not in text.lower():
        problems.append("purpose changed")
    if "QWELL" not in text:
        problems.append("QWELL not named")
    if OPT_OUT_LINE not in text:
        problems.append("opt-out line changed")
    if nums(text) - nums(draft):
        problems.append("new numbers: " + ", ".join(sorted(nums(text) - nums(draft))))
    if problems:
        info.update(used="template", reason="Claude draft rejected: " + "; ".join(problems))
        return draft, info
    return text, info


# ---------------------------------------------------------------- store

class Store:
    """Approved gifts plus the duplicates flagged for review, in one JSON file."""

    def __init__(self, path=DEFAULT_DATA):
        self.path = Path(path)

    def load(self):
        if self.path.exists():
            return json.loads(self.path.read_text())
        return {"gifts": [], "flags": [], "next_id": 1}

    def save(self, state):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2))
        tmp.replace(self.path)

    def reset(self):
        self.save({"gifts": [], "flags": [], "next_id": 1})


def find_duplicate(gifts, row):
    """Same reference, or same date + donor + amount. Returns (gift, reason) or (None, '')."""
    ref = (row.get("reference") or "").strip().upper()
    key = (row.get("date"), (row.get("donor") or "").strip().lower(), money(row.get("amount")))
    for g in gifts:
        if ref and ref == (g.get("reference") or "").upper():
            return g, "same reference {}".format(ref)
        if all(key) and key == (g["date"], g["donor"].strip().lower(), money(g["amount"])):
            return g, "same date, donor and amount"
    return None, ""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def approve(store, row, source="", thank_you=None):
    """Save an approved row, or flag it as a duplicate for review without adding it.
    Returns (status, payload): ('added', gift) | ('duplicate', flag) | ('invalid', {missing})."""
    row = {k: str(row.get(k, "")).strip() for k in FIELDS}
    row["amount"] = money(row["amount"])
    row["reference"] = row["reference"].upper()
    missing = [k for k in FIELDS if not row[k] and k != "purpose"]
    if missing:
        return "invalid", {"missing": missing}
    state = store.load()
    dup, reason = find_duplicate(state["gifts"], row)
    if dup:
        flag = {"at": _now(), "reason": reason, "matches": dup["id"], "row": row, "source": source}
        state["flags"].append(flag)
        store.save(state)
        return "duplicate", flag
    gift = dict(row, id="G-{:04d}".format(state["next_id"]), source=source, approved_at=_now(),
                thank_you=thank_you if thank_you else thank_you_template(row))
    state["next_id"] += 1
    state["gifts"].append(gift)
    store.save(state)
    return "added", gift


def set_thank_you(store, gift_id, text):
    state = store.load()
    for g in state["gifts"]:
        if g["id"] == gift_id:
            g["thank_you"] = text
            store.save(state)
            return g
    return None


def total(gifts):
    return str(sum((Decimal(g["amount"]) for g in gifts), Decimal("0.00")))


def export_csv(gifts):
    out = io.StringIO()
    cols = ["id", "date", "donor", "amount", "purpose", "reference", "approved_at", "source", "thank_you"]
    w = csv.DictWriter(out, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for g in gifts:
        w.writerow(g)
    return out.getvalue()


# ---------------------------------------------------------------- other sources

def check_platform_csv(text, gifts=()):
    """Read an ActBlue-style export and flag repeats inside the file and against approved gifts. Saves nothing."""
    rows = list(csv.DictReader(io.StringIO(text)))
    # A reference_code shared by different receipts (like 'monthly-web') is not a gift reference.
    owners = {}
    for r in rows:
        owners.setdefault(r.get("reference_code") or "", set()).add(r.get("receipt_id"))
    seen, out = [], []
    for i, r in enumerate(rows, start=2):  # line 1 is the header
        code = r.get("reference_code") or ""
        row = {"date": (r.get("date") or "")[:10],
               "donor": "{} {}".format(r.get("donor_first_name", ""), r.get("donor_last_name", "")).strip(),
               "amount": money(r.get("amount")), "purpose": r.get("designation", ""),
               "reference": code if code and len(owners[code]) == 1 else r.get("receipt_id", "")}
        dup, reason = find_duplicate(list(gifts), row)
        where = "already approved as " + dup["id"] if dup else ""
        if not dup:
            dup, reason = find_duplicate(seen, row)
            where = "repeats line {}".format(dup["line"]) if dup else ""
        item = dict(row, line=i, receipt_id=r.get("receipt_id", ""), duplicate=bool(dup),
                    reason="{} ({})".format(reason, where) if dup else "")
        out.append(item)
        if not dup:
            seen.append(item)
    unique = [x for x in out if not x["duplicate"]]
    return {"rows": len(out), "duplicates": [x for x in out if x["duplicate"]],
            "total_all_rows": total(out), "total_without_duplicates": total(unique)}


def fetch_inbox_notices(base_url):
    """Gift notices from the mock API's GET /test-inbox. Only a local mock is allowed."""
    host = urllib.parse.urlparse(base_url).hostname
    if host not in ("127.0.0.1", "localhost"):
        raise ValueError("Only a local mock API (127.0.0.1 or localhost) is allowed.")
    with urllib.request.urlopen(base_url.rstrip("/") + "/test-inbox", timeout=5) as r:
        data = json.load(r)
    notices = []
    for m in data.get("messages", []):
        if m.get("channel") != "platform":
            continue
        p = parse_notice(m.get("body", ""))
        if p["row"]["amount"]:
            p.update(message_id=m.get("message_id"), subject=m.get("subject"))
            notices.append(p)
    return {"as_of": data.get("as_of"), "notices": notices}


# ---------------------------------------------------------------- HTTP

def public_notice(parsed):
    # Only the story's gift reference links to D-ALEX. Names alone are ambiguous.
    row = parsed["row"]
    if re.fullmatch(r"DEMO-AX-\d{4}", row["reference"] or ""):
        ref = data_api.vol_ref_for("donor", "D-ALEX")
        if not ref:
            raise data_api.DataApiUnavailable("held, donor is not linked")
        parsed["vol_ref"] = ref
        row["donor"] = "Alex"
    elif row["donor"] and not re.search(r"\b(Circle|Foundation|Trust|Inc|LLC)$", row["donor"], re.I):
        row["donor"] = row["donor"].split()[0]
    # Preserve the source fields the reviewer needs, never the raw contact lines.
    parsed["source"] = "\n".join(f"{k.title()}: {'$' if k == 'amount' else ''}{row[k]}"
                                  for k in FIELDS if row[k])
    return public_data(parsed)


class Handler(JsonHandler):
    store = Store()

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", headers=None):
        if ctype.startswith("application/json"):
            return self.send_json(code, body)
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _state(self):
        s = public_data(self.store.load())
        # References change after --reload. Resolve them at read time.
        alex = None
        for entry in s["gifts"] + s["flags"]:
            row = entry.get("row", entry)
            if re.fullmatch(r"DEMO-AX-\d{4}", row["reference"] or ""):
                alex = alex or data_api.vol_ref_for("donor", "D-ALEX")
                entry["vol_ref"] = alex
        return {"gifts": s["gifts"], "flags": s["flags"], "total": total(s["gifts"]),
                "claude": claude_available()}

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/index.html"):
            return self._send(200, style_page((STATIC / "index.html").read_bytes().replace(b"http://127.0.0.1:8902", os.getenv("MOCK_API", "http://127.0.0.1:8902").encode())), "text/html; charset=utf-8")
        if path == "/app.js":
            return self._send(200, (STATIC / "app.js").read_bytes(), "text/javascript; charset=utf-8")
        if path in ("/api/state", "/api/export.csv"):
            try:
                state = self._state()
            except data_api.DataApiUnavailable as exc:
                return self.send_json(503, {"error": str(exc)})
            if path == "/api/state":
                return self.send_json(200, state)
            return self._send(200, export_csv(state["gifts"]), "text/csv; charset=utf-8",
                              {"Content-Disposition": "attachment; filename=gifts.csv"})
        self._send(404, {"error": "not_found"})

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        try:
            body = self.read_json()
            if any(not isinstance(body[k], str) for k in ("text", "source", "thank_you", "csv", "mock_url") if k in body):
                raise ValueError
            if not isinstance(body.get("row", {}), dict):
                raise ValueError
            return self._post(path, body)
        except (ValueError, csv.Error, InvalidOperation):
            return self._send(400, {"error": "invalid request"})
        except data_api.DataApiUnavailable as exc:
            return self._send(503, {"error": str(exc)})

    def _post(self, path, body):
        if path == "/api/parse":
            p = public_notice(parse_notice(body.get("text", "")))
            dup, reason = find_duplicate(self.store.load()["gifts"], p["row"])
            p["duplicate"] = {"matches": dup["id"], "reason": reason} if dup else None
            p["thank_you"] = thank_you_template(p["row"])
            return self._send(200, p)
        if path in ("/api/approve", "/api/polish"):
            row = {k: str(body.get("row", {}).get(k, "")).strip() for k in FIELDS}
            row["amount"] = money(row["amount"])
            clean = public_notice({"row": row})
            body["row"], body["source"] = clean["row"], clean["source"]
        if path == "/api/approve":
            status, payload = approve(self.store, body["row"], body["source"], public_data(body.get("thank_you")))
            code = {"added": 201, "duplicate": 409, "invalid": 400}[status]
            result = {"status": status, "result": payload, "state": self._state()}
            if code >= 400:
                result["error"] = status
            return self._send(code, result)
        m = re.fullmatch(r"/api/gifts/(G-\d+)/thank-you", path)
        if m:
            g = set_thank_you(self.store, m.group(1), public_data(body.get("thank_you", "")))
            return self._send(200 if g else 404, g or {"error": "not_found"})
        if path == "/api/polish":
            text, info = polish_thank_you(body["row"], public_data(body.get("thank_you", "")))
            return self._send(200, {"thank_you": text, "info": info})
        if path == "/api/reset":
            self.store.reset()
            return self._send(200, self._state())
        if path == "/api/check-csv":
            text = body.get("csv") or PACK_EXPORT.read_text()
            report = check_platform_csv(text, self.store.load()["gifts"])
            for row in report["duplicates"]:
                notice = public_notice({"row": row})
                if "vol_ref" in notice:
                    row["vol_ref"] = notice["vol_ref"]
            return self._send(200, report)
        if path == "/api/inbox":
            try:
                inbox = fetch_inbox_notices(body.get("mock_url") or os.getenv("MOCK_API", "http://127.0.0.1:8902"))
                inbox["notices"] = [public_notice(p) for p in inbox["notices"]]
                return self._send(200, inbox)
            except ValueError as e:
                return self._send(400, {"error": str(e)})
            except OSError as e:
                return self._send(502, {"error": "Couldn't reach the mock API: {}".format(e)})
        self._send(404, {"error": "not_found"})


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=8801)
    ap.add_argument("--data", default=str(DEFAULT_DATA), help="JSON file for approved gifts")
    a = ap.parse_args(argv)
    Handler.store = Store(a.data)
    srv = HTTPServer(("127.0.0.1", a.port), Handler)
    print("Gift notice on http://127.0.0.1:{}  (data: {}; Claude: {})".format(
        a.port, a.data, "on" if claude_available() else "off, template drafts"), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())

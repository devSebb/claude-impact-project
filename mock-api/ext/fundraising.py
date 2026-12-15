"""Track 2 (Revenue and Community Manager Agents): read-only endpoints over data/fundraising/track2/.

Dated feeds (platform exports, donor replies, program updates, capacity evidence) only return items dated at or
before the scenario clock, ctx["clock"]["now"], so advancing the clock makes new gifts, replies and updates appear.
Public sources, prospect notes and the campaign calendar are not clock-filtered.

Nothing here sends anything. Drafts go to POST /outbox (the story extension), which handles suppression.
"""
import datetime as dt

TRACK2 = "fundraising/track2"
PLATFORMS = {"actblue": ("platform-exports/actblue_charities_export.csv", "date", "receipt_id"),
             "betterunite": ("platform-exports/betterunite_export.csv", "created_at", "transaction_id")}
STATUSES = ("draft", "approved_for_donors", "approved_public")
SIGNALS = ("lgbtqia_support", "bipoc_support", "community_general", "political_only", "ambiguous")
EXPORT_NOTE = ("Approximate column shape for the Impact Lab, not the platform's official export format. Rows are "
               "fictional. Times are America/Chicago with an explicit offset.")
CAPACITY_NOTE = ("Evidence only, with no score. A gift amount is not proof of wealth, and an unknown capacity stays "
                 "unknown until the donor says more.")


def register(route, ctx):
    data = ctx["DATA"]

    def jl(rel):
        import json
        with (data / TRACK2 / rel).open(encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

    exports = {k: ctx["csv"](f"{TRACK2}/{v[0]}") for k, v in PLATFORMS.items()}
    replies = jl("donor_replies.jsonl")
    updates = jl("program_updates.jsonl")
    capacity = ctx["csv"](f"{TRACK2}/capacity_evidence.csv")
    campaigns = ctx["csv"](f"{TRACK2}/campaign_calendar.csv")
    notes = jl("prospect_notes.jsonl")
    sources = ctx["csv"](f"{TRACK2}/public-sources/index.csv")
    pages = {s["source_id"]: (data / TRACK2 / "public-sources" / f"{s['source_id']}.md").read_text(encoding="utf-8")
             for s in sources}
    names = {b["business_id"]: b["name"] for b in ctx["csv"]("shared/businesses.csv")}
    names.update({b["business_id"]: b["name"] for b in ctx["csv"](f"{TRACK2}/prospects_extra.csv")})
    donor_ids = {d["donor_id"] for d in ctx["csv"]("fundraising/donors.csv")} | {"D-ALEX"}

    def now():
        return dt.datetime.fromisoformat(ctx["clock"]["now"])

    def at_or_before(stamp):
        """True if a timestamp, or a date (whole day in Chicago time), is at or before the scenario clock."""
        s = str(stamp)
        if len(s) == 10:
            return s <= now().date().isoformat()
        return dt.datetime.fromisoformat(s) <= now()

    def split(items, key):
        shown = [x for x in items if at_or_before(x[key])]
        later = sorted(str(x[key]) for x in items if not at_or_before(x[key]))
        return shown, {"later_items": len(later), "next_item_at": later[0] if later else None}

    @route("GET", r"/fundraising/platform-exports/(?P<platform>[A-Za-z0-9_-]+)")
    def platform_export(q, body, platform):
        p = platform.lower()
        if p not in PLATFORMS:
            return 404, {"error": "unknown_platform", "platforms": sorted(PLATFORMS)}
        _, key, id_field = PLATFORMS[p]
        rows, later = split(exports[p], key)
        return 200, {"platform": p, "as_of": ctx["clock"]["now"], "note": EXPORT_NOTE, "id_field": id_field,
                     "count": len(rows), **later, "rows": rows}

    @route("GET", r"/fundraising/replies")
    def donor_replies(q, body):
        rows, later = split(replies, "at")
        if q.get("donor_id"):
            rows = [r for r in rows if r["donor_id"] == q["donor_id"]]
        if q.get("kind"):
            rows = [r for r in rows if r["kind"] == q["kind"]]
        return 200, {"as_of": ctx["clock"]["now"], "count": len(rows), **later, "replies": rows}

    @route("GET", r"/fundraising/program-updates")
    def program_updates(q, body):
        status = q.get("status")
        if status and status not in STATUSES:
            return 400, {"error": "unknown_status", "statuses": list(STATUSES)}
        rows, later = split(updates, "date")
        if status:
            rows = [r for r in rows if r["status"] == status]
        return 200, {"as_of": ctx["clock"]["now"], "count": len(rows), **later, "updates": rows}

    @route("GET", r"/fundraising/capacity/(?P<donor_id>[A-Za-z0-9-]+)")
    def capacity_for(q, body, donor_id):
        if donor_id not in donor_ids:
            return 404, {"error": "unknown_donor"}
        rows, later = split([r for r in capacity if r["donor_id"] == donor_id], "date")
        types = sorted({r["evidence_type"] for r in rows})
        return 200, {"donor_id": donor_id, "as_of": ctx["clock"]["now"], "evidence_types": types or ["unknown"],
                     "note": CAPACITY_NOTE, **later, "evidence": rows}

    def with_name(s):
        return {**s, "business_name": names.get(s["business_id"])}

    @route("GET", r"/fundraising/public-sources")
    def public_sources(q, body):
        signal = q.get("signal")
        if signal and signal not in SIGNALS:
            return 400, {"error": "unknown_signal", "signals": list(SIGNALS)}
        rows = [with_name(s) for s in sources if not signal or s["signal"] == signal]
        if q.get("q"):
            needle = q["q"].lower()
            rows = [s for s in rows if needle in " ".join(str(v) for v in s.values()).lower()
                    or needle in pages[s["source_id"]].lower()]
        return 200, {"count": len(rows), "sources": rows}

    @route("GET", r"/fundraising/public-sources/(?P<source_id>[A-Za-z0-9-]+)")
    def public_source(q, body, source_id):
        s = next((x for x in sources if x["source_id"] == source_id), None)
        if not s:
            return 404, {"error": "unknown_source"}
        return 200, {**with_name(s), "page_markdown": pages[source_id]}

    @route("GET", r"/fundraising/campaigns")
    def campaign_calendar(q, body):
        return 200, {"count": len(campaigns), "campaigns": campaigns}

    @route("GET", r"/fundraising/prospect-notes")
    def prospect_notes(q, body):
        rows = notes
        if q.get("business_id"):
            rows = [n for n in rows if n["business_id"] == q["business_id"]]
        return 200, {"count": len(rows), "notes": rows}
